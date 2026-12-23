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

from we_ip_changer import autostart, config, credentials, doctor, history, routers, watcher
from we_ip_changer.errors import AppError, Cancelled
from we_ip_changer.i18n import is_rtl, languages, set_language
from we_ip_changer.i18n import text as plain_text
from we_ip_changer.pace import Pace
from we_ip_changer.service import Service

COLORS = {
    "back": "#0b1020", "card": "#141c30", "line": "#24304d", "text": "#e8edf7",
    "dim": "#93a0ba", "title": "#2dd4ee", "good": "#34d399", "warn": "#fbbf24",
    "bad": "#f87171", "blue": "#2563eb", "green": "#047857", "red": "#b91c1c",
    "purple": "#7c3aed", "slate": "#334155",
}  # fmt: skip
FONT = "Segoe UI"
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
        root.minsize(min(self.px(720), width), min(self.px(520), height))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._build()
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

        page = tk.Frame(self.root, bg=COLORS["back"], padx=self.px(18), pady=self.px(14))
        page.pack(fill="both", expand=True)
        head = tk.Frame(page, bg=COLORS["back"])
        head.pack(fill="x")
        self._label(head, text("app_title"), 18, "title", bold=True).pack(side=self.start)
        self.model = self._label(head, "", 9, "dim")
        self.model.pack(side=self.start, padx=self.px(12), pady=(self.px(8), 0))
        for language in reversed([c for c in languages() if c != self.language]):
            self._button(head, language.upper(), "slate", lambda c=language: self.speak(c)).pack(
                side=self.end
            )

        top = self._row(page)
        self.ip = self._card(top, "ui_current_ip", 22, "text")
        self.new_ip = self._card(top, "ui_new_ip", 22, "good")
        self.old_ip = self._card(top, "ui_previous_ip", 22, "warn")
        bottom = self._row(page)
        self.online = self._card(bottom, "ui_connection", 11, "text")
        self.result = self._card(bottom, "ui_result", 11, "text")
        self.watching = self._card(bottom, "ui_watcher", 11, "text")
        self.timer = self._card(bottom, "ui_timer", 11, "text")

        self.bar = tk.Canvas(page, height=self.px(5), bg=COLORS["card"], highlightthickness=0)
        self.bar.pack(fill="x", pady=(self.px(10), self.px(8)))

        buttons = tk.Frame(page, bg=COLORS["back"])
        buttons.pack(side="bottom", fill="x", pady=(self.px(8), 0))
        rows = [tk.Frame(buttons, bg=COLORS["back"]) for _ in range(2)]
        for row in rows:
            row.pack(fill="x", pady=(self.px(6), 0))
        self.buttons = {}
        for index, (key, color, action) in enumerate((
            ("ui_change", "green", self.change),
            ("ui_check", "blue", self.check),
            ("ui_stop", "red", self.stop),
            ("ui_reboot", "purple", self.reboot),
            ("ui_setup", "slate", self.open_setup),
            ("ui_settings", "slate", self.open_settings),
            ("ui_history", "slate", self.show_history),
            ("ui_doctor", "slate", self.self_check),
        )):  # fmt: skip
            self.buttons[key] = self._button(rows[index // 4], text(key), color, action)
            self.buttons[key].pack(side=self.start, fill="x", expand=True, padx=self.px(3))

        self.autostart = tk.BooleanVar(value=self._autostart_state() == autostart.ON)
        self._check(page, "ui_autostart", self.autostart, self.toggle_autostart).pack(
            side="bottom", anchor=self.anchor, pady=(self.px(8), 0)
        )

        self.log = tk.Text(
            page, bg=COLORS["card"], fg=COLORS["text"], font=(FONT, 10), relief="flat",
            padx=self.px(12), pady=self.px(8), height=4, wrap="word", state="disabled",
            spacing1=self.px(2),
        )  # fmt: skip
        self.log.pack(fill="both", expand=True)
        for color in ("text", "dim", "good", "warn", "bad"):
            self.log.tag_configure(color, foreground=COLORS[color], justify=self.start)
        for line in self.log_lines:
            self._draw_line(*line)
        self._show_idle()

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

    def _card(self, row, key, size, color):
        """Cards in a row share its width equally, whatever they contain."""
        column = len(row.grid_slaves())
        position = 9 - column if is_rtl() else column
        row.columnconfigure(position, weight=1, uniform="card")
        card = tk.Frame(row, bg=COLORS["card"], padx=self.px(14), pady=self.px(8),
                        highlightthickness=1, highlightbackground=COLORS["line"])  # fmt: skip
        card.grid(row=0, column=position, sticky="nsew", padx=self.px(3))
        self._label(card, text(key), 9, "dim").pack(anchor=self.anchor)
        value = self._label(card, "—", size, color, bold=True)
        value.pack(anchor=self.anchor)
        return value

    def _button(self, parent, label, color, action):
        return tk.Button(
            parent, text=label, command=action, bg=COLORS[color], fg="white", relief="flat",
            activebackground=COLORS["line"], activeforeground="white", bd=0,
            padx=self.px(12), pady=self.px(6),
            disabledforeground=COLORS["dim"], font=(FONT, 9, "bold"), cursor="hand2",
        )  # fmt: skip

    def _check(self, parent, key, variable, action=None):
        return tk.Checkbutton(
            parent, text=text(key), variable=variable, command=action, bg=parent["bg"],
            fg=COLORS["text"], selectcolor=COLORS["card"], activebackground=parent["bg"],
            activeforeground=COLORS["text"], font=(FONT, 9), bd=0, highlightthickness=0,
        )  # fmt: skip

    def _entry(self, parent, value="", **options):
        entry = tk.Entry(parent, bg=COLORS["back"], fg=COLORS["text"], relief="flat",
                         insertbackground=COLORS["text"], font=(FONT, 10),
                         highlightthickness=1, highlightbackground=COLORS["line"],
                         highlightcolor=COLORS["title"], **options)  # fmt: skip
        entry.insert(0, value)
        return entry

    # --- messages from workers -----------------------------------------------------

    def write(self, line, color="text"):
        entry = directed(f"[{time.strftime('%H:%M:%S')}]  {line}"), color
        self.log_lines = [*self.log_lines[-300:], entry]
        self._draw_line(*entry)

    def _draw_line(self, line, color):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n", color)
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
        for key, button in self.buttons.items():
            button.configure(state="normal" if key == "ui_stop" and cancellable else "disabled")
        self.result.configure(text=text("ui_working"), fg=COLORS["title"])

    def _show_idle(self):
        if self.worker:
            return self._show_busy(True)
        linked = credentials.exist()
        needs_router = ("ui_change", "ui_check", "ui_reboot")
        for key, button in self.buttons.items():
            on = key != "ui_stop" and (linked or key not in needs_router)
            button.configure(state="normal" if on else "disabled")
        self.buttons["ui_setup"].configure(bg=COLORS["slate" if linked else "blue"])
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
        self.ip.configure(text=found.ip or "—")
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
                line = text("target", name=c.name, ip=c.ipv4 or c.status, kind=c.kind)
                self.write(line, "dim")
            if status.active:
                self.write(text(f"kind_{status.active.kind}"))

        self.run(lambda service: service.status(), done)

    def change(self):
        if self._ask("ask_change"):
            self.run(lambda service: service.change(), self._show_outcome)

    def _show_outcome(self, outcome):
        color = "good" if outcome.changed else "warn"
        self.old_ip.configure(text=outcome.before)
        self.new_ip.configure(text=outcome.after if outcome.changed else "—")
        self.ip.configure(text=outcome.after or "—")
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
        shown = [(w, w["text"], w["fg"]) for w in (self.ip, self.new_ip, self.old_ip)]
        self._build()
        for (_, value, _), widget in zip(shown, (self.ip, self.new_ip, self.old_ip), strict=True):
            widget.configure(text=value)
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
        widget.grid(row=row, column=value, sticky="ew", padx=self.px(6), pady=self.px(1))

    def _dialog_buttons(self, box, row, save):
        line = tk.Frame(box, bg=COLORS["card"])
        line.grid(row=row, column=0, columnspan=2, pady=(self.px(12), 0))
        self._button(line, text("ui_save"), "green", save).pack(side=self.start, padx=self.px(4))
        self._button(line, text("ui_close"), "slate", box.destroy).pack(side=self.start, padx=self.px(4))

    def open_setup(self):
        box, problem = self._dialog("ui_setup")
        model = routers.get(routers.DEFAULT)
        host = self._entry(box, model.default_host, width=30)
        user = self._entry(box, model.default_user)
        password = self._entry(box, show="•")
        for row, (key, entry) in enumerate(
            (("ui_host", host), ("ui_user", user), ("ui_password", password))
        ):
            self._grid(box, row, text(key), entry)
        note = self._label(box, text("ui_password_note"), 9, "warn")
        note.configure(wraplength=self.px(380), justify=self.start)
        note.grid(row=3, column=0, columnspan=2, pady=(self.px(8), 0))
        problem.grid(row=4, column=0, columnspan=2)

        def save(_=None):
            values = host.get().strip(), user.get().strip(), password.get()
            if not values[2]:
                return problem.configure(text=text("password_empty"))
            box.destroy()
            self.run(lambda service: service.setup(*values), lambda _: self.check())

        password.bind("<Return>", save)
        self._dialog_buttons(box, 5, save)
        self._place(box)
        password.focus_set()

    def open_settings(self):
        """Built from the declarations in config.py, so a new setting appears by itself."""
        self.settings = self._load_settings()
        box, problem = self._dialog("ui_settings")
        readers = {}
        for row, (name, f) in enumerate(config.FIELDS.items()):
            value = getattr(self.settings, name)
            if isinstance(value, bool):
                variable = tk.BooleanVar(box, value)
                widget = self._check(box, "", variable)
                widget.configure(text="", anchor=self.anchor)
                readers[name] = variable.get
            elif "options" in f.metadata:
                variable = tk.StringVar(box, value)
                widget = tk.OptionMenu(box, variable, *f.metadata["options"]())
                widget.configure(bg=COLORS["back"], fg=COLORS["text"], relief="flat", bd=0,
                                 highlightthickness=0, font=(FONT, 9), pady=0)  # fmt: skip
                readers[name] = variable.get
            else:
                shown = ", ".join(value) if isinstance(value, tuple) else value
                widget = self._entry(box, shown, width=34)
                readers[name] = widget.get
            self._grid(box, row, text("setting_" + name), widget)
        problem.grid(row=len(readers), column=0, columnspan=2)

        def save():
            language = self.language
            try:
                self.settings = config.update({name: read() for name, read in readers.items()})
            except AppError as e:
                return problem.configure(text=directed(e))
            box.destroy()
            if self.language != language:
                self.speak(self.language)
            self.write(text("ui_saved"), "good")

        self._dialog_buttons(box, len(readers) + 1, save)
        self._place(box)


def _sharp_text():
    """Without this Windows stretches the window, which blurs it on scaled screens."""
    if sys.platform == "win32":
        import ctypes

        with contextlib.suppress(OSError, AttributeError):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)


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
