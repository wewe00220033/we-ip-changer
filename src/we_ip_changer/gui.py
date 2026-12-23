"""The window. It only shows things: every action is a call to `Service`, run in a worker
thread that reports back through a queue, because Tk may be touched by one thread only."""

import contextlib
import gc
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

from we_ip_changer import (
    autostart, config, credentials, doctor, history, paths, phone, routers, watcher,
)  # fmt: skip
from we_ip_changer.errors import AppError, Cancelled
from we_ip_changer.i18n import is_rtl, language_name, languages, set_language
from we_ip_changer.i18n import text as plain_text
from we_ip_changer.pace import Pace
from we_ip_changer.service import Service

COLORS = {
    "back": "#0b1020", "card": "#141c30", "line": "#24304d", "text": "#e8edf7",
    "dim": "#93a0ba", "title": "#2dd4ee", "good": "#34d399", "warn": "#fbbf24",
    "bad": "#f87171", "main": "#047857", "stop": "#b91c1c", "plain": "#2b3a55",
    "off": "#161f33", "off_text": "#7886a3",
}  # fmt: skip
FONT = "Segoe UI"
EMPTY = "—"
IP_WIDTH = 14  # characters; enough room for 255.255.255.255
LEVELS = {doctor.OK: ("✓", "good"), doctor.WARN: ("!", "warn"), doctor.FAIL: ("✗", "bad")}
POLL_MS = 100
RTL_START, RTL_END = "\u202b", "\u202c"  # Unicode's right-to-left embedding


def directed(value):
    """Tk always lays out a line as left-to-right, which scrambles Arabic mixed with English
    words or numbers. The invisible marks tell Windows the real direction."""
    return f"{RTL_START}{value}{RTL_END}" if is_rtl() else value


def text(key, **params):
    return directed(plain_text(key, **params))


