"""The window. It only shows things: every action is a call to `Service`, run in a worker
thread that reports back through a queue, because Tk may be touched by one thread only."""

import contextlib
import gc
import itertools
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from we_ip_changer import (
    __version__, autostart, config, credentials, doctor, editing, history, household, network, paths, phone,
    privacy, problem, qr, routers, shortcuts, themes, updates, vault, watcher,
)  # fmt: skip
from we_ip_changer.control import Control
from we_ip_changer.errors import AppError, Cancelled
from we_ip_changer.gui_devices import DevicesDialog
from we_ip_changer.i18n import has, is_rtl, language_name, languages, set_language
from we_ip_changer.i18n import text as plain_text
from we_ip_changer.pace import Pace
from we_ip_changer.service import Service

COLORS = themes.colors("navy")  # those of the present theme, see `Window._colour`
FONT = "Segoe UI"
SMALL, BODY, VALUE, TITLE, BIG = 12, 13, 14, 20, 24  # points, at 100% text size
TEXT_STEP = 10  # per cent
ZOOM_PAUSE_MS = 60  # quick steps of the wheel are drawn once
NOTICE_MS = 2500
HOLD_MS, HOLD_STEPS = 1500, 30  # how long the button of a dangerous action must be held
PERIODS = 0, 1, 7, 30  # days of history to show; 0 is everything
HELD = 0x100  # Tk's sign that the left mouse button is down
EMPTY = "—"
IP_WIDTH = 14  # characters; enough room for 255.255.255.255
# Only signs that the font itself has: a sign from another font splits the line, and the
# parts of an Arabic line then come out in the wrong order.
LEVELS = {doctor.OK: ("√", "good"), doctor.WARN: ("!", "warn"), doctor.FAIL: ("×", "bad")}
POLL_MS = 100
NEWS = "devices_arrived", "cuts_tidied"  # worth a line even when nobody asked
DUE_MS = 60_000  # how often to see whether a cut has reached its time
DUE_AGAIN_MS = 600_000  # after an attempt, which is a login and may have failed
RTL_START, RTL_END = "\u202b", "\u202c"  # Unicode's right-to-left embedding


def directed(value):
    """Tk always lays out a line as left-to-right, which scrambles Arabic mixed with English
    words or numbers. The invisible marks tell Windows the real direction."""
    return f"{RTL_START}{value}{RTL_END}" if is_rtl() else value


def text(key, **params):
    return directed(plain_text(key, **params))


LINE_CHARACTERS = 100  # Tk draws longer lines in pieces, which puts Arabic words in the wrong place


class Paragraph(tk.Label):
    """Text over several lines. Tk's own wrapping forgets the direction after the first line,
    which moves the full stop to the wrong side, so the lines are divided here."""

    def __init__(self, parent, width, font, justify, color):
        super().__init__(parent, bg=parent["bg"], fg=COLORS[color], font=font, justify=justify)
        self.width, self.measure = width, tkfont.Font(parent, font).measure

    def _pieces(self, word):
        """A word that is wider than a whole line, like a long name without spaces, is divided too."""
        while len(word) > 1 and self.measure(word) > self.width:
            size = next((n for n in range(len(word) - 1, 1, -1) if self.measure(word[:n]) <= self.width), 1)
            yield word[:size]
            word = word[size:]
        yield word

    def say(self, value):
        lines = [""]
        words = filter(None, str(value).replace("\n", " ").split(" "))  # a number and its unit stay together
        for word in itertools.chain.from_iterable(map(self._pieces, words)):
            longer = f"{lines[-1]} {word}".strip()
            too_long = self.measure(longer) > self.width or is_rtl() and len(longer) > LINE_CHARACTERS
            if lines[-1] and too_long:
                lines.append(word)
            else:
                lines[-1] = longer
        self.configure(text="\n".join(map(directed, lines)))


