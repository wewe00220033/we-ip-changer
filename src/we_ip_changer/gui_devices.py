"""The dialog with the devices at home. What the buttons do is in `control.py`."""

import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime, timedelta
from tkinter import ttk

from we_ip_changer import __version__, autostart, config, household, watcher
from we_ip_changer.control import Control
from we_ip_changer.errors import AppError
from we_ip_changer.i18n import is_rtl, text, when

COLUMNS = "name", "via", "ip", "mac", "state"
FILTERS = {  # a device that is cut stays visible, so that nobody forgets it
    "online": lambda row: row.device.active or row.cut or row.mine,
    "all": lambda row: True,
    "cut": lambda row: row.cut,
}
MOST_ROWS, USUAL_ROWS, FEWEST_ROWS = 20, 8, 3
PRESETS = (
    ("minutes", 5), ("minutes", 30), ("hours", 1), ("hours", 2), ("hours", 6), ("hours", 12), ("days", 1),
)  # fmt: skip
UNITS = "days", "hours", "minutes"
GIVEN_UP = object()  # the user closed the question about the length


class DevicesDialog:
    def __init__(self, window, directed, colors, home=None):
        self.window, self.directed, self.colors = window, directed, colors
        self.home = home
        self.fitted = None  # the rows and names that the size was made for
        self.box, self.problem = window._dialog("ui_devices", resizable=True)
        self.box.reopen = lambda: DevicesDialog(window, directed, colors, self.home)
        self.covers = False  # as large as the maximised window behind it
        self._draw()
        self._fit()
        self.covers = window._cover(self.box)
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
        self.buttons = {}
        self.filters = tk.Frame(box, bg=card)
        self.filters.pack(fill="x", pady=(w.px(8), 0))
        for name in FILTERS:
            button = self._button(self.filters, text("choice_" + name), "plain", lambda n=name: self._filter(n))
            button.pack(side=w.start, padx=w._after(8))
            self.buttons["filter_" + name] = button
        middle = tk.Frame(box, bg=card)
        middle.pack(fill="both", expand=True, pady=(w.px(8), 0))
        self._table(middle)
        self.details = w._paragraph(box, 800)
        self.details.pack(anchor=w.anchor, pady=(w.px(6), 0))
        self.problem.width = w.em(800)
        self.problem.pack(anchor=w.anchor)
        for title, actions in (
            ("ui_one_device", (
                ("ui_cut", "main", self.cut_or_restore), ("ui_rename", "plain", self.rename),
                ("ui_link", "plain", self.link_or_part),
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

    def _fit(self):
        """Room for every device and its whole name, as far as the screen allows. Too many rows
        would push the buttons at the bottom off a small screen."""
        w, rows = self.window, self.home.rows if self.home else ()
        names = [self.directed(row.name) for row in rows]
        if self.fitted == names:
            return  # the user may have moved the dialog or changed its size
        self.fitted = names
        wanted = self.widths | {"name": max(map(self.measure, [*names, "M" * 14])) + w.px(24)}
        edges = self.bar.winfo_reqwidth() + 2 * w.px(20) + w.px(8)
        for spare in ("mac", "via"):  # the explanation and the copy button still have these
            if sum(wanted.values()) + edges > w.space[0]:
                del wanted[spare]
        wanted["name"] -= max(sum(wanted.values()) + edges - w.space[0], 0)
        self.wanted = wanted
        shown = [name for name in COLUMNS if name in wanted]
        self.table.configure(displaycolumns=shown[::-1] if is_rtl() else shown)
        # A table that is already shown never asks for more width, so its frame does.
        self.room.configure(width=sum(wanted.values()) + self.bar.winfo_reqwidth())
        self.box.update()
        for name, width in wanted.items():
            self.table.column(name, width=width)
        shown = self.details["text"]
        longest = max((" ".join(self._facts(row)) for row in rows), key=len, default="")
        self.details.say(longest)
        self.details.configure(text=self.details["text"] + "\n" * 2)  # a cut adds a sentence
        for height in range(min(max(len(rows), USUAL_ROWS), MOST_ROWS), FEWEST_ROWS - 1, -1):
            self.table.configure(height=height)
            self.box.update_idletasks()
            if self.box.winfo_reqheight() <= w.space[1]:
                break
        self.details.configure(text=shown)
        if not self.covers:
            w._place(self.box)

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
        self.measure = font.measure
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
        samples = "M" * 14, text("via_wifi") + " 0", "000.000.000.000", "DD:DD:DD:DD:DD:DD", " · ".join(longest)
        self.table = ttk.Treeview(
            parent, columns=names, displaycolumns=names[::-1] if is_rtl() else names, show="headings",
            height=8, selectmode="browse", style="Devices.Treeview",
        )  # fmt: skip
        self.widths = {n: font.measure(s) + w.px(24) for n, s in zip(COLUMNS, samples, strict=True)}
        for name, width in self.widths.items():
            self.table.heading(name, text=self.directed(text("column_" + name)), anchor=w.anchor)
            self.table.column(name, width=width, anchor=w.anchor,
                              stretch=name in ("name", "state"))  # fmt: skip
        for tag in ("text", "dim", "title", "bad"):
            self.table.tag_configure(tag, foreground=colors[tag])
        self.room = tk.Frame(parent, bg=colors["card"], height=0)
        self.room.pack()
        self.bar = ttk.Scrollbar(parent, command=self.table.yview)
        self.table.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side=w.end, fill="y")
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
        for row in filter(FILTERS[self.window.settings.devices_shown], self.home.rows):
            plain = "text" if row.device.active else "dim"
            color = "bad" if row.cut else "title" if row.guarded else plain
            d = row.device
            state = self.directed(" · ".join(self._state(row)))
            shown = self.directed(row.name), self._via(d), d.ip or "—", d.key, state
            self.table.insert("", "end", iid=d.key, tags=(color,), values=shown)
        self._fit()
        if chosen and self.table.exists(chosen[0]):
            self.table.selection_set(chosen[0])
        self.status.say(" ".join(self._summary()))
        self._selected()

    def _via(self, device):
        """The number of a Wi-Fi network matters only when the router has several."""
        if not device.wifi:
            return device.port or "—"
        several = len({r.device.port for r in self.home.rows if r.device.wifi}) > 1
        return self.directed(text("via_wifi") + (f" {device.port[4:]}" if several else ""))

    def _filter(self, name):
        try:
            self.window.settings = config.update({"devices_shown": name})
        except (AppError, OSError) as e:
            return self.problem.say(e)
        return self._again()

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
        guarded = bool(row and self._any_protected(row))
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
        self._set("ui_link", free and row and len(home.rows) > 1,
                  text("ui_part" if row and len(row.mates) > 1 else "ui_link"))  # fmt: skip
        rows = home.rows if home else ()
        counts = {"online": sum(r.device.active for r in rows), "all": len(rows), "cut": sum(bool(r.cut) for r in rows)}
        for name, count in counts.items():
            chosen = name == self.window.settings.devices_shown
            self._set("filter_" + name, True, f"{text('choice_' + name)} ({count})", "plain" if chosen else "back")
        hint = text("devices_choose" if self.table.get_children() else "devices_filtered") if rows else ""
        self.details.say(" ".join(self._facts(row)) if row else hint)

    def _facts(self, row):
        d = row.device
        if d.source == "DHCP":
            # The router says 0 when it does not know, as for devices that have left.
            hours, minutes = divmod(d.lease // 60, 60)
            known = hours or minutes
            yield text("device_lease", hours=hours, minutes=minutes) if known else text("device_dhcp")
        elif d.source:
            yield text("device_static")
        if "mac" not in map(str, self.table["displaycolumns"]):
            yield f"MAC: {d.key}."
        if len(row.mates) > 1:
            yield text("device_mates", count=len(row.mates))
        if row.looks_like:
            yield text("device_looks_like", name=row.looks_like)
        if d.wired:
            yield text("device_wired", port=d.port)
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
            self._remember(lambda: household.rename([row.device.key], name))

        entry.bind("<Return>", save)
        self.window._dialog_buttons(box, 2, save)
        self.window._place(box)
        entry.focus_set()
        entry.select_range(0, "end")
        self.window.root.wait_window(box)
        self._take_over()

    def link_or_part(self):
        """Two rows for one device: choose the other one, instead of typing the same name twice."""
        row, w = self.row, self.window
        if len(row.mates) > 1:
            return self._remember(lambda: household.rename([row.device.key], ""))
        box, _ = w._dialog("ui_link")
        w._label(box, self.directed(row.name), 14, "text", bold=True).pack(anchor=w.anchor)
        note = w._paragraph(box, 560)
        note.say(text("device_link_note"))
        note.pack(anchor=w.anchor, pady=(0, w.px(8)))
        others = [r for r in self.home.rows if r.device.key not in row.mates]
        others.sort(key=lambda r: r.name != row.looks_like)
        columns = [c for c in ("name", "via", "ip", "state") if c in self.wanted]
        middle = tk.Frame(box, bg=self.colors["card"])
        middle.pack(fill="both", expand=True)
        table = ttk.Treeview(middle, columns=columns, displaycolumns=columns[::-1] if is_rtl() else columns,
                             show="headings", height=min(max(len(others), 3), 8), selectmode="browse",
                             style="Devices.Treeview")  # fmt: skip
        for name in columns:
            table.heading(name, text=self.directed(text("column_" + name)), anchor=w.anchor)
            table.column(name, width=self.wanted[name], anchor=w.anchor)
        for r in others:
            values = {"name": self.directed(r.name), "via": self._via(r.device), "ip": r.device.ip or "—",
                      "state": self.directed(" · ".join(self._state(r)))}  # fmt: skip
            table.insert("", "end", iid=r.device.key, values=[values[c] for c in columns])
        bar = ttk.Scrollbar(middle, command=table.yview)
        table.configure(yscrollcommand=bar.set)
        bar.pack(side=w.end, fill="y")
        table.pack(side=w.start, fill="both", expand=True)

        def save():
            other = table.selection()[0]
            box.destroy()
            self._remember(lambda: self.home.link(row.device.key, other))

        last = tk.Frame(box, bg=self.colors["card"])
        last.pack(fill="x", pady=(w.px(12), 0))
        act = self._button(last, text("ui_link_these"), "off", save)
        act.configure(state="disabled")
        act.pack(side=w.start)
        table.bind("<<TreeviewSelect>>", lambda _: act.configure(state="normal", bg=self.colors["main"]))
        self._button(last, text("ui_cancel"), "plain", box.destroy).pack(side=w.end)
        w._place(box)
        w.root.wait_window(box)
        return self._take_over()

    def protect(self):
        row = self.row
        on = not self._any_protected(row)
        self._remember(lambda: household.protect(row.mates, on))

    def _any_protected(self, row):
        return any(self.home.row(key).protected for key in row.mates)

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
        if length is GIVEN_UP or not self._sure("ask_cut_these", length, "stop", **self._these()):
            return None
        return self._run(lambda control: control.cut_others(length))

    def _these(self):
        """The filter may hide some of the devices that this is about."""
        others = self.home.others
        return {"count": len(others), "away": sum(not r.device.active for r in others)}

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
