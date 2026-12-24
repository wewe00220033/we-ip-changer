"""The dialog with the devices at home. What the buttons do is in `control.py`."""

import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime, timedelta
from tkinter import ttk

from we_ip_changer import __version__, autostart, household, watcher
from we_ip_changer.control import Control
from we_ip_changer.errors import AppError
from we_ip_changer.i18n import is_rtl, text, when

COLUMNS = "name", "ip", "mac", "state"
MOST_ROWS, FEWEST_ROWS = 8, 3
PRESETS = (
    ("minutes", 5), ("minutes", 30), ("hours", 1), ("hours", 2), ("hours", 6), ("hours", 12), ("days", 1),
)  # fmt: skip
UNITS = "days", "hours", "minutes"
GIVEN_UP = object()  # the user closed the question about the length


class DevicesDialog:
    def __init__(self, window, directed, colors, home=None):
        self.window, self.directed, self.colors = window, directed, colors
        self.home = home
        self.box, self.problem = window._dialog("ui_devices")
        self.box.reopen = lambda: DevicesDialog(window, directed, colors, self.home)
        self._draw()
        self._shrink()
        window._place(self.box)
        if home:
            self._fill()
        if window.worker:  # drawn again in another size while something was running
            self._refresh_later()
        elif not home:
            self.refresh()

    # --- layout --------------------------------------------------------------------

    def _draw(self):
        w, box = self.window, self.box
        card = self.colors["card"]
        self.status = w._paragraph(box, 800, "text")
        self.status.pack(anchor=w.anchor)
        middle = tk.Frame(box, bg=card)
        middle.pack(fill="both", expand=True, pady=(w.px(8), 0))
        self._table(middle)
        self.details = w._paragraph(box, 800)
        self.details.pack(anchor=w.anchor, pady=(w.px(6), 0))
        self.problem.width = w.em(800)
        self.problem.pack(anchor=w.anchor)
        self.buttons = {}
        for title, actions in (
            ("ui_one_device", (
                ("ui_cut", "main", self.cut_or_restore), ("ui_rename", "plain", self.rename),
                ("ui_protect", "plain", self.protect), ("ui_copy_ip", "plain", lambda: self._copy("ip")),
                ("ui_copy_mac", "plain", lambda: self._copy("key")),
            )),
            ("ui_whole_home", (
                ("ui_cut_others", "stop", self.others), ("ui_cut_line", "stop", self.line),
                ("ui_restore_all", "plain", self.restore_all),
            )),
        ):  # fmt: skip
            row = self._buttons(actions, title)
            row.pack_configure(pady=(w.px(8), 0))
        last = self._buttons((
            ("ui_refresh", "plain", self.refresh), ("ui_report", "plain", self.report),
        ))  # fmt: skip
        last.pack_configure(pady=(w.px(12), 0))
        self._button(last, text("ui_close"), "plain", box.destroy).pack(side=w.end)
        self.copied = w._label(last, "", 12, "good")
        self.copied.pack(side=w.start)

    def _shrink(self):
        """Fewer rows on a small screen, where the buttons at the bottom would be lost."""
        self.details.configure(text="\n" * 3)  # the longest explanation
        for rows in range(MOST_ROWS, FEWEST_ROWS - 1, -1):
            self.table.configure(height=rows)
            self.box.update_idletasks()
            if self.box.winfo_reqheight() <= self.window.space[1]:
                break
        self.details.say("")

    def _button(self, parent, label, color, action):
        return self.window._button(parent, self.directed(label), color, action)

    def _buttons(self, actions, title=None):
        w = self.window
        row = tk.Frame(self.box, bg=self.colors["card"])
        row.pack(fill="x")
        if title:
            about = w._label(row, self.directed(text(title)), 12, "dim")
            about.configure(width=13, anchor=w.anchor)
            about.pack(side=w.start)
        for key, color, action in actions:
            self.buttons[key] = self._button(row, text(key), color, action)
            self.buttons[key].pack(side=w.start, padx=w._after(8))
        return row

    def _table(self, parent):
        w, colors = self.window, self.colors
        font = tkfont.Font(parent, w.font(12))
        look = ttk.Style(parent)
        look.configure("Devices.Treeview", background=colors["back"], fieldbackground=colors["back"],
                       foreground=colors["text"], borderwidth=0, font=w.font(12),
                       rowheight=font.metrics("linespace") + w.px(10))  # fmt: skip
        look.map("Devices.Treeview", background=[("selected", colors["line"])],
                 foreground=[("selected", "white")])  # fmt: skip
        look.configure("Devices.Treeview.Heading", background=colors["plain"], relief="flat",
                       foreground=colors["text"], font=w.font(12, "bold"))  # fmt: skip
        look.map("Devices.Treeview.Heading", background=[("active", colors["plain"])])
        names = list(COLUMNS)
        # The longest text of each column. Fonts differ, so a fixed width would cut some off.
        longest = (text("device_cut_until", time=text("time_date", time="00:00", date="00/00")),
                   text("device_protected"), text("device_made_up"))  # fmt: skip
        samples = "M" * 14, "000.000.000.000", "DD:DD:DD:DD:DD:DD", " · ".join(longest)
        self.table = ttk.Treeview(
            parent, columns=names, displaycolumns=names[::-1] if is_rtl() else names, show="headings",
            height=8, selectmode="browse", style="Devices.Treeview",
        )  # fmt: skip
        for name, sample in zip(COLUMNS, samples, strict=True):
            self.table.heading(name, text=self.directed(text("column_" + name)), anchor=w.anchor)
            self.table.column(name, width=font.measure(sample) + w.px(24), anchor=w.anchor)
        for tag in ("text", "dim", "title", "bad"):
            self.table.tag_configure(tag, foreground=colors[tag])
        bar = ttk.Scrollbar(parent, command=self.table.yview)
        self.table.configure(yscrollcommand=bar.set)
        bar.pack(side=w.end, fill="y")
        self.table.pack(side=w.start, fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _: self._selected())

    # --- showing -------------------------------------------------------------------

    @property
    def row(self):
        chosen = self.table.selection()
        return self.home.row(chosen[0]) if self.home and chosen else None

    def _state(self, row):
        if row.cut:
            end = self.home.end(row.cut)
            yield text("device_cut_until", time=when(end)) if end else text("device_cut_open")
        if row.mine:
            yield text("device_mine")
        if row.protected:
            yield text("device_protected")
        if row.new:
            yield text("device_new")
        if row.device.made_up_mac:
            yield text("device_made_up")
        if not (row.device.active or row.cut):
            yield text("device_away")

    def _fill(self):
        chosen = self.table.selection()
        self.table.delete(*self.table.get_children())
        for row in self.home.rows:
            plain = "text" if row.device.active else "dim"
            color = "bad" if row.cut else "title" if row.guarded else plain
            shown = row.name, row.device.ip or "—", row.device.key, " · ".join(self._state(row))
            self.table.insert("", "end", iid=row.device.key, tags=(color,),
                              values=(self.directed(shown[0]), *shown[1:3], self.directed(shown[3])))  # fmt: skip
        if chosen and self.table.exists(chosen[0]):
            self.table.selection_set(chosen[0])
        self.status.say(" ".join(self._summary()))
        self._selected()

    def _summary(self):
        home = self.home
        if home.line:
            end = home.line.until and datetime.fromtimestamp(home.line.until)
            yield text("line_cut_until", time=when(end)) if end else text("line_is_cut")
        if home.cut:
            end = home.end(home.cut)
            yield text("others_cut_until", time=when(end)) if end else text("others_cut_open")
        if home.outside:
            yield text("device_joined", names=", ".join(home.outside))
        if home.left_out:
            yield text("device_left_out", name=", ".join(home.left_out))
        if not home.clock.right:
            yield text("router_clock_wrong")
        if not (home.line or home.cut):
            online = sum(r.device.active for r in home.rows)
            count = len(home.rows)
            yield text("devices_count", online=online, count=count) if count else text("devices_none")

    def _selected(self):
        """The buttons follow the chosen device and what is cut now."""
        row, free, home = self.row, not self.window.worker, self.home
        cut = bool(row and row.cut)
        self._set("ui_cut", free and row, text("ui_restore" if cut else "ui_cut"), "main" if cut else "stop")
        self._set("ui_rename", free and row)
        guarded = bool(row and row.protected)
        self._set("ui_protect", free and row, text("ui_unprotect" if guarded else "ui_protect"))
        self._set("ui_copy_ip", row and row.device.ip)
        self._set("ui_copy_mac", row)
        others, line = bool(home and home.cut), bool(home and home.line)
        self._set("ui_cut_others", free and home, text("ui_restore_others" if others else "ui_cut_others"),
                  "main" if others else "stop")  # fmt: skip
        self._set("ui_cut_line", free and home, text("ui_restore_line" if line else "ui_cut_line"),
                  "main" if line else "stop")  # fmt: skip
        self._set("ui_restore_all", free and home and any(r.cut for r in home.rows))
        self._set("ui_refresh", free)
        self._set("ui_report", free)
        self.details.say(" ".join(self._facts(row)) if row else text("devices_choose") if home else "")

    def _facts(self, row):
        d = row.device
        if d.source == "DHCP":
            hours, minutes = divmod(d.lease // 60, 60)
            yield text("device_lease", hours=hours, minutes=minutes)
        elif d.source:
            yield text("device_static")
        if row.cut:
            yield text("device_cut_note")
        if row.other_rule:
            yield text("device_other_rule", name=row.name, rule=row.other_rule)
        if d.made_up_mac:
            yield text("device_made_up_note")

    def _set(self, key, on, label=None, color="plain"):
        button = self.buttons[key]
        button.configure(state="normal" if on else "disabled", bg=self.colors[color if on else "off"],
                         cursor="hand2" if on else "arrow")  # fmt: skip
        if label:
            button.configure(text=self.directed(label))

    def _copy(self, what):
        if row := self.row:
            self.window._copy(row.device.ip if what == "ip" else row.device.key, self.copied)

    # --- running -------------------------------------------------------------------

    def _run(self, action, done=None):
        """`action(control)` in the worker. The dialog may be closed before it ends."""
        def finished(result):
            if self.box.winfo_exists():
                (done or self._show)(result)
                self._selected()

        def failed(problem):
            if self.box.winfo_exists():
                self._again()
                self.problem.say(problem)

        if self.window.worker:  # the timer of the window ends a cut right now
            return self.problem.say(text("router_busy"))
        self.problem.say("")
        self.window.run(lambda service: action(Control(service)), finished, quiet=True, failed=failed)
        self.status.say(text("ui_working"))
        self._selected()
        return None

    def _show(self, home):
        self.home = home
        self._fill()

    def _again(self):
        """What was there before, when an action has nothing new to show."""
        if self.home:
            self._fill()
        else:
            self.status.say("")
            self._selected()

    def refresh(self):
        self._run(lambda control: control.look())

    def _refresh_later(self):
        if not self.box.winfo_exists():
            return
        if self.window.worker:
            self.box.after(300, self._refresh_later)
        else:
            self.refresh()

    def _ask(self, *args, **params):
        """One question after another, with this dialog active again in the end."""
        agreed = self.window._ask(*args, **params)
        self._take_over()
        return agreed

    def _take_over(self):
        if self.box.winfo_exists():
            self.box.lift()
            self.box.grab_set()
            self.box.focus_set()

    # --- one device ------------------------------------------------------------------

    def cut_or_restore(self):
        row = self.row
        if row.cut:
            return self._run(lambda control: control.restore([row.device.key]))
        if row.guarded:
            for key in ("ask_cut_guarded", "ask_cut_guarded_again"):
                if not self._ask(key, self.directed(text("ui_go_on")), "stop", name=row.name):
                    return None
        length = self._ask_length(row.name)
        if length is GIVEN_UP or not self._sure("ask_cut", length, "main", name=row.name):
            return None
        return self._run(lambda control: control.cut([row.device.key], length, sure=row.guarded))

    def _sure(self, key, length, color, **params):
        """The last question always repeats the end that was chosen."""
        yes = self.directed(text("ui_yes_cut"))
        if length is None:
            return self._ask(key + "_open", yes, color, **params)
        return self._ask(key + "_until", yes, color, time=when(datetime.now() + length), **params)

    def rename(self):
        row = self.row
        box, problem = self.window._dialog("ui_rename")
        entry = self.window._entry(box, row.name, width=30, justify=self.window.start)
        self.window._grid(box, 0, text("device_name"), entry, text("device_name_note"))
        problem.grid(row=1, column=0, columnspan=2)

        def save(_=None):
            name = entry.get()
            box.destroy()
            self._remember(lambda: household.rename(row.device.key, name))

        entry.bind("<Return>", save)
        self.window._dialog_buttons(box, 2, save)
        self.window._place(box)
        entry.focus_set()
        entry.select_range(0, "end")
        self.window.root.wait_window(box)
        self._take_over()

    def protect(self):
        row = self.row
        self._remember(lambda: household.protect(row.device.key, not row.protected))

    def _remember(self, change):
        """These are kept on this computer, so the router is not asked again."""
        try:
            change()
            self._show(self.home.with_book(household.book()))
        except (AppError, OSError) as e:
            self.problem.say(e)

    # --- the whole home ----------------------------------------------------------------

    def others(self):
        if self.home.cut:
            return self._run(lambda control: control.restore_others())
        length = self._ask_length(text("ui_cut_others"))
        if length is GIVEN_UP or not self._sure("ask_cut_others", length, "stop"):
            return None
        return self._run(lambda control: control.cut_others(length))

    def line(self):
        if self.home.line:
            def restore(control):
                control.restore_line()
                return control.look()

            return self._run(restore)
        length = self._ask_length(text("ui_cut_line"))
        if length is GIVEN_UP or not self._sure("ask_cut_line", length, "stop"):
            return None

        def cut(control):
            if length is not None and not watcher.is_running():
                autostart.start_now()  # only it can end this cut while the window is closed
            control.cut_line(length)
            return control.look()

        return self._run(cut)

    def restore_all(self):
        self._run(lambda control: control.restore_all())

    # --- how long ----------------------------------------------------------------------

    def _ask_length(self, title):
        """A timedelta, None for "until I bring it back", or GIVEN_UP."""
        w = self.window
        box, problem = w._dialog("ui_how_long", "bad")
        answer = [GIVEN_UP]

        def choose(length):
            answer[0] = length
            box.destroy()

        w._label(box, self.directed(title), 14, "text", bold=True).pack(anchor=w.anchor)
        quick = tk.Frame(box, bg=self.colors["card"])
        quick.pack(fill="x", pady=(w.px(10), 0))
        for index, (unit, number) in enumerate(PRESETS):
            button = self._button(quick, text(f"length_{unit}_{number}"), "plain",
                               lambda u=unit, n=number: choose(timedelta(**{u: n})))  # fmt: skip
            w._cell(button, index // 4, index % 4, 4, pady=(w.px(6), 0))
        own = tk.Frame(box, bg=self.colors["card"])
        own.pack(anchor=w.anchor, pady=(w.px(14), 0))
        fields = {}
        for unit in UNITS:
            w._label(own, self.directed(text("unit_" + unit)), 12, "text").pack(side=w.start, padx=w._after(6))
            fields[unit] = w._entry(own, "0", width=4, justify="center")
            fields[unit].pack(side=w.start, padx=w._after(14))
        problem.pack(anchor=w.anchor)

        def use(_=None):
            try:
                length = timedelta(**{unit: int(field.get().strip() or 0) for unit, field in fields.items()})
                if not timedelta(minutes=1) <= length <= Control.MAX_CUT:
                    raise ValueError
            except (ValueError, OverflowError):
                return problem.say(text("cut_length", days=Control.MAX_CUT.days))
            return choose(length)

        for field in fields.values():
            field.bind("<Return>", use)
            field.bind("<FocusIn>", lambda e: e.widget.select_range(0, "end"))
        self._button(own, text("ui_use_length"), "plain", use).pack(side=w.start)
        last = tk.Frame(box, bg=self.colors["card"])
        last.pack(fill="x", pady=(w.px(16), 0))
        self._button(last, text("ui_until_restored"), "plain", lambda: choose(None)).pack(side=w.start)
        cancel = self._button(last, text("ui_cancel"), "plain", box.destroy)
        cancel.pack(side=w.end)
        w._place(box)
        cancel.focus_set()
        w.root.wait_window(box)
        self._take_over()
        return answer[0]

    # --- the read-only check ---------------------------------------------------------------

    def report(self):
        self._run(lambda control: list(control.report()), self._show_report)

    def _show_report(self, results):
        self._again()
        w = self.window
        lines = [text(key, **params) for key, params in results]
        box, _ = w._dialog("ui_report")
        note = w._paragraph(box, 560)
        note.say(text("report_note"))
        note.pack(anchor=w.anchor)
        shown = w._lines(box, self.colors["back"], width=76, height=16)
        shown.pack(fill="both", expand=True, pady=(w.px(8), 0))
        for (key, _), line in zip(results, lines, strict=True):
            good = {"report_ready": "good", "report_not_ready": "bad", "report_shape": "dim"}
            side = "left" if key == "report_shape" else w.start
            w._draw_line(shown, line if key == "report_shape" else self.directed(line), good.get(key, "text"), side)
        shown.see("1.0")
        row = tk.Frame(box, bg=self.colors["card"])
        row.pack(fill="x", pady=(w.px(12), 0))
        copied = w._label(row, "", 12, "good")
        everything = "\n".join((f"{text('app_title')} {__version__}", *lines))
        self._button(row, text("ui_copy_report"), "main", lambda: w._copy(everything, copied)).pack(side=w.start)
        copied.pack(side=w.start, padx=w._before(8))
        self._button(row, text("ui_close"), "plain", box.destroy).pack(side=w.end)
        w._place(box)
        w.root.wait_window(box)
        self._take_over()