class Window:
    def __init__(self, root):
        self.root = root
        self.inbox = queue.Queue()
        self.worker = None
        self.aside = None  # reads an open list again behind the user's back
        self.stop_aside = threading.Event()
        self.cancel = threading.Event()
        self.started = 0.0
        self.log_lines = []
        self.closed = False
        self.newer = None  # a version that can be installed
        self.settings = self._load_settings()
        set_language(self.settings.window_language)
        self.scale = root.winfo_fpixels("1i") / 96  # 1.0 at 100% display scaling
        # Room for the edges and the taskbar.
        self.space = root.winfo_screenwidth() - self.px(40), root.winfo_screenheight() - self.px(100)
        root.protocol("WM_DELETE_WINDOW", self.close)
        _icon(root)
        _dress(root)
        ttk.Style(root).theme_use("clam")  # Windows' own scroll bar is always white
        editing.install(root, text, self._menu_look)
        self.wanted_size = self.zooming = None
        editing.on_zoom(root, self.zoom)
        self._build()
        self._widen(min(self.px(1040), self.space[0]), min(self.px(780), self.space[1]))
        self.root.update_idletasks()
        self.write(plain_text("ui_hint_ready" if credentials.exist() else "ui_hint_link"), "dim")
        self._poll()
        root.after(DUE_MS // 20, self._end_cuts)
        self.refresh_ip()
        if self.settings.update_check:
            threading.Thread(target=self._look_for_update, daemon=True).start()

    def px(self, size):
        """Tk scales fonts for the display but not pixel sizes, so those go through here."""
        return round(size * self.scale)

    def _load_settings(self):
        try:
            return config.load()
        except AppError as e:
            self.inbox.put(("log", str(e), "bad"))
            return config.Settings()

    # --- layout --------------------------------------------------------------------

    def _build(self):
        """Draw the window, with smaller text than asked if it would not fit on the screen."""
        self.text_size = self.settings.text_size
        smallest = config.FIELDS["text_size"].metadata["low"]
        while not self._draw() and self.text_size > smallest:
            self.text_size = max(self.text_size - TEXT_STEP, smallest)

    def _widen(self, width, height):
        """Use this size, or more when the texts need it, without leaving the screen."""
        least = self.root.minsize()
        width, height = max(width, least[0]), max(height, least[1])
        x = min(self.root.winfo_x(), self.root.winfo_screenwidth() - width - self.px(20))
        y = min(self.root.winfo_y(), self.space[1] - height)
        self.root.geometry(f"{width}x{height}+{max(x, 0)}+{max(y, 0)}")

    def _colour(self):
        COLORS.update(themes.colors(self.settings.theme))
        self.root.configure(bg=COLORS["back"])
        bar = ttk.Style(self.root)
        bar.configure("TScrollbar", background=COLORS["plain"], troughcolor=COLORS["back"],
                      arrowcolor=COLORS["dim"], bordercolor=COLORS["back"],
                      lightcolor=COLORS["plain"], darkcolor=COLORS["plain"])  # fmt: skip
        off = [("disabled", COLORS["back"])]  # everything fits: nothing to scroll
        bar.map("TScrollbar", background=off, arrowcolor=off, lightcolor=off, darkcolor=off)

    def _draw(self):
        """Create every widget in the current language and colours. Called again when one changes."""
        for child in self.root.winfo_children():
            child.destroy()
        self._colour()
        self.start, self.end = ("right", "left") if is_rtl() else ("left", "right")
        self.anchor = "e" if is_rtl() else "w"
        self.root.title(text("app_title"))

        page = tk.Frame(self.root, bg=COLORS["back"], padx=self.px(18), pady=self.px(16))
        page.pack(fill="both", expand=True)
        head = tk.Frame(page, bg=COLORS["back"])
        head.pack(fill="x")
        self._label(head, text("app_title"), TITLE, "title", bold=True).pack(side=self.start)
        self.linked = self._label(head, "", SMALL, "good")
        self.linked.pack(side=self.start, padx=self._before(12), pady=(self.px(8), 0))
        self.model = self._label(head, "", SMALL, "dim")
        self.model.pack(side=self.start, pady=(self.px(8), 0))
        for language in reversed([c for c in languages() if c != self.language]):
            switch = self._button(head, language_name(language), "plain", lambda c=language: self.speak(c))
            switch.pack(side=self.end)
        for label, step in (("A+", TEXT_STEP), ("A-", -TEXT_STEP)):
            resize = self._button(head, label, "plain", lambda step=step: self.resize_text(step))
            resize.pack(side=self.end, padx=self._after(6))

        top = self._row(page)
        self.ip = self._card(top, "ui_current_ip", BIG, IP_WIDTH)
        self.new_ip = self._card(top, "ui_new_ip", BIG, IP_WIDTH)
        self.old_ip = self._card(top, "ui_previous_ip", BIG, IP_WIDTH)
        for card in (self.ip, self.new_ip, self.old_ip):
            self._show_ip(card, EMPTY)
        bottom = self._row(page)
        self.online = self._card(bottom, "ui_connection", VALUE)
        self.result = self._card(bottom, "ui_result", VALUE)
        self.watching = self._card(bottom, "ui_watcher", VALUE)
        self.timer = self._card(bottom, "ui_timer", VALUE)

        self.bar = tk.Canvas(page, height=self.px(3), bg=COLORS["back"], highlightthickness=0)
        self.bar.pack(fill="x", pady=self.px(8))

        buttons = tk.Frame(page, bg=COLORS["back"])
        buttons.pack(side="bottom", fill="x", pady=(self.px(4), 0))
        self.buttons = {}
        for index, (key, color, action) in enumerate((
            ("ui_change", "main", self.change),
            ("ui_check", "plain", self.check),
            ("ui_devices", "plain", self.open_devices),
            ("ui_stop", "stop", self.stop),
            ("ui_setup", "plain", self.open_setup),
            ("ui_settings", "plain", self.open_settings),
            ("ui_history", "plain", self.show_history),
            ("ui_reboot", "plain", self.reboot),
        )):  # fmt: skip
            self.buttons[key] = self._button(buttons, text(key), color, action)
            self._cell(self.buttons[key], index // 4, index % 4, 4, pady=(self.px(8), 0))

        self.autostart = tk.BooleanVar(value=self._autostart_state() == autostart.ON)
        extras = tk.Frame(page, bg=COLORS["back"])
        extras.pack(side="bottom", fill="x", pady=(self.px(8), 0))
        pairs = [tk.Frame(extras, bg=COLORS["back"]) for _ in range(2)]
        for pair in pairs:  # one above the other, to fit small screens
            pair.pack(side=self.end, anchor="n", padx=self._after(8) if pair is pairs[1] else 0)
        self._button(pairs[0], text("ui_phone"), "plain", self.open_phone).pack(fill="x")
        self.updater = self._button(pairs[0], "", "plain", self.update)
        self.updater.pack(fill="x", pady=(self.px(6), 0))
        self._show_update()
        self.buttons["ui_doctor"] = self._button(pairs[1], text("ui_doctor"), "plain", self.self_check)
        self.buttons["ui_doctor"].pack(fill="x", pady=(0, self.px(6)))
        self._button(pairs[1], text("ui_problem"), "plain", self.report_problem).pack(fill="x")
        self.shortcut = self._button(pairs[1], text("ui_shortcut"), "plain", self.make_shortcut)
        if shortcuts.supported() and not shortcuts.exist():
            self.shortcut.pack(fill="x", pady=(self.px(6), 0))
        guard = tk.Frame(extras, bg=COLORS["back"])
        guard.pack(side=self.start)
        if self._autostart_state() != autostart.UNSUPPORTED:
            switch = self._check(guard, "ui_autostart", self.autostart, self.toggle_autostart)
            switch.pack(anchor=self.anchor)
        self.watcher_now = self._paragraph(guard, 520, "text")
        self.watcher_now.pack(anchor=self.anchor)
        self.about_watcher = self._paragraph(guard, 520)
        self.about_watcher.pack(anchor=self.anchor)

        self.log = self._lines(page, COLORS["card"], height=4)
        self.log.pack(fill="both", expand=True)
        # Without this a smaller window would hide the newest line, often an error.
        self.log.bind("<Configure>", lambda _: self.log.see("end"))
        for line in self.log_lines:
            self._draw_line(self.log, *line)
        self.page = page
        self._show_facts()
        self._show_idle()
        return self.root.minsize()[0] <= self.space[0] and self.root.minsize()[1] <= self.space[1]

    def _keep_room(self):
        """No button may end up outside the window, however small it is made."""
        self.root.update_idletasks()
        self.root.minsize(self.page.winfo_reqwidth(), self.page.winfo_reqheight())

    def font(self, size, style="normal"):
        return FONT, round(size * self.text_size / 100), style

    def _before(self, size):
        """Space on the side where reading starts; `_after` is the other side."""
        return (0, self.px(size)) if is_rtl() else (self.px(size), 0)

    def _after(self, size):
        return self._before(size)[::-1]

    def em(self, size):
        """A length that grows with the text."""
        return self.px(size * self.text_size / 100)

    @property
    def language(self):
        return self.settings.window_language

    def _label(self, parent, value, size, color, bold=False):
        return tk.Label(parent, text=value, bg=parent["bg"], fg=COLORS[color],
                        font=self.font(size, "bold" if bold else "normal"))  # fmt: skip

    def _row(self, parent):
        row = tk.Frame(parent, bg=COLORS["back"])
        row.pack(fill="x", pady=(self.px(10), 0))
        return row

    def _cell(self, widget, row, index, count, **options):
        """Put a widget in one of `count` equal columns, counted from the reading side."""
        gap = self.px(8)
        column = count - 1 - index if is_rtl() else index
        # Shared out so that every column loses the same width and the outer edges line up.
        left, right = gap * column // count, gap * (count - 1 - column) // count
        widget.master.columnconfigure(column, weight=1, uniform="cell")
        widget.grid(row=row, column=column, sticky="nsew", padx=(left, right), **options)

    def _card(self, row, key, size, width=0):
        card = tk.Frame(row, bg=COLORS["card"], padx=self.px(14), pady=self.px(8),
                        highlightthickness=1, highlightbackground=COLORS["line"])  # fmt: skip
        self._cell(card, 0, len(row.grid_slaves()), 3 if width else 4)
        self._label(card, text(key), SMALL, "dim").pack(anchor=self.anchor)
        value = self._label(card, EMPTY, size, "dim", bold=True)
        value.configure(width=width, anchor=self.anchor)
        value.pack(anchor=self.anchor)
        return value

    def _show_ip(self, card, value):
        used = {self.ip: "text", self.new_ip: "good", self.old_ip: "warn"}[card]
        card.configure(text=value, fg=COLORS["dim" if value == EMPTY else used])

    def _button(self, parent, label, color, action):
        button = tk.Button(
            parent, text=label, command=action, bg=COLORS[color], fg="white", relief="flat",
            activebackground=COLORS["line"], activeforeground="white", bd=0,
            padx=self.px(12), pady=self.px(6), disabledforeground=COLORS["off_text"],
            font=self.font(SMALL, "bold"), cursor="hand2",
        )  # fmt: skip
        button.bind("<Return>", lambda _: button.invoke())
        button.bind("<FocusIn>", lambda _: button.configure(font=self.font(SMALL, "bold underline")))
        button.bind("<FocusOut>", lambda _: button.configure(font=self.font(SMALL, "bold")))
        return button

    def _enable(self, key, on, color="plain"):
        """A button that cannot be used must not look like one that can."""
        self.buttons[key].configure(state="normal" if on else "disabled",
                                    bg=COLORS[color if on else "off"],
                                    cursor="hand2" if on else "arrow")  # fmt: skip

    def _check(self, parent, key, variable, action=None, label=""):
        """A switch, on the reading side of its label."""
        off, on = self._switch(False), self._switch(True)
        gap = "  "
        label = text(key) if key else directed(label) if label else ""
        label = label and (label + gap if is_rtl() else gap + label)
        button = tk.Checkbutton(
            parent, text=label, variable=variable, command=action,
            bg=parent["bg"], fg=COLORS["text"], selectcolor=parent["bg"], indicatoron=False,
            activebackground=parent["bg"], activeforeground=COLORS["title"], font=self.font(SMALL),
            image=off, selectimage=on, compound=self.start, padx=0, bd=0, relief="flat",
            offrelief="flat", overrelief="flat", cursor="hand2", highlightthickness=1,
            highlightbackground=parent["bg"], highlightcolor=COLORS["title"],
        )  # fmt: skip
        button.images = off, on  # Tk forgets pictures that nothing refers to
        return button

    def _lines(self, parent, color, **options):
        """Lines that can be read, selected and copied, but not changed."""
        lines = tk.Text(
            parent, bg=color, fg=COLORS["text"], font=self.font(BODY), relief="flat",
            padx=self.px(12), pady=self.px(8), wrap="word", state="disabled", spacing1=self.px(2),
            **options,
        )  # fmt: skip
        lines.bindtags((*lines.bindtags(), "WholeLines"))  # after Tk's own reactions
        for event in ("<Enter>", "<Motion>", "<ButtonPress>", "<ButtonRelease>", "<KeyRelease>"):
            self.root.bind_class("WholeLines", event, self._whole_lines)
        for name in ("text", "dim", "good", "warn", "bad"):
            lines.tag_configure(name + "_left", foreground=COLORS[name], justify="left")
            lines.tag_configure(name + "_right", foreground=COLORS[name], justify="right")
        for side in ("left", "right"):
            lines.tag_configure(f"title_{side}", foreground=COLORS["text"], justify=side, font=self.font(BODY, "bold"))
        return lines

    def _switch(self, on):
        width, height, edge = self.em(36), self.em(20), self.em(4)
        knob = height - 2 * edge
        x = edge if on == is_rtl() else width - edge - knob
        image = tk.PhotoImage(master=self.root, width=width, height=height)
        image.put(COLORS["main" if on else "line"], to=(0, 0, width, height))
        image.put("#ffffff" if on else COLORS["dim"], to=(x, edge, x + knob, edge + knob))
        return image

    def _entry(self, parent, value="", **options):
        entry = tk.Entry(parent, bg=COLORS["back"], fg=COLORS["text"], relief="flat",
                         bd=self.px(4), insertbackground=COLORS["text"], font=self.font(BODY),
                         highlightthickness=1, highlightbackground=COLORS["line"],
                         highlightcolor=COLORS["title"], **options)  # fmt: skip
        entry.insert(0, value)
        return entry

    # --- messages from workers -----------------------------------------------------

    def _whole_lines(self, event):
        """Tk keeps marks under the pointer, and draws the two sides of a mark separately.
        That puts the end of an Arabic line at its beginning, so marks go to the line's end
        and whole lines are selected."""
        log = event.widget
        self._mend(log)
        if log.tag_ranges("sel"):
            log.tag_add("sel", "sel.first linestart", "sel.last lineend")
        if event.type == tk.EventType.ButtonRelease or not event.state & HELD:
            log.event_generate("<Leave>")  # or Tk moves its mark back when it draws again

    def _mend(self, log):
        """Moves the marks out of the lines, and says whether one was inside."""
        inside = [m for m in log.mark_names() if log.compare(m, "!=", f"{m} lineend")]
        for mark in inside:
            log.mark_set(mark, f"{mark} lineend")
        return bool(inside)

    def write(self, line, color="text"):
        entry = directed(f"[{time.strftime('%H:%M:%S')}]  {line}"), color, self.start
        self.log_lines = [*self.log_lines[-300:], entry]
        self._draw_line(self.log, *entry)

    def _draw_line(self, lines, line, color, side):
        lines.configure(state="normal")
        for piece in self._pieces(lines, line) if line.startswith(RTL_START) else [line]:
            lines.insert("end", piece + "\n", f"{color}_{side}")
        lines.configure(state="disabled")
        lines.see("end")

    def _pieces(self, lines, line):
        """A long Arabic line in parts that each fit, because Tk mixes up the words of one that
        it has to divide itself."""
        width = max(lines.winfo_width(), lines.winfo_reqwidth()) - 2 * self.px(12) - self.px(6)
        measure, parts = tkfont.Font(self.root, self.font(BODY)).measure, [""]
        for word in line.strip(RTL_START + RTL_END).split(" "):
            longer = f"{parts[-1]} {word}" if parts[-1] else word
            if parts[-1].strip() and (len(longer) > LINE_CHARACTERS - 5 or measure(longer) > width):
                parts.append(word)
            else:
                parts[-1] = longer
        return [directed(part) for part in parts]

    def _emit(self, key, **params):
        self.inbox.put(("log", plain_text(key, **params), "text"))

    def _poll(self):
        # Scheduled first, so that an error in one message cannot freeze the window.
        self.root.after(POLL_MS, self._poll)
        with contextlib.suppress(queue.Empty):
            while True:
                kind, *rest = self.inbox.get_nowait()
                if kind == "log":
                    self.write(*rest)
                else:  # a callback with its result
                    kind(*rest)
                if self.closed:  # by that callback, or while it asked something
                    return
        # A pointer that rests while a dialog opens can leave its mark behind without an event.
        if self._mend(self.log) and not self.log.tag_ranges("sel"):
            self.log.event_generate("<Leave>")
        if self.worker:
            seconds = int(time.monotonic() - self.started)
            self.timer.configure(text=f"{seconds // 60:02}:{seconds % 60:02}")
            self._draw_bar()

    def _draw_bar(self):
        self.bar.delete("all")
        if self.worker:
            width, size = self.bar.winfo_width(), self.bar.winfo_width() // 4
            x = int((time.monotonic() - self.started) * self.px(260)) % (width + size) - size
            x = width - x - size if is_rtl() else x
            self.bar.create_rectangle(x, 0, x + size, self.px(6), fill=COLORS["title"], width=0)

    def run(self, action, done, quiet=False, failed=None):
        """Run `action(service)` in a thread, then `done(result)` here, or `failed(problem)`.
        One at a time."""
        if self.worker:
            return
        gc.collect()  # variables of closed dialogs must be freed here, not in the worker
        self.cancel = threading.Event()
        service = Service(self._emit, Pace(self.cancel))
        service.countdown = lambda seconds: self.inbox.put((self._count_down, seconds))
        self.started = time.monotonic()

        def work():
            try:
                self.inbox.put((self._finish, done, action(service), None, quiet, failed))
            except AppError as e:
                self.inbox.put((self._finish, done, None, e, quiet, failed))
            except Exception as e:
                problem = AppError("unexpected", problem=repr(e))
                self.inbox.put((self._finish, done, None, problem, quiet, failed))

        # Not a daemon: closing the window must not cut off the router logout.
        self.worker = threading.Thread(target=work)
        self._show_busy(cancellable=not quiet)
        self.worker.start()

    def look_aside(self, action, done):
        """`action(service)` in a thread of its own, for what nobody pressed a button for: every
        button stays usable, and nothing is written about it but news. Then `done(result, problem)`.
        `run` may begin meanwhile; it waits for the router."""
        if self.aside:
            return
        gc.collect()  # as in `run`
        self.stop_aside = threading.Event()
        service = Service(lambda key, **params: key in NEWS and self._emit(key, **params), Pace(self.stop_aside))

        def work():
            result = problem = None
            try:
                result = action(service)
            except AppError as e:
                problem = e
            except Exception as e:
                problem = AppError("unexpected", problem=repr(e))
            self.inbox.put((finished, result, problem))

        def finished(result, problem):
            self.aside = None
            done(result, problem)

        self.aside = threading.Thread(target=work)
        self.aside.start()

    def _finish(self, done, result, problem, quiet, failed):
        self.worker = None
        self._show_idle()
        if problem is None:
            done(result)
            return
        stopped = isinstance(problem, Cancelled)
        self.write(problem, "warn" if stopped else "bad")
        if not (quiet or stopped):
            self.result.configure(text=text("ui_failed"), fg=COLORS["bad"])
        if failed:
            failed(problem)

    def _count_down(self, seconds):
        """The internet works during this pause; the button Stop ends it."""
        left = text("ui_next_try", time=f"{seconds // 60}:{seconds % 60:02}")
        self.result.configure(text=left if seconds else text("ui_working"),
                              fg=COLORS["warn" if seconds else "title"])  # fmt: skip

    def _show_busy(self, cancellable):
        for key in self.buttons:
            self._enable(key, key == "ui_stop" and cancellable, "stop")
        self.result.configure(text=text("ui_working"), fg=COLORS["title"])

    def _show_idle(self):
        if self.worker:
            return self._show_busy(True)
        linked = credentials.exist()
        needs_router = ("ui_change", "ui_devices", "ui_reboot")
        cut = linked and household.cuts().own_since  # the first thing to know: it was no accident
        opened = linked and household.wifi_open()
        # The only coloured one.
        next_step = "ui_devices" if cut or opened else "ui_change" if linked else "ui_setup"
        for key in self.buttons:
            on = key != "ui_stop" and (linked or key not in needs_router)
            self._enable(key, on, "main" if key == next_step else "plain")
        strangers = household.strangers() if linked else 0
        label = text("ui_devices_new", count=strangers) if strangers else text("ui_devices")
        self.buttons["ui_devices"].configure(text=label)
        state = ("ui_ready", "text") if linked else ("ui_not_linked", "warn")
        if cut or opened:
            state = "ui_line_cut" if cut else "ui_wifi_is_open", "warn"
        self.result.configure(text=text(state[0]), fg=COLORS[state[1]])
        running = watcher.is_running()
        self.watching.configure(text=text("ui_running" if running else "ui_stopped"),
                                fg=COLORS["good" if running else "dim"])  # fmt: skip
        self._show_facts()
        self._draw_bar()

    def _saved_login(self):
        try:
            return credentials.load()
        except AppError:
            return None

    def _model(self, saved):
        models = routers.available()
        return models.get(saved.model if saved else None) or models[routers.DEFAULT]

    def _show_facts(self):
        """Is the router linked, and what does the watcher do? Without this it is not clear
        that the password need not be typed again, or whether something interrupts the internet."""
        now = "running" if watcher.is_running() else "stopped"
        later = "auto" if self.autostart.get() else "manual"
        self.watcher_now.say(plain_text(f"ui_watcher_{now}_{later}"))
        self.about_watcher.say(" ".join(self._watcher_facts()))
        saved = self._saved_login()
        title = self._model(saved).title
        key = ("ui_linked" if vault.encrypts() else "ui_linked_plain") if saved else "ui_unlinked"
        self.linked.configure(text="✓" if saved else "")
        self.model.configure(text=text(key, title=title), fg=COLORS["good" if saved else "warn"])
        self.buttons["ui_setup"].configure(text=text("ui_relink" if saved else "ui_setup"))
        self._keep_room()

    def _watcher_facts(self):
        """What the watcher does with the present settings, and whether it interrupts anything."""
        s = self.settings
        yield plain_text("ui_watcher_heals" if s.heal else "ui_watcher_looks", seconds=s.watch_seconds)
        if s.rotate_minutes:
            yield plain_text("ui_watcher_rotates", minutes=s.rotate_minutes)
        if s.change_on_start:
            yield plain_text("ui_watcher_on_start")
        if not (s.rotate_minutes or s.change_on_start):
            yield plain_text("ui_watcher_safe")

    # --- actions -------------------------------------------------------------------

    def _show_public(self, found, quiet=False):
        self._show_ip(self.ip, found.ip or EMPTY)
        online = found.online
        self.online.configure(text=text("ui_online" if online else "ui_offline"),
                              fg=COLORS["good" if online else "bad"])  # fmt: skip
        if found.warp and not quiet:
            self.write(text("warp_on"), "warn")

    def refresh_ip(self):
        self.run(lambda service: service.public_ip(self.settings), self._show_public, quiet=True)

    def check(self):
        """One sentence first. The details need a login, so only a linked router has them."""
        def look(service):
            health = service.health()
            self.inbox.put((self._show_health, health))
            linked = credentials.exist() and health.router
            return service.status(health.public) if linked and not health.public.warp else None

        def done(status):
            if not status:
                return
            for c in status.shown:
                active = c is status.active
                line = text("active_connection" if active else "target", name=c.name, ip=c.ipv4 or c.status)
                self.write(line, "good" if active else "dim")
            if status.hidden:
                self.write(text("connections_hidden", count=status.hidden), "dim")
            if status.active:
                self.write(text(f"kind_{status.active.kind}"))

        self.run(look, done)

    def _show_health(self, health):
        self._show_public(health.public, quiet=True)
        self.write(plain_text(health.key, **health.params), "good" if health.good else "warn")
        if health.gateway:
            self.write(plain_text("gateway_elsewhere", gateway=health.gateway), "warn")

    def change(self):
        if not self._load_settings().ask_change or self._ask("ask_change", text("ui_change")):
            self.run(lambda service: service.change(), self._show_outcome)

    def _show_outcome(self, outcome):
        color = "good" if outcome.changed else "warn"
        self._show_ip(self.old_ip, outcome.before)
        self._show_ip(self.new_ip, outcome.after if outcome.changed else EMPTY)
        self._show_ip(self.ip, outcome.after or EMPTY)
        self.result.configure(text=text("ui_changed" if outcome.changed else "ui_not_changed"),
                              fg=COLORS[color])  # fmt: skip
        self.write(text(outcome.reason, before=outcome.before, after=outcome.after), color)

    def stop(self):
        self.cancel.set()
        self.buttons["ui_stop"].configure(state="disabled")

    def open_devices(self):
        DevicesDialog(self, directed, COLORS)

    def _end_cuts(self):
        """The watcher does this too, but it may be off, and the computer may have been."""
        control = Control(Service(self._emit, Pace(self.cancel)))
        due = credentials.exist() and not self.worker and control.is_due()
        self.root.after(DUE_AGAIN_MS if due else DUE_MS, self._end_cuts)
        if due:
            self.run(lambda service: Control(service).catch_up(), lambda _: self.refresh_ip(), quiet=True)

    def reboot(self):
        if self._ask("ask_reboot", text("ui_reboot"), "stop", hold=True):
            self.run(lambda service: service.reboot(), lambda _: None)

    def self_check(self):
        def done(results):
            for level, key, params in results:
                mark, color = LEVELS[level]
                self.write(f"{mark} {text(key, **params)}", color)

        self.run(lambda service: list(doctor.run(service)), done)

    def _look_for_update(self):
        """In a thread of its own, so the window never waits for GitHub."""
        with contextlib.suppress(AppError, OSError):
            self.inbox.put((self._show_update, updates.daily()))

    def _show_update(self, *newer):
        if newer:
            self.newer = newer[0]
        label = text("ui_update_to", version=self.newer) if self.newer else text("ui_update")
        self.updater.configure(text=label, bg=COLORS["main" if self.newer else "plain"])

    def update(self):
        def offer(release):
            self._show_update(release and release.version)
            if not release:
                self.write(plain_text("update_none", version=__version__), "good")
            elif self._ask("ask_update", self.updater["text"], version=release.version):
                self.run(lambda _: updates.install(release, self._emit), restart, quiet=True)

        def restart(_):
            paths.launch("gui")
            self.close()

        self.run(lambda _: updates.find(), offer, quiet=True)

    def _autostart_state(self):
        try:
            return autostart.state()
        except (AppError, OSError):
            return autostart.OFF

    def toggle_autostart(self):
        try:
            (autostart.enable if self.autostart.get() else autostart.disable)()
        except (AppError, OSError) as e:
            self.write(text("error", problem=e), "bad")
        state = self._autostart_state()
        self.autostart.set(state == autostart.ON)
        self.write(text(f"autostart_{state}"))
        self.root.after(1500, self._show_idle)  # the watcher needs a moment to start

    def speak(self, language):
        try:
            self.settings = config.update({"window_language": language})
        except AppError as e:
            return self.write(e, "bad")
        self._rebuild()

    def resize_text(self, step):
        self.set_text_size(self._possible_size(self.text_size + step))

    def _possible_size(self, size):
        rules = config.FIELDS["text_size"].metadata
        return min(max(size, rules["low"]), rules["high"])

    def zoom(self, direction):
        """From the keyboard or the wheel: 1 is bigger, -1 is smaller and 0 is the normal size."""
        size = (self.wanted_size or self.text_size) + direction * TEXT_STEP
        self.wanted_size = self._possible_size(size) if direction else config.FIELDS["text_size"].default
        if not self.zooming:
            self.zooming = self.root.after(ZOOM_PAUSE_MS, self._finish_zoom)

    def _finish_zoom(self):
        wanted, self.wanted_size, self.zooming = self.wanted_size, None, None
        boxes = [c for c in self.root.winfo_children() if isinstance(c, tk.Toplevel)]
        reopen = [getattr(box, "reopen", None) for box in boxes]
        # Drawing again closes the dialogs. One with something typed in it is left alone.
        if wanted != self.text_size and all(reopen):
            self.set_text_size(wanted)
            for action in reopen:
                action()

    def set_text_size(self, wanted):
        """As far as the screen allows. Kept for the next start."""
        try:
            self.settings = config.update({"text_size": wanted})
            self._rebuild()
            if self.text_size < wanted:
                self.settings = config.update({"text_size": self.text_size})
                if not (self.log_lines and plain_text("ui_text_biggest") in self.log_lines[-1][0]):
                    self.write(plain_text("ui_text_biggest"), "warn")
        except AppError as e:
            self.write(e, "bad")

    def make_shortcut(self):
        def done(_):
            self.shortcut.pack_forget()
            self.write(text("shortcut_made"), "good")

        self.run(lambda service: shortcuts.create(), done)

    def _rebuild(self):
        """Draw everything again after the language, the text size or the theme changed."""
        set_language(self.language)
        shown = [card["text"] for card in (self.ip, self.new_ip, self.old_ip)]
        size = self.root.winfo_width(), self.root.winfo_height()
        self._build()
        if self.root.state() != "zoomed":
            self._widen(*size)
        for card, value in zip((self.ip, self.new_ip, self.old_ip), shown, strict=True):
            self._show_ip(card, value)
        if not self.worker:
            self.refresh_ip()

    def _ask(self, key, yes, color="main", hold=False, **params):
        """Wait for an answer. A red button deletes something or cuts the internet for minutes.
        Enter, Escape and closing the question all mean no. With `hold` the button must be held:
        for the whole home at once, and for what cannot be undone."""
        box, question = self._dialog("app_title", "text")
        question.say(plain_text(key, **params))
        question.grid(row=0, column=0, columnspan=2, sticky=self.anchor, padx=self.px(6))
        answer = []

        def agree():
            answer.append(True)
            box.destroy()

        if hold:
            note = self._paragraph(box, 460)
            note.say(plain_text("ui_hold_note"))
            note.grid(row=1, column=0, columnspan=2, sticky=self.anchor, padx=self.px(6), pady=(self.px(8), 0))
        no = self._dialog_buttons(box, 2, agree, yes, color, "ui_cancel")
        if hold:
            self._must_hold(box.act, agree)
        self._place(box)
        no.focus_set()
        self.root.wait_window(box)
        return bool(answer)

    def _must_hold(self, button, action):
        """`action` runs only after the button was held for a while; its colour shows how long."""
        plain, full = COLORS["plain"], COLORS["stop"]
        state = {"timer": None, "steps": 0}

        def color(share):
            parts = [(int(plain[i:i + 2], 16), int(full[i:i + 2], 16)) for i in (1, 3, 5)]
            return "#" + "".join(f"{round(a + (b - a) * share):02x}" for a, b in parts)

        def release(_=None):
            if state["timer"]:
                self.root.after_cancel(state["timer"])
            state.update(timer=None, steps=0)
            if self.is_open(button):
                button.configure(bg=full)

        def step():
            if not self.is_open(button):  # Escape closed the question meanwhile
                return None
            state["steps"] += 1
            if state["steps"] > HOLD_STEPS:
                state["timer"] = None
                return action()
            button.configure(bg=color(state["steps"] / HOLD_STEPS), activebackground=color(state["steps"] / HOLD_STEPS))
            state["timer"] = self.root.after(HOLD_MS // HOLD_STEPS, step)
            return None

        def press(_=None):
            if not state["timer"]:  # a held key repeats itself
                step()

        def slide(event):  # every move comes here until the mouse button is let go
            if not (0 <= event.x < button.winfo_width() and 0 <= event.y < button.winfo_height()):
                release()

        button.configure(command=lambda: None)
        button.unbind("<Return>")
        button.bind("<B1-Motion>", slide)
        for event in ("<ButtonPress-1>", "<KeyPress-space>", "<KeyPress-Return>"):
            button.bind(event, press)
        for event in ("<ButtonRelease-1>", "<KeyRelease-space>", "<KeyRelease-Return>", "<FocusOut>"):
            button.bind(event, release, add=True)

    def _copy(self, value, notice, then=""):
        """Copy, and say so for a moment in `notice`, which says `then` after that."""
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        notice.configure(text=text("ui_copied"))

        def fade():
            if self.is_open(notice):
                notice.configure(text=then)

        self.root.after(NOTICE_MS, fade)

    def close(self):
        """Stop the current work. The thread finishes its logout after the window is gone."""
        if self.closed:
            return
        self.closed = True
        self.cancel.set()
        self.stop_aside.set()
        for timer in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.tk.call("after", "cancel", timer)
        self.root.destroy()

    def is_open(self, widget):
        """Tk cannot even be asked this once the whole window is closed. Timers belong to the
        root: one that belongs to a widget is reported as an error when the widget closed first."""
        return not self.closed and widget.winfo_exists()

    # --- dialogs -------------------------------------------------------------------

    def _dialog(self, key, color="bad", resizable=False):
        """A new dialog, and a paragraph for problems that is not placed yet."""
        box = tk.Toplevel(self.root, bg=COLORS["card"], padx=self.px(20), pady=self.px(16))
        box.title(text(key))
        box.transient(self.root)
        box.resizable(resizable, resizable)  # before the dark title bar, which this would undo
        _dress(box)
        box.bind("<Escape>", lambda _: box.destroy())
        box.bind("<Destroy>", lambda event: self._closed(event.widget is box))
        return box, self._paragraph(box, 460, color)

    def _closed(self, whole):
        """Free the pictures of a dialog that was closed during work. If the worker's thread did
        that, each picture would hold it up for a second."""
        if whole and (self.worker or self.aside) and not self.closed:
            self.root.after_idle(gc.collect)

    def _place(self, box):
        """Centre a dialog over the window and make it the only active one."""
        box.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - box.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - box.winfo_reqheight()) // 2
        # A tall dialog must not reach below the screen, where its buttons would be lost.
        y = min(y, self.space[1] - box.winfo_reqheight())
        box.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        with contextlib.suppress(tk.TclError):  # the window may be minimised
            box.grab_set()

    def _cover(self, box):
        """Lay a dialog that has a lot to show over the maximised window. Maximised itself, it
        would also cover the taskbar. Returns whether it did."""
        root = self.root
        if not self.settings.full_window or root.state() != "zoomed":
            return False
        box.update_idletasks()
        x = root.winfo_rootx() - (box.winfo_rootx() - box.winfo_x())
        y = root.winfo_rooty() - (box.winfo_rooty() - box.winfo_y())
        width, height = root.winfo_width(), root.winfo_height()
        most = box.maxsize()  # by default a little less than the screen with some versions of Tk
        box.maxsize(max(width, most[0]), max(height, most[1]))
        box.geometry(f"{width}x{height}+{x}+{y}")
        return True

    def _menu_look(self):
        return {"bg": COLORS["back"], "fg": COLORS["text"], "font": self.font(SMALL),
                "activebackground": COLORS["line"], "activeforeground": "white"}  # fmt: skip

    def _paragraph(self, parent, width, color="dim", size=SMALL):
        return Paragraph(parent, self.em(width), self.font(size), self.start, color)

    def _grid(self, box, row, label, widget, hint=None):
        """One label and one field, mirrored for right-to-left languages."""
        name, value = (1, 0) if is_rtl() else (0, 1)
        words = tk.Frame(box, bg=COLORS["card"])
        words.grid(row=row, column=name, sticky=self.anchor, padx=self.px(6))
        self._label(words, label, SMALL, "text").pack(anchor=self.anchor)
        if hint:
            about = self._paragraph(words, 430, size=SMALL - 1)
            about.say(hint)
            about.pack(anchor=self.anchor)
        stretch = self.anchor if isinstance(widget, tk.Checkbutton) else "ew"
        widget.grid(row=row, column=value, sticky=stretch, padx=self.px(6), pady=self.px(4))

    def _dialog_buttons(self, box, row, save, label=None, color="main", close="ui_close"):
        """The button that acts, and the one that only closes, which is returned."""
        line = tk.Frame(box, bg=COLORS["card"])
        line.grid(row=row, column=0, columnspan=2, pady=(self.px(12), 0))
        act = box.act = self._button(line, label or text("ui_save"), color, save)
        leave = self._button(line, text(close), "plain", box.destroy)
        for button in (act, leave):
            button.pack(side=self.start, padx=self.px(4))
        return leave

    def show_history(self):
        """Every event, newest last, to read, copy, save or clear."""
        box, problem_line = self._dialog("ui_history")
        top = tk.Frame(box, bg=COLORS["card"])
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, self.px(8)))
        self._label(top, text("ui_period"), SMALL, "dim").pack(side=self.start, padx=self._after(8))
        names = {text(f"period_{days}"): days for days in PERIODS}
        chosen = tk.StringVar(box, next(iter(names)))
        self._menu(top, chosen, names, lambda _: show()).pack(side=self.start)
        totals = self._label(top, "", SMALL, "dim")
        totals.pack(side=self.start, padx=self._before(16))
        lines = self._lines(box, COLORS["back"], width=76, height=14)
        bar = ttk.Scrollbar(box, command=lines.yview)
        lines.configure(yscrollcommand=bar.set)
        words, side = (1, 0) if is_rtl() else (0, 1)
        lines.grid(row=1, column=words, sticky="nsew")
        bar.grid(row=1, column=side, sticky="ns")
        box.columnconfigure(words, weight=1)
        everything = history.read()
        row = tk.Frame(box, bg=COLORS["card"])
        row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(self.px(12), 0))
        copied = self._label(row, "", SMALL, "good")

        def period():
            return history.recent(names[chosen.get()])

        def written(events):
            for e in events:
                line = plain_text("history_line", time=e["time"], event=plain_text("event_" + e["event"]),
                                  before=e["before"] or "-", after=e["after"] or "-")  # fmt: skip
                yield f"{line}  ({history.explain(e)})" if history.tries(e) else line

        def show():
            events = period()
            lines.configure(state="normal")
            lines.delete("1.0", "end")
            empty = plain_text("history_empty_period" if everything else "history_empty")
            for line in list(written(events)) or [empty]:
                self._draw_line(lines, directed(line), "text" if events else "dim", self.start)
            found = history.totals(events)
            totals.configure(text=text("history_totals", **found) if found["tried"] else "")
            for button in (copy, save):
                button.configure(state="normal" if events else "disabled")

        def steps():
            self._copy(privacy.clean(f"{plain_text('app_title')} {__version__}\n" + "\n".join(self._steps())), copied)

        def to_file():
            path = filedialog.asksaveasfilename(
                parent=box, title=plain_text("ui_save_csv"), defaultextension=".csv",
                initialfile="we-ip-history.csv", filetypes=[("CSV", "*.csv")],
            )  # fmt: skip
            if not path:
                return
            events = period()
            try:
                history.save_csv(Path(path), events, lambda event: plain_text("event_" + event))
            except OSError as e:
                return problem_line.say(e)
            self.write(plain_text("history_saved", count=len(events), path=path), "good")
            box.destroy()

        def clear():
            box.destroy()  # only one dialog can be the active one
            if self._ask("ask_clear_history", text("ui_clear_history"), "stop", hold=True):
                try:
                    history.clear()
                    self.write(plain_text("history_cleared"), "good")
                except OSError as e:
                    self.write(e, "bad")

        copy = self._button(row, text("ui_copy_history"), "plain",
                            lambda: self._copy(privacy.clean("\n".join(written(period()))), copied))  # fmt: skip
        save = self._button(row, text("ui_save_csv"), "plain", to_file)
        wipe = self._button(row, text("ui_clear_history"), "plain", clear)
        wipe.configure(state="normal" if everything else "disabled")
        for button in (copy, save, self._button(row, text("ui_copy_steps"), "plain", steps), wipe):
            button.pack(side=self.start, padx=self._after(8))
        self._button(row, text("ui_close"), "plain", box.destroy).pack(side=self.end)
        problem_line.grid(row=3, column=0, columnspan=2, sticky=self.anchor)
        copied.pack(side=self.start)
        show()
        self._place(box)

    def _steps(self):
        return [line.strip(RTL_START + RTL_END) for line, *_ in self.log_lines]

    def report_problem(self):
        """Shows what would be written on GitHub, and opens the page. The user sends it there."""
        body = problem.report(self._steps(), self._model(self._saved_login()).title)
        box, _ = self._dialog("ui_problem")
        note = self._paragraph(box, 640, "text")
        note.say(plain_text("problem_note"))
        note.pack(anchor=self.anchor)
        shown = self._lines(box, COLORS["back"], width=72, height=12)
        shown.pack(fill="both", expand=True, pady=(self.px(10), 0))
        for line in body.splitlines():
            self._draw_line(shown, directed(line), "text", self.start)
        shown.see("1.0")
        row = tk.Frame(box, bg=COLORS["card"])
        row.pack(fill="x", pady=(self.px(12), 0))
        copied = self._label(row, "", SMALL, "good")
        visit = self._button(row, text("ui_open_github"), "main", lambda: webbrowser.open(problem.link(body)))
        copy = self._button(row, text("ui_copy_text"), "plain", lambda: self._copy(body, copied))
        for button in (visit, copy):
            button.pack(side=self.start, padx=self._after(8))
        copied.pack(side=self.start)
        self._button(row, text("ui_close"), "plain", box.destroy).pack(side=self.end)
        self._place(box)

    def open_setup(self):
        box, problem = self._dialog("ui_setup")
        models = {cls.title: cls for cls in routers.available().values()}
        saved = self._saved_login()
        first = self._model(saved)
        chosen = tk.StringVar(box, first.title)
        host = self._entry(box, saved.host if saved else routers.address(first), width=30)
        user = self._entry(box, saved.user if saved else first.default_user)
        secret = tk.Frame(box, bg=COLORS["card"])
        password = self._entry(secret, show="•")

        def paste():
            pasted = editing.replace(password)
            problem.say("" if pasted else plain_text("ui_nothing_to_paste"))
            password.focus_set()

        self._button(secret, text("edit_paste"), "plain", paste).pack(side=self.end, padx=self._before(8))
        password.pack(side=self.start, fill="x", expand=True)
        rows = [("ui_host", host), ("ui_user", user), ("ui_password", secret)]
        if len(models) > 1:

            def use_defaults(title):
                user.delete(0, "end")
                user.insert(0, models[title].default_user)

            rows.insert(0, ("ui_model", self._menu(box, chosen, models, use_defaults)))
        for row, (key, widget) in enumerate(rows):
            self._grid(box, row, text(key), widget)
        after = len(rows)
        # Typing it blind is risky: three mistakes lock the router.
        shown = tk.BooleanVar(box, False)
        self._check(box, "ui_show_password", shown,
                    lambda: password.configure(show="" if shown.get() else "•")).grid(
            row=after, column=0 if is_rtl() else 1, sticky=self.anchor, padx=self.px(6))  # fmt: skip
        note = self._paragraph(box, 420, "good" if saved else "warn")
        note.say(plain_text("ui_relink_note" if saved else "ui_password_note"))
        note.grid(row=after + 1, column=0, columnspan=2, sticky=self.anchor,
                  padx=self.px(6), pady=(self.px(8), 0))  # fmt: skip
        problem.grid(row=after + 2, column=0, columnspan=2, sticky=self.anchor, padx=self.px(6))

        def save(_=None):
            model = models[chosen.get()].model
            values = host.get().strip(), user.get().strip(), password.get(), model
            if not values[2]:
                return problem.say(plain_text("password_empty"))
            usual = models[chosen.get()].default_host
            box.destroy()
            known = usual, saved.host if saved else usual
            if values[0] not in known and not self._ask("ask_host", text("ui_use_address"), host=values[0], usual=usual):
                return None
            return self._link(*values)

        password.bind("<Return>", save)
        self._dialog_buttons(box, after + 3, save, text("ui_setup"))
        self._place(box)
        password.focus_set()

    def _link(self, host, *login):
        """Try the login once. When nothing answers at this address, no password was sent, so the
        address that the system knows can still be offered."""
        def failed(e):
            found = network.gateway()
            if e.code != "router_unreachable" or not found or found == host:
                return
            if self._ask("ask_gateway", text("ui_use_address"), host=host, gateway=found):
                self._link(found, *login)

        self.run(lambda service: service.setup(host, *login), lambda _: self.check(), failed=failed)

    def open_phone(self):
        """The switch, and what to type on the phone. The watcher runs the page."""
        box, problem = self._dialog("ui_phone")
        box.reopen = self.open_phone
        on = tk.BooleanVar(box, self._load_settings().phone)
        details = tk.Frame(box, bg=COLORS["card"])
        words = tk.Frame(details, bg=COLORS["card"])
        words.pack(side=self.start, anchor="n")
        picture = tk.Label(details, bd=0)
        address, code = self._shown(words, VALUE + 3, "good"), self._shown(words, BIG, "text")
        copied = self._label(words, "", SMALL, "good")

        for label, field, button, value in (
            ("phone_open_label", address, "ui_copy_link", address.get),
            # Without the space, which is there only to make it easier to read.
            ("phone_code_label", code, "ui_copy_code", lambda: phone.access().code),
        ):
            title = self._label(words, text(label), SMALL, "dim")
            title.pack(anchor=self.anchor, pady=(self.px(10), 0))
            row = tk.Frame(words, bg=COLORS["card"])
            row.pack(fill="x")
            field.pack(in_=row, side=self.start)
            field.lift()
            copier = self._button(row, text(button), "plain", lambda value=value: self._copy(value(), copied))
            copier.pack(side=self.end, padx=self._before(12))
            field.copier = copier

        def renew():
            phone.renew()
            show()

        def show():
            settings = self._load_settings()
            if settings.phone:
                url = phone.url(settings)
                self._fill(address, url or text("phone_no_network"))
                address.copier.configure(state="normal" if url else "disabled")
                self._fill(code, phone.access().shown_code)
                self._show_qr(picture, url)
                details.grid(row=1, column=0, sticky=self.anchor)
            else:
                details.grid_remove()

        def switch():
            try:
                self.settings = config.update({"phone": on.get()})
                if on.get() and not watcher.is_running():
                    autostart.start_now()
                    self.root.after(1500, self._show_idle)
            except (AppError, OSError) as e:
                on.set(not on.get())
                problem.say(e)
            show()

        self._check(box, "setting_phone", on, switch).grid(row=0, column=0, sticky=self.anchor)
        last = tk.Frame(words, bg=COLORS["card"])
        last.pack(fill="x", pady=(self.px(10), 0))
        self._button(last, text("phone_new_code"), "plain", renew).pack(side=self.start)
        copied.pack(in_=last, side=self.start, padx=self._before(12))
        copied.lift()
        note = self._paragraph(box, 420)
        note.say(plain_text("phone_note"))
        note.grid(row=2, column=0, sticky=self.anchor, pady=(self.px(12), 0))
        problem.grid(row=3, column=0, sticky=self.anchor)
        close = self._button(box, text("ui_close"), "plain", box.destroy)
        close.grid(row=4, column=0, pady=(self.px(12), 0))
        show()
        self._place(box)

    def _shown(self, parent, size, color):
        """Text that cannot be changed, but can be selected and copied."""
        return tk.Entry(parent, state="readonly", readonlybackground=parent["bg"], fg=COLORS[color],
                        relief="flat", bd=0, highlightthickness=0, justify=self.start,
                        font=self.font(size, "bold"))  # fmt: skip

    def _fill(self, field, value):
        field.configure(state="normal", width=len(value))
        field.delete(0, "end")
        field.insert(0, value)
        field.configure(state="readonly")

    def _show_qr(self, label, value):
        """For the phone's camera: dark on white, with a white edge, or cameras do not see it."""
        rows = qr.matrix(value) if value else None
        if not rows:
            return label.pack_forget()
        dot, size = self.px(5), len(rows) + 2 * qr.QUIET
        label.image = tk.PhotoImage(master=label, width=size * dot, height=size * dot)
        label.image.put("white", to=(0, 0, size * dot, size * dot))
        for y, row in enumerate(rows, qr.QUIET):
            for x, dark in enumerate(row, qr.QUIET):
                if dark:
                    label.image.put("black", to=(x * dot, y * dot, (x + 1) * dot, (y + 1) * dot))
        label.configure(image=label.image)
        label.pack(side=self.end, anchor="n", padx=self._before(20), pady=(self.px(10), 0))

    def _menu(self, parent, variable, names, action=None):
        menu = tk.OptionMenu(parent, variable, *names, command=action)
        look = self._menu_look()
        menu.configure(relief="flat", bd=0, pady=self.px(5), indicatoron=False, cursor="hand2",
                       highlightthickness=1, highlightbackground=COLORS["line"],
                       highlightcolor=COLORS["title"], **look)  # fmt: skip
        arrow = tk.PhotoImage(master=parent, width=self.px(20), height=self.px(5))
        for y in range(self.px(5)):
            arrow.put(COLORS["dim"], to=(self.px(5) + y, y, self.px(15) - y, y + 1))
        menu.configure(image=arrow, compound=self.end)
        menu.arrow = arrow
        menu["menu"].configure(bd=0, **look)
        return menu

    def open_settings(self):
        """Built from the declarations in config.py, so a new setting appears by itself."""
        self.settings = self._load_settings()
        box, problem = self._dialog("ui_settings")
        tabs = tk.Frame(box, bg=COLORS["card"])
        tabs.grid(row=0, column=0, sticky="ew", pady=(0, self.px(12)))
        pages, buttons, readers = {}, {}, {}

        def show(group):
            pages[group].tkraise()
            for name, button in buttons.items():
                button.configure(bg=COLORS["line" if name == group else "card"],
                                 fg=COLORS["title" if name == group else "text"])  # fmt: skip

        for group in config.GROUPS:
            # All pages share one cell, so the dialog keeps its size when switching.
            pages[group] = tk.Frame(box, bg=COLORS["card"])
            pages[group].grid(row=1, column=0, sticky="nsew")
            pages[group].columnconfigure(0 if is_rtl() else 1, weight=1)
            buttons[group] = self._button(tabs, text("group_" + group), "card", lambda g=group: show(g))
            buttons[group].pack(side=self.start)
        for row, (name, f) in enumerate(config.FIELDS.items()):
            page = pages[f.metadata["group"]]
            widget, readers[name] = self._field(page, f, getattr(self.settings, name))
            hint = "hint_" + name
            self._grid(page, row, text("setting_" + name), widget, plain_text(hint) if has(hint) else None)
        problem.grid(row=2, column=0, sticky=self.anchor, padx=self.px(6))

        def save():
            drawn = self.language, self.text_size, self.settings.theme
            try:
                self.settings = config.update({name: read() for name, read in readers.items()})
            except AppError as e:
                name = e.params.get("name")
                if name in config.FIELDS:  # show the setting by its label, on its own page
                    show(config.FIELDS[name].metadata["group"])
                    e = AppError(e.code, **e.params | {"name": plain_text("setting_" + name)})
                return problem.say(e)
            box.destroy()
            if drawn != (self.language, self.settings.text_size, self.settings.theme):
                self._rebuild()
            self._show_idle()  # the line about the watcher may have changed
            self.write(plain_text("ui_saved"), "good")

        show(config.GROUPS[0])
        self._about(box).grid(row=3, column=0, sticky="ew", padx=self.px(6), pady=(self.px(12), 0))
        self._dialog_buttons(box, 4, save)
        self._place(box)

    def _about(self, parent):
        """Which version this is, and where its code and new versions are."""
        row = tk.Frame(parent, bg=COLORS["card"])
        self._label(row, text("ui_version", version=__version__), SMALL, "dim").pack(side=self.start)
        copied = self._label(row, "", SMALL, "good")
        copy = self._button(row, text("ui_copy_link"), "plain", lambda: self._copy(updates.PAGE, copied))
        visit = self._button(row, text("ui_open_github"), "plain", lambda: webbrowser.open(updates.PAGE))
        for button in (copy, visit):
            button.pack(side=self.end, padx=self._before(8))
        copied.pack(side=self.end)
        return row

    def _field(self, page, f, value):
        """The right widget for a setting, and a function that reads it."""
        if isinstance(value, bool):
            variable = tk.BooleanVar(page, value)
            return self._check(page, None, variable), variable.get
        if "options" in f.metadata:
            options = f.metadata["options"]()
            named = {language_name(o) if o in languages() else text("choice_" + o): o for o in options}
            label = next(name for name, option in named.items() if option == value)
            variable = tk.StringVar(page, label)
            return self._menu(page, variable, named), lambda: named[variable.get()]
        shown = ", ".join(value) if isinstance(value, tuple) else value
        entry = self._entry(page, shown, width=34)
        return entry, entry.get


