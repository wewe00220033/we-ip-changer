"""The dialog with the devices at home. What the buttons do is in `control.py`."""

import contextlib
import itertools
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import replace
from datetime import datetime, timedelta
from tkinter import ttk

from we_ip_changer import (
    __version__, autostart, config, gui_home, gui_plans, gui_prayer, household, icons, measures, network, plans, usage, watcher,
)  # fmt: skip
from we_ip_changer.control import Control
from we_ip_changer.daily import clock_text
from we_ip_changer.errors import AppError
from we_ip_changer.gui_home import GIVEN_UP, hours_text, shared_way
from we_ip_changer.i18n import is_rtl, listed, text, when

COLUMNS = "name", "via", "ip", "mac", "last", "state"
FILTERS = {  # a device that is cut stays visible, so that nobody forgets it
    "online": lambda row: row.device.active or row.cut or row.resting or row.mine,
    "all": lambda row: True,
    "cut": lambda row: row.cut or row.resting,
    "new": lambda row: not (row.named or row.mine),
}
CARD = "+"  # begins the id of a line that stands for a whole person
MOST_ROWS, USUAL_ROWS, FEWEST_ROWS = 20, 8, 2
PRESETS = (
    ("minutes", 5), ("minutes", 15), ("minutes", 30), ("hours", 1), ("hours", 2), ("hours", 6), ("hours", 12), ("days", 1),
)  # fmt: skip
LONG = ("days", 3), ("days", 7), ("days", 14), ("days", 30)  # only for a device, and only from now on
LATER = 0, 5, 15, 60  # minutes until a cut begins
UNITS = "days", "hours", "minutes"
# (text, background) of a line. Every pair is easy to read (WCAG AA), and each line also says in
# words what its colour means.
OWN_BACK, OWN_INSIDE = "#7a1680", "#3d0f45"  # this computer, and all that belongs to the same person
LOOKS = {
    "cut": ("#fca5a5", "#3a141b"),
    "rest": ("#d0c2fd", "#271d49"),  # offline now because of its daily hours
    "own": ("#ffffff", OWN_BACK),  # with its own background whatever happens to it
    "own_cut": ("#fca5a5", OWN_BACK),
    "own_rest": ("#d0c2fd", OWN_BACK),
    "safe": ("#6ee7b7", "#0b4030"),  # protected. Nothing else in the list is green
    "notice": ("#fcd34d", "#33270b"),  # a guest, a new one, or one whose address may change
    "busy": ("#d9f99d", "#2a360c"),  # uses the network now
    "on": ("#ffffff", None),  # None is the usual one of the theme
    "away": (None, None),
}
CARD_BACK, INSIDE_BACK = "#1f4196", "#152244"  # a person, and the devices below
AWAY_CARD = "#c6d0e6"  # the usual grey is too dark on a card
# What may go wrong while the list follows the router by itself. After anything else it stops,
# above all after a refused login: three of them lock the router.
PASSING = "router_busy", "router_unreachable", "login_duplicate", "login_crowded", "reply_unreadable", "cancelled"


def _in_order(names):
    """From left to right. Tk always puts the pictures at the left, and beside them comes the name
    or, in a language that ends there, the connection that they show."""
    if is_rtl():
        return [name for name in ("last", "via", "state", "mac", "ip", "name") if name in names]
    return [name for name in COLUMNS if name in names]