class Window:
    def __init__(self, root):
        self.root = root
        self.inbox = queue.Queue()
        self.worker = None
        self.cancel = threading.Event()
        self.started = 0.0
        self.log_lines = []
        self.settings = self._load_settings()
        set_language(self.settings.window_language)
        root.configure(bg=COLORS["back"])
        self.scale = root.winfo_fpixels("1i") / 96  # 1.0 at 100% display scaling
        width = min(self.px(900), root.winfo_screenwidth() - self.px(40))
        height = min(self.px(640), root.winfo_screenheight() - self.px(100))
        root.geometry(f"{width}x{height}")
        root.protocol("WM_DELETE_WINDOW", self.close)
        _dress(root)
        self._build()
        self.write(plain_text("ui_hint_ready" if credentials.exist() else "ui_hint_link"), "dim")
        self._poll()
        self.refresh_ip()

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
        """Create every widget in the current language. Called again when it changes."""
        for child in self.root.winfo_children():
            child.destroy()
        self.start, self.end = ("right", "left") if is_rtl() else ("left", "right")
        self.anchor = "e" if is_rtl() else "w"
        self.root.title(text("app_title"))

        page = tk.Frame(self.root, bg=COLORS["back"], padx=self.px(18), pady=self.px(16))
        page.pack(fill="both", expand=True)
        head = tk.Frame(page, bg=COLORS["back"])
        head.pack(fill="x")
        self._label(head, text("app_title"), 18, "title", bold=True).pack(side=self.start)
        self.model = self._label(head, "", 9, "dim")
        self.model.pack(side=self.start, padx=self.px(12), pady=(self.px(8), 0))
        for language in reversed([c for c in languages() if c != self.language]):
            switch = self._button(head, language_name(language), "plain", lambda c=language: self.speak(c))
            switch.pack(side=self.end)

        top = self._row(page)
        self.ip = self._card(top, "ui_current_ip", 20, IP_WIDTH)
        self.new_ip = self._card(top, "ui_new_ip", 20, IP_WIDTH)
        self.old_ip = self._card(top, "ui_previous_ip", 20, IP_WIDTH)
        for card in (self.ip, self.new_ip, self.old_ip):
            self._show_ip(card, EMPTY)
        bottom = self._row(page)
        self.online = self._card(bottom, "ui_connection", 11)
        self.result = self._card(bottom, "ui_result", 11)
        self.watching = self._card(bottom, "ui_watcher", 11)
        self.timer = self._card(bottom, "ui_timer", 11)

        self.bar = tk.Canvas(page, height=self.px(3), bg=COLORS["back"], highlightthickness=0)
        self.bar.pack(fill="x", pady=self.px(8))

        buttons = tk.Frame(page, bg=COLORS["back"])
        buttons.pack(side="bottom", fill="x", pady=(self.px(4), 0))
        self.buttons = {}
        for index, (key, color, action) in enumerate((
            ("ui_change", "main", self.change),
            ("ui_check", "plain", self.check),
            ("ui_stop", "stop", self.stop),
            ("ui_reboot", "plain", self.reboot),
            ("ui_setup", "plain", self.open_setup),
            ("ui_settings", "plain", self.open_settings),
            ("ui_history", "plain", self.show_history),
            ("ui_doctor", "plain", self.self_check),
        )):  # fmt: skip
            self.buttons[key] = self._button(buttons, text(key), color, action)
            self._cell(self.buttons[key], index // 4, index % 4, 4, pady=(self.px(8), 0))

        self.autostart = tk.BooleanVar(value=self._autostart_state() == autostart.ON)
        extras = tk.Frame(page, bg=COLORS["back"])
        extras.pack(side="bottom", fill="x", pady=(self.px(8), 0))
        if self._autostart_state() != autostart.UNSUPPORTED:
            switch = self._check(extras, "ui_autostart", self.autostart, self.toggle_autostart)
            switch.pack(side=self.start)
        self._button(extras, text("ui_phone"), "plain", self.open_phone).pack(side=self.end)

        self.log = tk.Text(
            page, bg=COLORS["card"], fg=COLORS["text"], font=(FONT, 10), relief="flat",
            padx=self.px(12), pady=self.px(8), height=4, wrap="word", state="disabled",
            spacing1=self.px(2),
        )  # fmt: skip
        self.log.pack(fill="both", expand=True)
        # Without this a smaller window would hide the newest line, often an error.
        self.log.bind("<Configure>", lambda _: self.log.see("end"))
        for color in ("text", "dim", "good", "warn", "bad"):
            self.log.tag_configure(color + "_left", foreground=COLORS[color], justify="left")
            self.log.tag_configure(color + "_right", foreground=COLORS[color], justify="right")
        for line in self.log_lines:
            self._draw_line(*line)
        self._show_idle()
        self.root.update_idletasks()  # so that no button can end up outside the window
        self.root.minsize(page.winfo_reqwidth(), page.winfo_reqheight())

    @property
    def language(self):
        return self.settings.window_language

    def _label(self, parent, value, size, color, bold=False):
        return tk.Label(parent, text=value, bg=parent["bg"], fg=COLORS[color],
                        font=(FONT, size, "bold" if bold else "normal"))  # fmt: skip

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
        self._label(card, text(key), 9, "dim").pack(anchor=self.anchor)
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
            font=(FONT, 9, "bold"), cursor="hand2",
        )  # fmt: skip
        button.bind("<Return>", lambda _: button.invoke())
        button.bind("<FocusIn>", lambda _: button.configure(font=(FONT, 9, "bold underline")))
        button.bind("<FocusOut>", lambda _: button.configure(font=(FONT, 9, "bold")))
        return button

    def _enable(self, key, on, color="plain"):
        """A button that cannot be used must not look like one that can."""
        self.buttons[key].configure(state="normal" if on else "disabled",
                                    bg=COLORS[color if on else "off"],
                                    cursor="hand2" if on else "arrow")  # fmt: skip

    def _check(self, parent, key, variable, action=None):
        """A switch, on the reading side of its label."""
        off, on = self._switch(False), self._switch(True)
        gap = "  "
        label = "" if not key else text(key) + gap if is_rtl() else gap + text(key)
        button = tk.Checkbutton(
            parent, text=label, variable=variable, command=action,
            bg=parent["bg"], fg=COLORS["text"], selectcolor=parent["bg"], indicatoron=False,
            activebackground=parent["bg"], activeforeground=COLORS["title"], font=(FONT, 9),
            image=off, selectimage=on, compound=self.start, padx=0, bd=0, relief="flat",
            offrelief="flat", overrelief="flat", cursor="hand2", highlightthickness=1,
            highlightbackground=parent["bg"], highlightcolor=COLORS["title"],
        )  # fmt: skip
        button.images = off, on  # Tk forgets pictures that nothing refers to
        return button

    def _switch(self, on):
        width, height, edge = self.px(30), self.px(16), self.px(3)
        knob = height - 2 * edge
        x = edge if on == is_rtl() else width - edge - knob
        image = tk.PhotoImage(master=self.root, width=width, height=height)
        image.put(COLORS["main" if on else "line"], to=(0, 0, width, height))
        image.put("#ffffff" if on else COLORS["dim"], to=(x, edge, x + knob, edge + knob))
        return image

    def _entry(self, parent, value="", **options):
        entry = tk.Entry(parent, bg=COLORS["back"], fg=COLORS["text"], relief="flat",
                         bd=self.px(4), insertbackground=COLORS["text"], font=(FONT, 10),
                         highlightthickness=1, highlightbackground=COLORS["line"],
                         highlightcolor=COLORS["title"], **options)  # fmt: skip
        entry.insert(0, value)
        return entry

    # --- messages from workers -----------------------------------------------------

    def write(self, line, color="text"):
        entry = directed(f"[{time.strftime('%H:%M:%S')}]  {line}"), color, self.start
        self.log_lines = [*self.log_lines[-300:], entry]
        self._draw_line(*entry)

    def _draw_line(self, line, color, side):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n", f"{color}_{side}")
        self.log.configure(state="disabled")
        self.log.see("end")

    def _emit(self, key, **params):
        self.inbox.put(("log", plain_text(key, **params), "text"))

    def _poll(self):
        # Scheduled first, so that an error in one message cannot freeze the window.
        self._ticker = self.root.after(POLL_MS, self._poll)
        with contextlib.suppress(queue.Empty):
            while True:
                kind, *rest = self.inbox.get_nowait()
                if kind == "log":
                    self.write(*rest)
                else:  # a callback with its result
                    kind(*rest)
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

    def run(self, action, done, quiet=False):
        """Run `action(service)` in a thread, then `done(result)` here. One at a time."""
        if self.worker:
            return
        gc.collect()  # variables of closed dialogs must be freed here, not in the worker
        self.cancel = threading.Event()
        service = Service(self._emit, Pace(self.cancel))
        self.started = time.monotonic()

        def work():
            try:
                self.inbox.put((self._finish, done, action(service), None, quiet))
            except AppError as e:
                self.inbox.put((self._finish, done, None, e, quiet))
            except Exception as e:
                problem = AppError("unexpected", problem=repr(e))
                self.inbox.put((self._finish, done, None, problem, quiet))

        # Not a daemon: closing the window must not cut off the router logout.
        self.worker = threading.Thread(target=work)
        self._show_busy(cancellable=not quiet)
        self.worker.start()

    def _finish(self, done, result, problem, quiet):
        self.worker = None
        self._show_idle()
        if problem is None:
            done(result)
            return
        stopped = isinstance(problem, Cancelled)
        self.write(problem, "warn" if stopped else "bad")
        if not (quiet or stopped):
            self.result.configure(text=text("ui_failed"), fg=COLORS["bad"])

    def _show_busy(self, cancellable):
        for key in self.buttons:
            self._enable(key, key == "ui_stop" and cancellable, "stop")
        self.result.configure(text=text("ui_working"), fg=COLORS["title"])

    def _show_idle(self):
        if self.worker:
            return self._show_busy(True)
        linked = credentials.exist()
        needs_router = ("ui_change", "ui_check", "ui_reboot")
        next_step = "ui_change" if linked else "ui_setup"  # the only coloured one
        for key in self.buttons:
            on = key != "ui_stop" and (linked or key not in needs_router)
            self._enable(key, on, "main" if key == next_step else "plain")
        state = ("ui_ready", "text") if linked else ("ui_not_linked", "warn")
        self.result.configure(text=text(state[0]), fg=COLORS[state[1]])
        running = watcher.is_running()
        self.watching.configure(text=text("ui_running" if running else "ui_stopped"),
                                fg=COLORS["good" if running else "dim"])  # fmt: skip
        self.model.configure(text=self._model_title())
        self._draw_bar()

    def _model_title(self):
        try:
            return routers.get(credentials.load().model).title
        except AppError:
            return routers.get(routers.DEFAULT).title

    # --- actions -------------------------------------------------------------------

    def _show_public(self, found):
        self._show_ip(self.ip, found.ip or EMPTY)
        online = found.online
        self.online.configure(text=text("ui_online" if online else "ui_offline"),
                              fg=COLORS["good" if online else "bad"])  # fmt: skip
        if found.warp:
            self.write(text("warp_on"), "warn")

    def refresh_ip(self):
        self.run(lambda service: service.public_ip(self.settings), self._show_public, quiet=True)

    def check(self):
        def done(status):
            self._show_public(status.public)
            for c in status.connections:
                line = text("target", name=c.name, ip=c.ipv4 or c.status)
                self.write(line, "dim")
            if status.active:
                self.write(text(f"kind_{status.active.kind}"))

        self.run(lambda service: service.status(), done)

    def change(self):
        if self._ask("ask_change"):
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

    def reboot(self):
        if self._ask("ask_reboot"):
            self.run(lambda service: service.reboot(), lambda _: None)

    def self_check(self):
        def done(results):
            for level, key, params in results:
                mark, color = LEVELS[level]
                self.write(f"{mark} {text(key, **params)}", color)

        self.run(lambda service: list(doctor.run(service)), done)

    def show_history(self):
        events = history.read(15)
        for e in events:
            line = f"{e['time']}  {text('event_' + e['event'])}: {e['before'] or '-'} / "
            self.write(line + (e["after"] or "-"), "dim")
        if not events:
            self.write(text("history_empty"), "dim")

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
        set_language(language)
        shown = [card["text"] for card in (self.ip, self.new_ip, self.old_ip)]
        self._build()
        for card, value in zip((self.ip, self.new_ip, self.old_ip), shown, strict=True):
            self._show_ip(card, value)
        if not self.worker:
            self.refresh_ip()

    def _ask(self, key):
        return messagebox.askyesno(text("app_title"), text(key), parent=self.root)

    def close(self):
        """Stop the current work. The thread finishes its logout after the window is gone."""
        self.cancel.set()
        self.root.after_cancel(self._ticker)
        self.root.destroy()

    # --- dialogs -------------------------------------------------------------------

    def _dialog(self, key):
        box = tk.Toplevel(self.root, bg=COLORS["card"], padx=self.px(20), pady=self.px(16))
        box.title(text(key))
        box.transient(self.root)
        box.resizable(False, False)
        _dress(box)
        box.bind("<Escape>", lambda _: box.destroy())
        problem = tk.Label(box, bg=COLORS["card"], fg=COLORS["bad"], font=(FONT, 9),
                           wraplength=self.px(460))  # fmt: skip
        return box, problem

    def _place(self, box):
        """Centre a dialog over the window and make it the only active one."""
        box.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - box.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - box.winfo_reqheight()) // 2
        box.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        with contextlib.suppress(tk.TclError):  # the window may be minimised
            box.grab_set()

    def _grid(self, box, row, label, widget):
        """One label and one field, mirrored for right-to-left languages."""
        name, value = (1, 0) if is_rtl() else (0, 1)
        self._label(box, label, 9, "text").grid(row=row, column=name, sticky=self.anchor, padx=self.px(6))
        stretch = self.anchor if isinstance(widget, tk.Checkbutton) else "ew"
        widget.grid(row=row, column=value, sticky=stretch, padx=self.px(6), pady=self.px(4))

    def _dialog_buttons(self, box, row, save, label="ui_save"):
        line = tk.Frame(box, bg=COLORS["card"])
        line.grid(row=row, column=0, columnspan=2, pady=(self.px(12), 0))
        self._button(line, text(label), "main", save).pack(side=self.start, padx=self.px(4))
        self._button(line, text("ui_close"), "plain", box.destroy).pack(side=self.start, padx=self.px(4))

    def open_setup(self):
        box, problem = self._dialog("ui_setup")
        models = {cls.title: cls for cls in routers.available().values()}
        first = routers.get(routers.DEFAULT)
        chosen = tk.StringVar(box, first.title)
        host = self._entry(box, routers.address(first), width=30)
        user = self._entry(box, first.default_user)
        password = self._entry(box, show="•")
        rows = [("ui_host", host), ("ui_user", user), ("ui_password", password)]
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
        note = self._label(box, text("ui_password_note"), 9, "warn")
        note.configure(wraplength=self.px(380), justify=self.start)
        note.grid(row=after + 1, column=0, columnspan=2, sticky=self.anchor,
                  padx=self.px(6), pady=(self.px(8), 0))  # fmt: skip
        problem.grid(row=after + 2, column=0, columnspan=2, sticky=self.anchor, padx=self.px(6))

        def save(_=None):
            model = models[chosen.get()].model
            values = host.get().strip(), user.get().strip(), password.get(), model
            if not values[2]:
                return problem.configure(text=text("password_empty"))
            box.destroy()
            self.run(lambda service: service.setup(*values), lambda _: self.check())

        password.bind("<Return>", save)
        self._dialog_buttons(box, after + 3, save, "ui_setup")
        self._place(box)
        password.focus_set()

    def open_phone(self):
        """The switch, and what to type on the phone. The watcher runs the page."""
        box, problem = self._dialog("ui_phone")
        on = tk.BooleanVar(box, self._load_settings().phone)
        details = tk.Frame(box, bg=COLORS["card"])
        address = self._label(details, "", 14, "good", bold=True)
        code = self._label(details, "", 20, "text", bold=True)
        for key, value in (("phone_open_label", address), ("phone_code_label", code)):
            label = self._label(details, text(key), 9, "dim")
            label.pack(anchor=self.anchor, pady=(self.px(10), 0))
            value.pack(anchor=self.anchor)

        def renew():
            phone.renew()
            show()

        def show():
            settings = self._load_settings()
            if settings.phone:
                address.configure(text=phone.url(settings) or text("phone_no_network"))
                code.configure(text=phone.access().shown_code)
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
                problem.configure(text=directed(e))
            show()

        self._check(box, "setting_phone", on, switch).grid(row=0, column=0, sticky=self.anchor)
        self._button(details, text("phone_new_code"), "plain", renew).pack(
            anchor=self.anchor, pady=(self.px(10), 0)
        )
        note = self._label(box, text("phone_note"), 9, "dim")
        note.configure(wraplength=self.px(380), justify=self.start)
        note.grid(row=2, column=0, sticky=self.anchor, pady=(self.px(12), 0))
        problem.grid(row=3, column=0, sticky=self.anchor)
        close = self._button(box, text("ui_close"), "plain", box.destroy)
        close.grid(row=4, column=0, pady=(self.px(12), 0))
        show()
        self._place(box)

    def _menu(self, parent, variable, names, action=None):
        menu = tk.OptionMenu(parent, variable, *names, command=action)
        look = {"bg": COLORS["back"], "fg": COLORS["text"], "font": (FONT, 9),
                "activebackground": COLORS["line"], "activeforeground": "white"}  # fmt: skip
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
            self._grid(page, row, text("setting_" + name), widget)
        problem.grid(row=2, column=0, sticky=self.anchor, padx=self.px(6))

        def save():
            language = self.language
            try:
                self.settings = config.update({name: read() for name, read in readers.items()})
            except AppError as e:
                name = e.params.get("name")
                if name in config.FIELDS:  # show the setting by its label, on its own page
                    show(config.FIELDS[name].metadata["group"])
                    e = AppError(e.code, **e.params | {"name": plain_text("setting_" + name)})
                return problem.configure(text=directed(e))
            box.destroy()
            if self.language != language:
                self.speak(self.language)
            self.write(plain_text("ui_saved"), "good")

        show(config.GROUPS[0])
        self._dialog_buttons(box, 3, save)
        self._place(box)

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


def _dress(window):
    """Our own icon instead of Tk's feather, and a dark title bar where Windows has one."""
    size = 32
    icon = tk.PhotoImage(master=window, width=size, height=size)
    icon.put(COLORS["main"], to=(0, 0, size, size))
    # Two opposite arrows; the lower one is the upper one turned by half a circle.
    upper = [(5, 9, 20, 12)] + [(19 + i, 4 + i, 20 + i, 17 - i) for i in range(7)]
    for left, top, right, bottom in upper:
        icon.put("#ffffff", to=(left, top, right, bottom))
        icon.put("#ffffff", to=(size - right, size - bottom, size - left, size - top))
    window.iconphoto(False, icon)
    window.icon = icon
    if sys.platform == "win32":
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


def main():
    _sharp_text()
    root = new_root()

    def crashed(kind, error, trace):
        """There is no console to print to, so an unexpected error must be shown."""
        messagebox.showerror(text("app_title"), text("unexpected", problem=repr(error)))

    root.report_callback_exception = crashed
    window = Window(root)
    root.mainloop()
    if window.worker:
        # Let it log out of the router. Tk objects must also be freed by this thread.
        window.worker.join()
    return 0