def _icon(root):
    """Our own icon instead of Tk's feather, once for all windows. Tk 8.6 never frees the icon of
    a single window, and Windows stops a program that holds too many."""
    if sys.platform == "win32":
        root.iconbitmap(default=shortcuts.ICON)
        root.iconbitmap(shortcuts.ICON)  # sharper in the taskbar
    else:
        root.icon = tk.PhotoImage(master=root, file=shortcuts.ICON.with_suffix(".png"))
        root.iconphoto(True, root.icon)


def _dress(window):
    """A dark title bar where Windows has one."""
    if sys.platform != "win32":
        return
    import ctypes

    window.update_idletasks()
    dark = ctypes.c_int(1)
    with contextlib.suppress(OSError, AttributeError):
        handle = ctypes.windll.user32.GetParent(window.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 20, ctypes.byref(dark), 4)


def _sharp_text():
    """Without this Windows stretches the window, which blurs it on scaled screens."""
    if sys.platform == "win32":
        import ctypes

        with contextlib.suppress(OSError, AttributeError):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            # Otherwise the taskbar shows Python's icon.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(paths.APP)


def new_root(tries=5):
    """Tk on Windows now and then fails to open its own start-up files, for example while an
    antivirus is scanning them. Trying again a moment later works."""
    for left in reversed(range(tries)):
        try:
            return tk.Tk()
        except tk.TclError:
            if not left:
                raise
            time.sleep(0.3)


def fill_screen(window):
    """Maximised, with its title bar and the taskbar. Made smaller, it has its usual size."""
    with contextlib.suppress(tk.TclError):  # not every window manager can
        if sys.platform != "win32":
            window.attributes("-zoomed", True)
        elif window.state() == "normal":  # not closed, minimised, or maximised already
            window.state("zoomed")


def main():
    _sharp_text()
    root = new_root()

    def crashed(kind, error, trace):
        """There is no console to print to, so an unexpected error must be shown."""
        messagebox.showerror(text("app_title"), text("unexpected", problem=repr(error)))

    root.report_callback_exception = crashed
    window = Window(root)
    if window.settings.full_window:
        fill_screen(root)
        root.after(500, fill_screen, root)  # again, in case Windows was not ready to show it
    root.mainloop()
    for thread in (window.worker, window.aside):
        if thread:  # let it log out of the router. Tk objects must also be freed by this thread
            thread.join()
    return 0