class DevicesDialog:
    def __init__(self, window, directed, colors, home=None):
        self.window, self.directed, self.colors = window, directed, colors
        self.home = home
        self.fitted = None  # the rows and names that the size was made for
        self.box, self.problem = window._dialog("ui_devices", resizable=True)
        self.box.reopen = lambda: DevicesDialog(window, directed, colors, self.home)
        self.timer = None  # until the second count
        self.box.bind("<Destroy>", lambda event: event.widget is self.box and self._gone(), add="+")
        self.counting = False  # is it still to come?
        self.turn = 0  # a look that began before the last action is out of date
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
        self.gaps = [(self.filters, 8)]
        for name in FILTERS:
            button = self._button(self.filters, text("choice_" + name), "plain", lambda n=name: self._filter(n))
            button.pack(side=w.start, padx=w._after(8))
            self.buttons["filter_" + name] = button
        self.buttons["ui_usage"] = self._button(self.filters, text("ui_usage"), "plain", self.usage)
        self.buttons["ui_usage"].pack(side=w.end)
        self.buttons["ui_timeline"] = self._button(self.filters, text("ui_timeline"), "plain", self.timeline)
        self.buttons["ui_timeline"].pack(side=w.end, padx=w._after(8))
        self.own_place = tk.Frame(box, bg=card)
        self.own_place.pack(fill="x")
        self._own_strip(self.own_place)
        middle = tk.Frame(box, bg=card)
        middle.pack(fill="both", expand=True, pady=(w.px(8), 0))
        self.gaps.append((middle, 8))
        self._table(middle)
        self.details = w._paragraph(box, 800)
        self.details.pack(anchor=w.anchor, pady=(w.px(6), 0))
        self.problem.width = w.em(800)
        self.problem.pack(anchor=w.anchor)
        for title, actions in (
            ("ui_one_device", (
                ("ui_cut", "main", self.cut_or_restore), ("ui_guest", "plain", self.guest),
                ("ui_rename", "plain", self.rename), ("ui_link", "plain", self.link_or_part),
                ("ui_protect", "plain", self.protect), ("ui_daily", "plain", self.daily),
                ("ui_plans", "plain", self.plan),
            )),
            ("ui_the_list", (
                ("ui_add", "plain", self.add), ("ui_forget", "plain", self.forget),
                ("ui_wifi", "plain", self.wifi), ("ui_hub", "plain", self.hub),
                ("ui_copy_ip", "plain", lambda: self._copy("ip")),
                ("ui_copy_mac", "plain", lambda: self._copy("key")),
            )),
            ("ui_whole_home", (
                ("ui_cut_others", "stop", self.others), ("ui_cut_line", "stop", self.everyone),
                ("ui_restore_all", "plain", self.restore_all), ("ui_wifi_open", "stop", self.wifi_mode),
            )),
        ):  # fmt: skip
            row = self._buttons(actions, title)
            self.gaps.append((row, 8))
        last = self._buttons((
            ("ui_refresh", "plain", self.refresh), ("ui_report", "plain", self.report),
            ("ui_guest_wifi", "plain", self.guest_network), ("ui_dns", "plain", self.home_dns),
            ("ui_prayer", "main", self.prayers),
        ))  # fmt: skip
        self.gaps.append((last, 12))
        self._button(last, text("ui_close"), "plain", box.destroy).pack(side=w.end)
        self.live = tk.BooleanVar(box, w.settings.live)
        self.auto = tk.Frame(box, bg=card)
        often = text("choice_" + w.settings.live_seconds)
        self.switch = w._check(self.auto, None, self.live, self._switch_live, text("ui_live", often=often))
        self.switch.pack(side=w.start)
        self.often_width = tkfont.Font(box, w.font(12)).measure(text("live_waits")) + w.px(12)
        self.fresh = w._label(self.auto, "", 12, "dim")
        self.fresh.pack(side=w.start, padx=w._before(12))
        self.known = self._button(last, text("ui_know_them"), "main", self.greet)
        self.copied = w._label(last, "", 12, "good")
        self.copied.pack(side=w.start)

    def _own_strip(self, box):
        """This computer, above the list: what it is called and its addresses, ready to copy."""
        w = self.window
        self.strip = tk.Frame(box, bg=OWN_BACK, padx=w.px(10), pady=w.px(4))
        self.strip.pack(fill="x", pady=(w.px(8), 0))
        self.who, self.where = tk.Frame(self.strip, bg=OWN_BACK), tk.Frame(self.strip, bg=OWN_BACK)
        self.me = icons.picture(box, ("me",), round(tkfont.Font(box, w.font(14)).metrics("linespace") * 1.1), 0)
        tk.Label(self.who, image=self.me, bg=OWN_BACK).pack(side=w.start, padx=w._after(8))
        title = w._label(self.who, self.directed(text("here_title")), 13, "text", bold=True)
        title.configure(fg=icons.SHAPES["me"][1])
        title.pack(side=w.start, padx=w._after(10))
        self.own_name = w._paragraph(self.who, 480, "text")
        self.own_name.pack(side=w.start, padx=w._after(10))
        self.who.update_idletasks()  # a long name gets the rest of the line and no more
        self.own_name.width = min(self.own_name.width, w.space[0] - 3 * w.px(20) - self.who.winfo_reqwidth())
        self.own_values = {}
        for name in ("ip", "mac"):
            value = self.own_values[name] = w._label(self.where, "—", 13, "text", bold=True)
            value.pack(side=w.start, padx=w._after(6))
            label, key = self.directed(text(f"ui_copy_{name}")), f"own_{name}"
            button = self.buttons[key] = self._button(self.where, label, "plain", lambda n=name: self._copy_own(n))
            wide = tkfont.Font(box, w.font(12, "bold")).measure
            button.configure(pady=w.px(3), width=-(-wide(label) // wide("0")))  # so that "copied" moves nothing
            button.pack(side=w.start, padx=w._after(12 if name == "ip" else 0))
        self._show_own()

    def _show_own(self):
        """What is certain and no more: the MAC address only as the router lists it for this address."""
        home = self.home
        here = home.here if home else network.own_address()
        row = home.own if home else None
        self.own = {"ip": here or (row.device.ip if row else ""), "mac": row.device.key if row else ""}
        for name, value in self.own.items():
            self.own_values[name].configure(text=value or "—")
            self._set(f"own_{name}", value)
        if row:
            return self.own_name.say(f"{row.name} · {self._via(row.device)}")
        missing = text("here_unlisted" if self.own["ip"] else "here_unknown")
        return self.own_name.say(missing if home else "")

    def _copy_own(self, name):
        self.window._copy(self.own[name], self.buttons[f"own_{name}"], self.directed(text(f"ui_copy_{name}")))

    def _place_own(self):
        """In one line, or in two when the screen is too narrow for that."""
        w = self.window
        self.strip.update_idletasks()
        needed = self.who.winfo_reqwidth() + self.where.winfo_reqwidth() + w.px(20)
        beside = needed + 2 * w.px(20) <= w.space[0]
        self.who.pack(side=w.start if beside else "top", anchor=w.anchor)
        self.where.pack(side=w.end if beside else "top", anchor=w.anchor, pady=(0 if beside else w.px(4), 0))
        self.auto.pack_forget()
        self.filters.update_idletasks()
        room = w.space[0] - 2 * w.px(20) - self.filters.winfo_reqwidth()
        beside = self.switch.winfo_reqwidth() + self.often_width + w.px(20) <= room
        if beside:
            self.auto.pack(in_=self.filters, side=w.start, padx=w._before(8))
        else:
            self.auto.pack(in_=self.own_place, before=self.strip, fill="x", pady=(w.px(6), 0))
        self.auto.lift()

    def _fit(self, still=False):
        """Room for every device and its whole name, as far as the screen allows. Too many rows
        would push the buttons at the bottom off a small screen. `still` changes nothing while all
        that can be read fits as it is."""
        w, rows = self.window, self.home.rows if self.home else ()
        people = self.home.people if self.home else ()
        names = [self.directed(row.name) for row in rows]
        names += [self._name(rows[0], len(rows)) for rows in people if len(rows) > 1]
        names += [self._inside(row) for row in rows if len(row.mates) > 1]
        links = [self._links(rows) for rows in people] + [self._via(row.device) for row in rows]
        ages = [self._last(rows)[0] for rows in people] + [self._last((row,))[0] for row in rows]
        states = [self.directed(" · ".join(self._state(row))) for row in rows]
        cards = [self._person_state(rows) for rows in people if len(rows) > 1]
        fitting = names, links, states, cards, ages, self.status["text"].count("\n"), self.own_name["text"], *self.own.values()
        if self.fitted == fitting:
            return  # the user may have moved the dialog or changed its size
        before, self.fitted = self.fitted, fitting
        same = still and before and [part for n, part in enumerate(before) if n not in (1, 2, 3, 4)] == [
            part for n, part in enumerate(fitting) if n not in (1, 2, 3, 4)]  # fmt: skip
        if same and self._readable(names, links, ages, states, cards):
            return
        self._place_own()
        wanted = self.widths | {"name": max(map(self.measure, [*names, "M" * 14])) + w.px(24)}
        wanted["via"] = max(wanted["via"], *(self.measure(link) + w.px(24) for link in links), 0)
        said = {"state": [*map(self.measure, states), *map(self.measure_title, cards)], "last": [*map(self.measure, ages)]}
        wanted["state"] = max(wanted["state"], *(size + w.px(24) for size in said["state"]), 0)
        wanted["last"] = max(wanted["last"], *(self.measure(age) + w.px(24) for age in ages), 0)
        edges = self.bar.winfo_reqwidth() + 2 * w.px(20) + w.px(8) + self.signs
        # These two can give up what they do not need now, before a whole column has to go.
        spared = {name: wanted[name] - w.px(24) - max(self.measure_title(self.directed(text("column_" + name))), *sizes, 0)
                  for name, sizes in said.items()}  # fmt: skip
        for spare in ("mac", "via", "ip"):  # the explanation and the copy buttons still have these
            if sum(wanted.values()) - sum(spared.values()) + edges > w.space[0]:
                del wanted[spare]
        for name, most in spared.items():
            wanted[name] -= min(max(sum(wanted.values()) + edges - w.space[0], 0), most)
        wanted["name"] -= max(sum(wanted.values()) + edges - w.space[0], 0)
        self.wanted = wanted
        self.table.configure(displaycolumns=_in_order(wanted))
        # A table that is already shown never asks for more width, so its frame does.
        self.room.configure(width=sum(wanted.values()) + self.signs + self.bar.winfo_reqwidth())
        self.box.update()
        for name, width in wanted.items():
            self.table.column(name, width=width)
        shown = self.details["text"]
        longest = max((" ".join(self._facts(row)) for row in rows), key=len, default="")
        self.details.say(longest)
        self.details.configure(text=self.details["text"] + "\n" * 2)  # a cut adds a sentence
        lines = len(rows) + sum(len(rows) > 1 for rows in people)
        for part in (1, 0.4):  # a low screen gets smaller gaps before the buttons leave it
            for widget, gap in self.gaps:
                widget.pack_configure(pady=(w.px(gap * part), 0))
            for height in range(min(max(lines, USUAL_ROWS), MOST_ROWS), FEWEST_ROWS - 1, -1):
                self.table.configure(height=height)
                self.box.update_idletasks()
                if self.box.winfo_reqheight() <= w.space[1]:
                    break
            else:
                continue
            break
        self.details.configure(text=shown)
        if not self.covers:
            w._place(self.box)

    def _readable(self, names, links, ages, states, cards):
        """Does all this fit in the columns as they are?"""
        said = {"name": map(self.measure, names), "via": map(self.measure, links), "last": map(self.measure, ages),
                "state": [*map(self.measure, states), *map(self.measure_title, cards)]}  # fmt: skip
        shown = set(map(str, self.table["displaycolumns"]))
        return all(max(sizes, default=0) + self.window.px(10) <= self.table.column(name, "width")
                   for name, sizes in said.items() if name in shown)  # fmt: skip

    def _button(self, parent, label, color, action):
        return self.window._button(parent, self.directed(label), color, action)

    def _buttons(self, actions, title=None):
        w = self.window
        row = tk.Frame(self.box, bg=self.colors["card"])
        row.pack(fill="x")
        if title:
            about = w._label(row, self.directed(text(title)), 12, "dim")
            about.configure(width=15, anchor=w.anchor)
            about.pack(side=w.start)
        for key, color, action in actions:
            self.buttons[key] = self._button(row, text(key), color, action)
            self.buttons[key].pack(side=w.start, padx=w._after(8))
        return row

    def _table(self, parent):
        w, colors = self.window, self.colors
        font = tkfont.Font(parent, w.font(12))
        self.measure, self.measure_title = font.measure, tkfont.Font(parent, w.font(12, "bold")).measure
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
        via = max(text("via_wifi") + " 0", text("via_cable", port="LAN4"), key=font.measure)
        spans = [gui_home.span(minutes * 60) for minutes in (59, 90, 150, 690, 59 * 1440)]
        ago = max((text("glance_" + kind, age=age) for kind in ("idle", "maybe", "over", "left", "last") for age in spans), key=font.measure)
        samples = "M" * 14, via, "000.000.000.000", "DD:DD:DD:DD:DD:DD", ago, " · ".join(longest)
        self.table = ttk.Treeview(
            parent, columns=names, displaycolumns=_in_order(names), show=("tree", "headings"),
            height=8, selectmode="browse", style="Devices.Treeview",
        )  # fmt: skip
        # Small pictures at the left: how long ago something happened, how it is connected, and
        # whether it is busy.
        look.layout("Devices.Treeview.Item", [("Treeitem.image", {"side": "left"})])
        size = font.metrics("linespace") * 9 // 10
        self.pictures = {
            names: icons.picture(parent, names, size, w.px(8))
            for names in itertools.product(("wifi", "cable", "people", "me", ""), ("busy", "shared", ""), ("s", "m", "h", "d", "mo", ""))
        }
        self.signs = self.pictures["", "", ""].width() + w.px(8)
        self.table.column("#0", width=self.signs, minwidth=self.signs, stretch=False)
        self.widths = {n: font.measure(s) + w.px(24) for n, s in zip(COLUMNS, samples, strict=True)}
        for name, width in self.widths.items():
            self.table.heading(name, text=self.directed(text("column_" + name)), anchor=w.anchor)
            self.table.column(name, width=width, anchor=w.anchor,
                              stretch=name in ("name", "state"))  # fmt: skip
        for name, (fore, back) in LOOKS.items():
            plain = back is None or name == "busy"  # nothing to worry about
            fore, back = fore or colors["dim"], back or colors["back"]
            if back == OWN_BACK:
                places = ("", back), ("_inside", OWN_INSIDE), ("_card", back)
            else:
                places = ("", back), ("_inside", INSIDE_BACK if plain else back), ("_card", CARD_BACK if plain else back)
            for place, other in places:
                shade = AWAY_CARD if name + place == "away_card" else fore
                self.table.tag_configure(name + place, foreground=shade, background=other)
            self.table.tag_configure(name + "_card", font=w.font(12, "bold"))
        self.room = tk.Frame(parent, bg=colors["card"], height=0)
        self.room.pack()
        self.bar = ttk.Scrollbar(parent, command=self.table.yview)
        self.table.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side=w.end, fill="y")
        self.table.pack(side=w.start, fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _: self._selected())
        self.table.bind("<Double-1>", lambda event: self.table.identify_row(event.y) and self.timeline())

    # --- showing -------------------------------------------------------------------

    @property
    def row(self):
        chosen = self.table.selection()
        return self.home.row(chosen[0].removeprefix(CARD)) if self.home and chosen else None

    @property
    def rows(self):
        """What the chosen line stands for: one device, or everything that a person has."""
        row = self.row
        if row and self.table.selection()[0].startswith(CARD):
            return self._mates(row)
        return (row,) if row else ()

    def _mates(self, row):
        return tuple(self.home.row(key) for key in row.mates)

    def _picture(self, rows):
        """This computer and its person have a sign of their own, a person with several devices has
        the sign for that, and each other device its way."""
        active = [row for row in rows if row.device.active]
        way = "" if not active else "cable" if rows[0].device.wired else "wifi"
        way = "me" if any(row.mine for row in rows) else "people" if len(rows) > 1 else way
        use = "busy" if any(map(self._busy, active)) else "shared" if any(shared_way(self.home, r) for r in active) else ""
        return self.pictures[way, use, self._last(rows)[1]]

    def _busy(self, row):
        return self.home.busy(row) is not None

    def _last(self, rows):
        """When it was last busy or here, and the sign for how long ago. A person was there when
        any of the devices was."""
        there = [row for row in rows if row.device.active] or rows
        order = "busy", "among", "idle", "maybe", "on", "over", "here", "left", "last"
        said = [(order.index(kind) if row.device.active else 0, -value if kind in ("busy", "among") else value, row)
                for row in there for kind, value in self.home.glance(row)[:1]]  # fmt: skip
        if not said:
            return "—", ""
        words, sign = next(gui_home.glance(self.home, min(said, key=lambda one: one[:2])[2]))
        return self.directed(words), sign

    def _state(self, row):
        if row.cut:
            end = self.home.end(row.cut)
            yield text("device_cut_until", time=when(end)) if end else text("device_cut_open")
        if row.guest:
            yield text("device_guest", time=when(self.home.end(row.guest)))
        if daily := self.home.hours(row):
            times = {"start": clock_text(daily.start), "end": clock_text(daily.end)}
            yield text("device_resting", **times) if row.resting else text("device_daily", **times)
        if coming := gui_plans.next_of(row):
            yield text("device_planned", time=when(datetime.fromtimestamp(coming)))
        if coming := next(filter(None, map(gui_prayer.next_cut, (row.device.key, *row.mates))), None):
            yield text("device_prayer", time=coming)
        if row.mine:
            yield text("device_mine")
        if row.protected:
            yield text("device_protected")
        if row.hub:
            yield text("device_hub")
        if row.new and not row.named:
            yield text("device_new")
        if row in self.home.shut_out:
            yield text("device_not_listed")
        if row.device.made_up_mac:
            yield text("device_made_up")
        if not (row.cut or row.resting):
            use = self.home.use(row) if row.device.active else None
            if self._busy(row):
                yield text("device_busy")
            elif way := shared_way(self.home, row):
                yield text("device_shared", way=way)
            elif use and use.busy is False:
                yield text("device_quiet")
            else:
                yield text("device_online" if row.device.active else "device_away")

    def _fill(self, breaks=0, still=False):
        """With at least so many line breaks above the table, which then stays where it is. `still`
        keeps the size of the dialog too, as long as everything can be read in it."""
        chosen, lines = self.table.selection(), []
        for rows in self.home.people:
            # One device that fits is enough to show the person with all the others.
            if not any(map(FILTERS[self.window.settings.devices_shown], rows)):
                continue
            if len(rows) > 1:
                shown = self._name(rows[0], len(rows)), self._links(rows), "", "", self._last(rows)[0], self._person_state(rows)
                lines.append((CARD + rows[0].device.key, self._color(rows) + "_card", self._picture(rows), shown))
            for row in rows:
                d = row.device
                name = self._inside(row) if len(rows) > 1 else self.directed(row.name)
                state = self.directed(" · ".join(self._state(row)))
                place = "_inside" if len(rows) > 1 else ""
                shown = name, self._via(d), d.ip or "—", d.key, self._last((row,))[0], state
                lines.append((d.key, self._color((row,)) + place, self._picture((row,)), shown))
        if tuple(line[0] for line in lines) == self.table.get_children():  # nothing jumps
            for key, look, picture, shown in lines:
                self.table.item(key, tags=(look,), image=picture, values=shown)
        else:
            place = self.table.yview()[0]
            self.table.delete(*self.table.get_children())
            for key, look, picture, shown in lines:
                self.table.insert("", "end", iid=key, tags=(look,), image=picture, values=shown)
            self.table.yview_moveto(place)
        if chosen and self.table.exists(chosen[0]):
            self.table.selection_set(chosen[0])
        self.status.configure(fg=self.colors["warn" if self.home.wifi_off or self.home.strangers else "text"])
        if self.home.strangers:
            self.known.pack(side=self.window.end, padx=self.window._after(8))
        else:
            self.known.pack_forget()
        self.status.say(" ".join(self._summary()))
        self._show_own()
        shown = self.status["text"]
        self.status.configure(text=shown + "\n" * (breaks - shown.count("\n")))
        self._fit(still)  # new devices make the lines above the table longer
        self._selected()

    def _color(self, rows):
        own = any(row.mine for row in self._mates(rows[0]))
        if all(row.cut for row in rows):
            return "own_cut" if own else "cut"
        if all(row.cut or row.resting for row in rows):
            return "own_rest" if own else "rest"
        if rows[0].guarded:
            return "own" if own else "safe"
        active = [row for row in rows if row.device.active]
        if any(row.guest or row.new and not row.named for row in rows) or any(r.device.made_up_mac for r in active):
            return "notice"
        return "busy" if any(map(self._busy, active)) else "on" if active else "away"

    def _name(self, row, count):
        return self.directed(text("person_line", name=row.name, count=count))

    def _inside(self, row):
        """A device below its person, by the name that the router knows."""
        name = row.device.name or row.device.host or row.device.key
        return self.directed(f"    •  {name}")  # a sign that the font has, or the line is split

    def _links(self, rows):
        """How a person is connected right now, which may be in two ways."""
        links = dict.fromkeys(self._via(row.device) for row in rows if row.device.active)
        return self.directed(" + ".join(links)) if links else "—"

    def _person_state(self, rows):
        cut = [row for row in rows if row.cut]
        if cut and len(cut) < len(rows):
            return self.directed(text("person_partly_cut", cut=len(cut), count=len(rows)))
        states = [part for row in rows for part in self._state(row)]
        states = [part for part in dict.fromkeys(states) if part != text("device_made_up")]
        # Only the strongest of these is said about all of them together.
        shared = [text("device_shared", way=way) for way in dict.fromkeys(shared_way(self.home, row) for row in rows) if way]
        about = [text("device_busy"), *shared, *(text("device_" + state) for state in ("online", "quiet", "away"))]
        there = [state for state in about if state in states]
        states = [state for state in states if state not in there[1:]]
        return self.directed(" · ".join(states))

    def _via(self, device):
        """The number of a Wi-Fi network matters only when the router has several."""
        if device.wired:
            return self.directed(text("via_cable", port=device.port))
        if not device.wifi:
            return device.port or "—"
        several = len({r.device.port for r in self.home.rows if r.device.wifi}) > 1
        signal = " · " + measures.signal(device.signal) if device.active and device.signal is not None else ""
        return self.directed(text("via_wifi") + (f" {device.port[4:]}" if several else "") + signal)

    def _filter(self, name):
        try:
            self.window.settings = config.update({"devices_shown": name})
        except (AppError, OSError) as e:
            return self.problem.say(e)
        return self._again()

    def _summary(self):
        home = self.home
        if home.strangers:
            yield text("devices_strangers", names=listed(home.strangers))
            for name, other in home.perhaps_known:
                yield text("devices_perhaps_known", name=name, other=other)
        if home.wifi_off:
            until = home.wifi_until
            yield text("wifi_open_until", time=when(until)) if until else text("wifi_open_open")
        if home.wifi_blocks:
            yield text("wifi_blocks")
        if home.cut:
            end = home.end(home.cut)
            key = "line_cut" if home.all_cut else "others_cut"
            yield text(f"{key}_until", time=when(end)) if end else text(f"{key}_open")
        if home.outside:
            yield text("device_joined", names=", ".join(home.outside))
        if home.left_out:
            yield text("device_left_out", name=", ".join(home.left_out))
        if plans.of([r.device.key for r in home.rows]) and not watcher.is_running():
            yield text("plans_asleep")
        if not home.clock.right:
            yield text("router_clock_wrong")
        if not home.cut:
            online = sum(r.device.active for r in home.rows)
            count = len(home.rows)
            yield text("devices_count", online=online, count=count) if count else text("devices_none")
        if moving := gui_home.moving(home):
            yield moving
        elif self.counting:  # in the place of that sentence, so the list hardly moves later
            yield text("usage_soon")

    def _selected(self):
        """The buttons follow the chosen device and what is cut now."""
        row, free, home = self.row, not self.window.worker, self.home
        rows = self.rows
        cut = bool(rows) and all(r.cut for r in rows)
        self._set("ui_cut", free and row, text("ui_restore" if cut else "ui_cut"), "main" if cut else "stop")
        self._set("ui_rename", free and row)
        guarded = bool(row and self._any_protected(row))
        self._set("ui_protect", free and row, text("ui_unprotect" if guarded else "ui_protect"))
        self._set("ui_hub", free and row, text("ui_not_hub" if row and all(r.hub for r in rows) else "ui_hub"))
        self._set("ui_daily", free and row)
        self._set("ui_plans", free and row)
        for key in ("ui_guest_wifi", "ui_dns", "ui_usage"):
            self._set(key, free and home)
        self._set("ui_timeline", row)
        one = len(rows) == 1  # a person has several addresses
        self._set("ui_copy_ip", one and row.device.ip)
        self._set("ui_copy_mac", one)
        guest = any(r.guest for r in (self._mates(row) if row else ()))
        self._set("ui_guest", free and row, text("ui_guest_end" if guest else "ui_guest"))
        self._set("ui_add", free and home)
        self._set("ui_forget", free and row)
        inside = bool(row) and all(home.lets_in(r.device.key) for r in rows)
        self._set("ui_wifi", free and row and (home.wifi or home.wifi_off), text("ui_wifi_off" if inside else "ui_wifi"))
        line = bool(home and home.all_cut)
        others = bool(home and home.cut) and not line
        self._set("ui_cut_others", free and home, text("ui_restore_others" if others else "ui_cut_others"),
                  "main" if others else "stop")  # fmt: skip
        self._set("ui_cut_line", free and home, text("ui_restore_line" if line else "ui_cut_line"),
                  "main" if line else "stop")  # fmt: skip
        opened = bool(home and home.wifi_off)
        self._set("ui_wifi_open", free and home and (home.wifi or opened),
                  text("ui_wifi_only" if opened else "ui_wifi_open"), "main" if opened else "stop")  # fmt: skip
        self._set("ui_restore_all", free and home and any(r.cut for r in home.rows))
        self._set("ui_refresh", free)
        self._set("ui_prayer", free and home, color="main")
        self._set("ui_report", free)
        self._set("ui_link", free and row, text("ui_part" if one and len(row.mates) > 1 else "ui_link"))
        rows = home.rows if home else ()
        counts = {name: sum(bool(fits(r)) for r in rows) for name, fits in FILTERS.items()}
        counts["online"] = sum(r.device.active for r in rows)
        for name, count in counts.items():
            chosen = name == self.window.settings.devices_shown
            self._set("filter_" + name, True, f"{text('choice_' + name)} ({count})", "plain" if chosen else "back")
        hint = text("devices_choose" if self.table.get_children() else "devices_filtered") if rows else ""
        self.details.say(" ".join(self._facts(row, self.rows)) if row else hint)

    def _facts(self, row, rows=()):
        yield from self._state_facts(row, rows)
        places = {r.name_at for r in rows or (row,)}
        if place := next((p for p in ("refused", "rule", "unseen", "soon", "shared") if p in places), None):
            yield text("name_" + place)

    def _state_facts(self, row, rows):
        d = row.device
        if len(rows) > 1:
            yield text("person_note", count=len(rows))
        elif not (d.source or d.name or d.ip or row.cut or row.guest):
            yield text("device_unseen")
        if row.guest:
            yield text("device_guest_note")
        if daily := self.home.hours(row):
            yield hours_text(daily) + " " + text("daily_back" if row.cut else "daily_facts")
        if row.drifted:
            yield text("daily_drifted")
        if len(rows) > 1:
            return
        yield from gui_home.activity(self.home, row)
        if self.home.lets_in(d.key) is not None and not d.wired:
            out = "device_wifi_out_later" if self.home.wifi_off else "device_wifi_out"
            yield text("device_wifi_in" if self.home.lets_in(d.key) else out)
        if d.source == "DHCP":
            # The router says 0 when it does not know, as for devices that have left.
            yield text("device_lease", age=measures.lasting(d.lease)) if d.lease >= 60 else text("device_dhcp")
        elif d.source:
            yield text("device_static")
        for name, value in ("mac", d.key), ("ip", d.ip):
            if value and name not in map(str, self.table["displaycolumns"]):
                yield f"{name.upper()}: {value}."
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
            if self.window.is_open(self.box):
                (done or self._show)(result)
                self._selected()

        def failed(problem):
            if self.window.is_open(self.box):
                self._again()
                self.problem.say(problem)

        if self.window.worker:  # the timer of the window ends a cut right now
            return self.problem.say(text("router_busy"))
        self.turn += 1
        self.window.stop_aside.set()  # it logs out and makes room
        self.problem.say("")
        self.window.run(lambda service: action(Control(service)), finished, quiet=True, failed=failed)
        self.status.say(text("ui_working"))
        self._selected()
        return None

    def _show(self, home):
        self.home, self.counting = home, bool(home.usage)
        self._fill()
        self._say_fresh()
        self._measure_later(min(usage.WAIT, self._pause) if self.window.settings.live else usage.WAIT)

    # --- by itself ------------------------------------------------------------------

    @property
    def _pause(self):
        return int(self.window.settings.live_seconds)

    def _switch_live(self):
        try:
            self.window.settings = config.update({"live": self.live.get()})
        except (AppError, OSError) as e:
            self.live.set(not self.live.get())
            return self.problem.say(e)
        if self.live.get():
            return self._measure_later(0)
        self.window.stop_aside.set()
        return self._stop_timer()

    def _say_fresh(self, problem=None):
        now = f"{datetime.now():%H:%M:%S}"
        self.fresh.configure(text=self.directed(text("live_waits") if problem else text("live_at", time=now)))

    def _gone(self):
        self._stop_timer()
        self.window.stop_aside.set()

    def _follow(self):
        """Read the list again without a button being pressed. What the user does meanwhile comes
        first: the answer is then thrown away, and the next one is asked for later."""
        turn, home = self.turn, self.home

        def finished(found, problem):
            if not self.window.is_open(self.box):
                return
            waited, self.counting = self.counting, False
            if problem and problem.code not in PASSING:
                self.live.set(False)  # only in this dialog: the setting stays as it is
                self.fresh.configure(text="")
                return self.problem.say(problem)
            free = turn == self.turn and not self.window.worker and self.box.grab_current() is self.box
            if self.window.settings.live and not self.timer:
                self._measure_later(self._pause)
            if found and free:
                with contextlib.suppress(AppError):  # a name may have changed since
                    found = found.with_book(household.book())
                self.home = found
            if free and (found or waited):
                self._fill(self.status["text"].count("\n"), still=True)
            if free and (found or problem.code != "cancelled"):
                self._say_fresh(problem)

        self.window.look_aside(lambda service: Control(service).follow(home), finished)

    def _measure_later(self, seconds):
        self._stop_timer()
        self.timer = self.window.root.after(seconds * 1000, self._measure)

    def _stop_timer(self):
        if self.timer:
            self.window.root.after_cancel(self.timer)
        self.timer = None

    def _measure(self):
        """The second count, which tells who is busy now. It waits while the user is answering a
        question, and only the next look tries again after a problem."""
        self.timer = None
        if not self.window.is_open(self.box):
            return
        away = self.window.root.state() == "iconic"
        if self.window.worker or self.window.aside or away or self.box.grab_current() is not self.box:
            return self._measure_later(2)
        if self.window.settings.live and self.home:
            return self._follow()

        def finished(found):
            self.counting = False
            if self.window.is_open(self.box):
                self.home = replace(self.home, usage=found.usage, presence=found.presence)  # names may have changed since
                self._fill(self.status["text"].count("\n"))

        def failed(_):
            self.counting = False
            if self.window.is_open(self.box):
                self._fill(self.status["text"].count("\n"))

        self.window.run(lambda service: Control(service).measure(self.home), finished, quiet=True, failed=failed)
        self._selected()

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
        if not self.window.is_open(self.box):
            return
        if self.window.worker:
            self.window.root.after(300, self._refresh_later)
        else:
            self.refresh()

    def _ask(self, *args, **params):
        """One question after another, with this dialog active again in the end. For the whole
        home the button must be held."""
        agreed = self.window._ask(*args, **params)
        self._take_over()
        return agreed

    def _take_over(self):
        if self.window.is_open(self.box):
            self.box.lift()
            self.box.grab_set()
            self.box.focus_set()

    # --- one device ------------------------------------------------------------------

    def cut_or_restore(self):
        row, back = self.row, all(r.cut for r in self.rows)
        rows = self._which(back)
        if not rows:
            return None
        keys, name = [r.device.key for r in rows], self._called(rows)
        if back:
            return self._run(lambda control: control.restore(keys))
        if row.guarded:
            for key in ("ask_cut_guarded", "ask_cut_guarded_again"):
                if not self._ask(key, self.directed(text("ui_go_on")), "stop", name=row.name):
                    return None
        answer = self._ask_length(name, starts=True)
        if answer is GIVEN_UP:
            return None
        later, length = answer
        if later:
            return self._cut_later(rows, name, later, length)
        if not self._sure("ask_cut", length, "main", name=name):
            return None
        return self._run(lambda control: control.cut(keys, length, sure=row.guarded))

    def _cut_later(self, rows, name, later, length):
        begin = gui_plans.whole_minute(datetime.now() + later)
        if not self._ask("ask_cut_later", self.directed(text("ui_yes_later")), "main", name=name,
                         start=when(begin), time=when(begin + length)):  # fmt: skip
            return None
        return self.keep_plan(plans.Plan(plans.ONCE, at=begin.timestamp(), length=round(length / timedelta(minutes=1)),
                                         **self.about(rows)))  # fmt: skip

    def about(self, rows):
        """Whom a plan is for."""
        whole = len(rows) > 1 and len(rows) == len(rows[0].mates)
        return {"keys": tuple(r.device.key for r in rows), "person": whole, "sure": rows[0].guarded}

    def watch(self):
        """The watcher begins every cut that is planned, so it has to be there."""
        if not watcher.is_running():
            autostart.start_now()
            self.window.root.after(1500, self.window._show_idle)

    def prayers(self):
        gui_prayer.PrayerDialog(self)

    def keep_plan(self, plan):
        try:
            plans.add(plan)
            self.watch()
        except (AppError, OSError) as e:
            self.problem.say(e)
            return False
        self._again()
        return True

    def plan(self):
        """What is planned for this person or device, and more of it."""
        rows = self._which(False)
        if rows:
            gui_plans.show(self, rows, self._called(rows))

    def stop_plan(self, plan):
        """Nothing of it happens any more, and a cut that it has made is over at once."""
        now = datetime.now().timestamp()
        goes_on = plan.running(now) or plan.coming(now)
        try:
            plans.remove([plan.id])
        except (AppError, OSError) as e:
            return self.problem.say(e)
        if goes_on and goes_on[0] <= now:
            self._run(lambda control: control.end_planned(plan.keys, goes_on[1], plan.person))
        else:
            self._again()
        if plan.both:
            self.problem.say(text("plan_stopped_here"))
        return None

    def _called(self, rows):
        """For the questions, which must say what they are about."""
        if len(rows) > 1:
            return text("person_all", name=rows[0].name, count=len(rows))
        if len(rows[0].mates) > 1:
            return text("person_one", name=rows[0].name, link=self._link(rows[0]))
        return rows[0].name

    def _link(self, row):
        known = " · ".join(filter(None, (self._via(row.device).strip("—"), row.device.name or row.device.key)))
        return known if row.device.active else f"{known} ({text('device_away')})"

    def _which(self, back):
        """Everything that a person has, or one connection. Empty when the user gave up."""
        chosen, mates = self.rows, self._mates(self.row)
        if back:  # only what is cut can be restored
            mates = tuple(r for r in mates if r.cut)
        if len(mates) == 1:
            return chosen
        w, answer = self.window, []

        def choose(rows):
            answer.extend(rows)
            box.destroy()

        box, _ = w._dialog("ui_which_back" if back else "ui_which")
        w._label(box, self.directed(self.row.name), 14, "text", bold=True).pack(anchor=w.anchor)
        note = w._paragraph(box, 560)
        note.say(text("which_note"))
        note.pack(anchor=w.anchor, pady=(0, w.px(8)))
        choices = [(text("which_all", count=len(mates)), "main", mates)]
        for r in mates if len(chosen) > 1 else chosen:
            choices.append((text("which_one", link=self._link(r)), "plain", (r,)))
        for label, color, rows in choices:
            button = self._button(box, label, color, lambda rows=rows: choose(rows))
            button.pack(fill="x", pady=(w.px(6), 0))
        cancel = self._button(box, text("ui_cancel"), "plain", box.destroy)
        cancel.pack(anchor=w.anchor, pady=(w.px(16), 0))
        w._place(box)
        cancel.focus_set()
        w.root.wait_window(box)
        self._take_over()
        return tuple(answer)

    def guest(self):
        """The internet for a while, for everything that this person has."""
        row = self.row
        rows = self._mates(row)
        keys, name = [r.device.key for r in rows], self._called(rows)
        if any(r.guest for r in rows):
            if self._ask("ask_guest_end", self.directed(text("ui_go_on")), name=name):
                self._run(lambda control: control.restore(keys))
            return None
        if row.guarded:
            return self.problem.say(text("guest_guarded", name=name))
        length = self._ask_length(name, guest=True)
        if length is GIVEN_UP or not self._ask(
            "ask_guest", self.directed(text("ui_yes_guest")), name=name, time=when(datetime.now() + length)
        ):
            return None
        return self._run(lambda control: control.welcome(keys, length))

    def daily(self):
        """Hours without internet that come back by themselves, for a person or one device."""
        row, rows = self.row, self._which(False)
        if not rows:
            return None
        if guests := [r.name for r in rows if r.guest]:
            return self.problem.say(text("daily_guest", name=guests[0]))
        keys, name = [r.device.key for r in rows], self._called(rows)
        now = next((self.home.hours(r) for r in rows if r.daily), None)
        daily = gui_home.ask_hours(self, name, now, any(r.device.made_up_mac for r in rows))
        if daily is GIVEN_UP:
            return None
        if daily and daily.daytime:
            return self._daytime(rows, name, daily)
        if daily and row.guarded and not self._ask("ask_cut_guarded", self.directed(text("ui_go_on")), "stop", name=name):
            return None
        return self._run(lambda control: control.set_daily(keys, daily, sure=row.guarded))

    def _daytime(self, rows, name, daily):
        """The router cannot keep these hours alone, so they become a period that the watcher begins."""
        plan = plans.Plan(plans.HOURS, periods=((daily.start, daily.end),), days=daily.days, **self.about(rows))
        if not gui_plans.agreed(self, plan, name):
            return None
        if self.keep_plan(plan) and any(r.daily for r in rows):  # they take the place of the hours from before
            self._run(lambda control: control.set_daily([r.device.key for r in rows], None))
        return None

    # --- the router's own settings ----------------------------------------------------

    def usage(self):
        gui_home.usage_facts(self, self.home)

    def timeline(self):
        gui_home.timeline_report(self, self.home, self.rows)

    def guest_network(self):
        self._run(lambda control: control.guest_wifi(), lambda found: gui_home.guest_network(self, found))

    def home_dns(self):
        self._run(lambda control: control.home_dns(), lambda found: gui_home.home_dns(self, found))

    # --- the list itself -----------------------------------------------------------------

    def add(self):
        """A device by its address, whether it has been here or not."""
        w = self.window
        box, problem = w._dialog("ui_add")
        name, address = w._entry(box, width=30, justify=w.start), w._entry(box, width=30, justify="center")
        w._grid(box, 0, text("device_name"), name, text("add_name_note"))
        w._grid(box, 1, self.directed(text("add_address")), address, text("add_address_note"))
        wifi = tk.BooleanVar(box, False)
        if self.home.wifi or self.home.wifi_off:
            w._grid(box, 2, text("ui_wifi"), w._check(box, None, wifi), text("add_wifi_note"))
        problem.grid(row=3, column=0, columnspan=2)

        def save(_=None):
            try:
                key = self.home.add(address.get(), name.get())
            except (AppError, OSError) as e:
                return problem.say(e)
            box.destroy()
            self._show(self.home.with_book(household.book()))
            if wifi.get() and not self.home.lets_in(key):
                return self._run(lambda control: control.allow([key], True) and control.look())
            return self._refresh_later()  # which gives the router the name

        for field in (name, address):
            field.bind("<Return>", save)
        w._dialog_buttons(box, 4, save, text("ui_add"))
        w._place(box)
        name.focus_set()
        w.root.wait_window(box)
        self._take_over()

    def forget(self):
        rows = self.rows
        name = self._called(rows)
        if any(r.device.active or r.cut or r.guest or r.daily or r.mine or r.protected for r in rows) or plans.of(
                [r.device.key for r in rows]):  # fmt: skip
            return self.problem.say(text("forget_not_now", name=name))
        if not self._ask("ask_forget", self.directed(text("ui_forget")), "stop", name=name):
            return None
        keys = [r.device.key for r in rows]
        listed = [key for key in keys if self.home.lets_in(key)]
        out = listed and self._ask("ask_forget_wifi", self.directed(text("ui_wifi_off")), "stop", name=name)
        self._remember(lambda: household.forget(keys), send=not out)
        return self._run(lambda control: control.allow(listed, False) and control.look()) if out else None

    def wifi(self):
        """On or off the list of the router's own Wi-Fi."""
        rows = self.rows
        keys, name = [r.device.key for r in rows], self._called(rows)
        on = not all(self.home.lets_in(key) for key in keys)
        if not on and rows[0].guarded:
            return self.problem.say(text("wifi_guarded", name=rows[0].name))
        question, yes, color = ("ask_wifi_on", "ui_wifi", "main") if on else ("ask_wifi_off", "ui_wifi_off", "stop")
        if not self._ask(question, self.directed(text(yes)), color, name=name):
            return None
        return self._run(lambda control: control.allow(keys, on))

    def _sure(self, key, length, color, **params):
        """The last question always repeats the end that was chosen. A red one is for the whole
        home, and its button must be held."""
        yes = self.directed(text("ui_yes_cut"))
        if color == "stop":
            params["hold"] = True
        if length is None:
            return self._ask(key + "_open", yes, color, **params)
        if length > Control.MAX_CUT:
            key = "ask_cut_long"  # the router alone does not know the end yet
        return self._ask(key if key == "ask_cut_long" else key + "_until", yes, color, time=when(datetime.now() + length), **params)

    def rename(self):
        row = self.row
        box, problem = self.window._dialog("ui_rename")
        entry = self.window._entry(box, row.name, width=30, justify=self.window.start)
        self.window._grid(box, 0, text("device_name"), entry, text("device_name_note"))
        problem.grid(row=1, column=0, columnspan=2)

        def save(_=None):
            name = entry.get()
            box.destroy()
            self._remember(lambda: household.rename(row.mates, name), send=True)

        entry.bind("<Return>", save)
        self.window._dialog_buttons(box, 2, save)
        self.window._place(box)
        entry.focus_set()
        entry.select_range(0, "end")
        self.window.root.wait_window(box)
        self._take_over()

    def link_or_part(self):
        """Another address of the same person: from the list, or typed when it is not there yet."""
        row, w = self.row, self.window
        if len(row.mates) > 1 and len(self.rows) == 1:
            return self._remember(lambda: household.rename([row.device.key], ""), send=True)
        box, problem = w._dialog("ui_link")
        w._label(box, self.directed(row.name), 14, "text", bold=True).pack(anchor=w.anchor)
        note = w._paragraph(box, 560)
        note.say(text("device_link_note"))
        note.pack(anchor=w.anchor, pady=(0, w.px(8)))
        others = [rows for rows in self.home.people if rows[0].mates != row.mates]
        others.sort(key=lambda rows: rows[0].name != row.looks_like)
        columns = [c for c in ("name", "via", "ip", "state") if c in self.wanted]
        middle = tk.Frame(box, bg=self.colors["card"])
        middle.pack(fill="both", expand=True)
        table = ttk.Treeview(middle, columns=columns, displaycolumns=columns[::-1] if is_rtl() else columns,
                             show="headings", height=min(max(len(others), 3), 8), selectmode="browse",
                             style="Devices.Treeview")  # fmt: skip
        for name in columns:
            table.heading(name, text=self.directed(text("column_" + name)), anchor=w.anchor)
            table.column(name, width=self.wanted[name], anchor=w.anchor)
        for rows in others:
            r, one = rows[0], len(rows) == 1
            values = {"name": self.directed(r.name) if one else self._name(r, len(rows)),
                      "via": self._via(r.device) if one else self._links(rows), "ip": r.device.ip or "—",
                      "state": self._person_state(rows)}  # fmt: skip
            table.insert("", "end", iid=r.device.key, values=[values[c] for c in columns])
        bar = ttk.Scrollbar(middle, command=table.yview)
        table.configure(yscrollcommand=bar.set)
        bar.pack(side=w.end, fill="y")
        table.pack(side=w.start, fill="both", expand=True)

        typed = tk.Frame(box, bg=self.colors["card"])
        typed.pack(fill="x", pady=(w.px(12), 0))
        w._label(typed, self.directed(text("link_typed")), 12, "text").pack(side=w.start, padx=w._after(8))
        written = tk.StringVar(box)
        address = w._entry(typed, width=20, justify="center", textvariable=written)
        address.pack(side=w.start)
        problem.pack(anchor=w.anchor)

        def save():
            try:
                chosen = table.selection()
                other = self.home.find(address.get()) if address.get().strip() else chosen[0]
            except AppError as e:
                return problem.say(e)
            box.destroy()
            return self._remember(lambda: self.home.link(row.device.key, other), send=True)

        def ready(_=None):
            able = bool(table.selection() or address.get().strip())
            act.configure(state="normal" if able else "disabled", bg=self.colors["main" if able else "off"])

        last = tk.Frame(box, bg=self.colors["card"])
        last.pack(fill="x", pady=(w.px(12), 0))
        act = self._button(last, text("ui_link_these"), "off", save)
        act.configure(state="disabled")
        act.pack(side=w.start)
        table.bind("<<TreeviewSelect>>", ready)
        written.trace_add("write", lambda *_: ready())  # typed, or pasted with the mouse
        self._button(last, text("ui_cancel"), "plain", box.destroy).pack(side=w.end)
        w._place(box)
        w.root.wait_window(box)
        return self._take_over()

    def protect(self):
        row = self.row
        on = not self._any_protected(row)
        self._remember(lambda: household.protect(row.mates, on))

    def hub(self):
        """An access point only connects others, so what goes through there is not its own."""
        keys, on = [r.device.key for r in self.rows], not all(r.hub for r in self.rows)
        self._remember(lambda: household.mark_hub(keys, on))

    def greet(self):
        self._remember(household.greet)
        self.window._show_idle()

    def _any_protected(self, row):
        return any(self.home.row(key).protected for key in row.mates)

    def _remember(self, change, send=False):
        """These are kept on this computer and shown at once. A name goes to the router as well."""
        try:
            change()
            self._show(self.home.with_book(household.book()))
        except (AppError, OSError) as e:
            return self.problem.say(e)
        return self._refresh_later() if send else None

    # --- the whole home ----------------------------------------------------------------

    def others(self):
        if self.home.cut and not self.home.all_cut:
            return self._run(lambda control: control.restore_others())
        length = self._ask_length(text("ui_cut_others"))
        if length is GIVEN_UP or not self._sure("ask_cut_these", length, "stop", **self._these()):
            return None
        if not self._guests_may_end(self.home.others):
            return None
        return self._run(lambda control: control.cut_others(length))

    def _guests_may_end(self, rows):
        guests = sum(bool(r.guest) for r in rows)
        return not guests or self._ask("ask_cut_guests", self.directed(text("ui_go_on")), "stop", count=guests)

    def _these(self):
        """The filter may hide some of the devices that this is about."""
        others = self.home.others
        return {"count": len(others), "away": sum(not r.device.active for r in others)}

    def everyone(self):
        if self.home.all_cut:
            return self._run(lambda control: control.restore_others())
        length = self._ask_length(text("ui_cut_line"))
        if length is GIVEN_UP or not self._sure("ask_cut_line", length, "stop"):
            return None
        if not self._guests_may_end(self.home.rows):
            return None
        return self._run(lambda control: control.cut_all(length))

    def restore_all(self):
        self._run(lambda control: control.restore_all())

    def wifi_mode(self):
        """Let everybody with the password in, for a guest whose address is not known yet, or go
        back to the devices on the list."""
        home = self.home
        if not home.wifi_off:
            length = self._ask_length(text("ui_wifi_open"), wifi=True)
            if length is GIVEN_UP:
                return None
            yes = self.directed(text("ui_yes_open"))
            if length is None:
                agreed = self._ask("ask_wifi_open_open", yes, "stop")
            else:
                agreed = self._ask("ask_wifi_open_until", yes, "stop", time=when(datetime.now() + length))
            return self._run(lambda control: control.open_wifi(length)) if agreed else None
        if locked := [r.name for r in home.shut_out if r.guarded]:
            return self.problem.say(text("wifi_lockout", name=", ".join(dict.fromkeys(locked))))
        yes = self.directed(text("ui_wifi_only"))
        out = ", ".join(dict.fromkeys(r.name for r in home.shut_out))
        if not (self._ask("ask_wifi_only_out", yes, names=out) if out else self._ask("ask_wifi_only", yes)):
            return None
        return self._run(lambda control: control.close_wifi())

    # --- how long ----------------------------------------------------------------------

    def _ask_length(self, title, guest=False, wifi=False, starts=False):
        """A timedelta, None for "until I bring it back", or GIVEN_UP. A guest always has an end.
        With `starts` it is asked when to begin too: (time until then or None, length)."""
        w, most = self.window, Control.LONGEST if starts else Control.MAX_CUT
        box, problem = w._dialog("ui_how_long_guest" if guest else "ui_how_long_wifi" if wifi else "ui_how_long", "bad")
        answer = [GIVEN_UP]

        def choose(length):
            if not starts:
                answer[0] = length
                return box.destroy()
            try:
                later = begin.later()
            except ValueError:
                return problem.say(text("later_wrong", days=Control.MAX_CUT.days))
            if later and (length is None or length > Control.MAX_CUT):
                return problem.say(text("later_length", days=Control.MAX_CUT.days))
            answer[0] = later, length
            return box.destroy()

        w._label(box, self.directed(title), 14, "text", bold=True).pack(anchor=w.anchor)
        if starts:
            begin = gui_plans.Begin(self, box, LATER)
            w._label(box, self.directed(text("ui_how_long")), 12, "text").pack(anchor=w.anchor, pady=(w.px(12), 0))
        quick = tk.Frame(box, bg=self.colors["card"])
        quick.pack(fill="x", pady=(w.px(4 if starts else 10), 0))
        for index, (unit, number) in enumerate(PRESETS + LONG if starts else PRESETS):
            button = self._button(quick, text(f"length_{unit}_{number}"), "plain",
                               lambda u=unit, n=number: choose(timedelta(**{u: n})))  # fmt: skip
            if starts:
                button.configure(pady=w.px(3))  # there are more of them
            w._cell(button, index // 4, index % 4, 4, pady=(w.px(4 if starts else 6), 0))
        own = tk.Frame(box, bg=self.colors["card"])
        own.pack(anchor=w.anchor, pady=(w.px(8 if starts else 14), 0))
        fields = {}
        for unit in UNITS:
            w._label(own, self.directed(text("unit_" + unit)), 12, "text").pack(side=w.start, padx=w._after(6))
            fields[unit] = w._entry(own, "0", width=4, justify="center")
            fields[unit].pack(side=w.start, padx=w._after(14))
        problem.pack(anchor=w.anchor)

        def use(_=None):
            try:
                length = timedelta(**{unit: int(field.get().strip() or 0) for unit, field in fields.items()})
                if not timedelta(minutes=1) <= length <= most:
                    raise ValueError
            except (ValueError, OverflowError):
                return problem.say(text("cut_length_long" if starts else "cut_length", days=most.days))
            return choose(length)

        for field in fields.values():
            field.bind("<Return>", use)
            field.bind("<FocusIn>", lambda e: e.widget.select_range(0, "end"))
        self._button(own, text("ui_use_length"), "plain", use).pack(side=w.start)
        last = tk.Frame(box, bg=self.colors["card"])
        last.pack(fill="x", pady=(w.px(16), 0))
        if not guest:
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
