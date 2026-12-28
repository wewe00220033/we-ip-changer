"""The dialog for cuts around the prayers, and the small window that announces one.

`PrayerDialog` shows every plan with what it does and when it is next. Like an alarm, one can be
left out once, for a day, for some days or for good. `ask_plan` is where a plan is made: who, one
of the usual ways or each prayer by itself, and below it the cuts of today and tomorrow.
"""

import json
import sys
import tkinter as tk
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog

from we_ip_changer import household, paths, prayer_plans, prayers
from we_ip_changer.control import ALL, OTHERS, Control
from we_ip_changer.daily import clock_text
from we_ip_changer.errors import AppError
from we_ip_changer.gui_home import WIDTH, _wait, minute_of, week_switches
from we_ip_changer.gui_plans import _heading, _scrolled, _starts_alone
from we_ip_changer.i18n import is_rtl, listed, set_language, text
from we_ip_changer.prayer_plans import AFTER, CLOCK, FRIDAY, LENGTH, NOTICES, WHOLE_DAY, Plan, Slot
from we_ip_changer.prayers import CITIES, METHODS, NAMES, PRAYERS, SUMMER, Place
from we_ip_changer.wording import cut_names, prayer_rules, prayer_state, prayer_when, prayer_who, slot_name, with_name

MORE = 10  # minutes that one button adds
BY_HAND = 15, 30, 45, 60  # minutes
HOLIDAYS = 1, 3, 7, 30  # days
WIDE = 700  # of the words
USUAL_SLOTS = (*(Slot(name, anchor=name) for name in PRAYERS), Slot(FRIDAY, on=False))
TARAWEEH = Slot("taraweeh", anchor="isha", before=-15, minutes=90)
EXTRA = TARAWEEH, Slot("qiyam", anchor="fajr", before=60), Slot("duha", anchor="sunrise", before=-20, minutes=30), Slot("other", anchor=CLOCK, clock=20 * 60, before=0)


def _all(**same):
    return tuple(replace(slot, on=slot.id != FRIDAY, **same) for slot in USUAL_SLOTS)


def _friday():
    return tuple(replace(slot, on=slot.id == FRIDAY, **({"before": 30, "end": AFTER, "minutes": 60} if slot.id == FRIDAY else {})) for slot in USUAL_SLOTS)


def _ramadan():
    """For a month, because this program does not know the Islamic calendar."""
    last = str(date.today() + timedelta(days=30))
    usual = [replace(slot, on=slot.id == "maghrib", before=5, end=AFTER, minutes=30, last=last) for slot in USUAL_SLOTS]
    return *usual, replace(TARAWEEH, name=text("prayer_taraweeh"), last=last)


TEMPLATES = {"long": _all, "short": lambda: _all(before=5, end=AFTER, minutes=25), "friday": _friday, "ramadan": _ramadan}


def choose(dialog, title, note, choices, heading=""):
    """One of `choices`, each (label, colour, value), or None."""
    w, answer = dialog.window, []
    box, _ = w._dialog(title)
    if heading:
        w._label(box, dialog.directed(heading), 14, "text", bold=True).pack(anchor=w.anchor)
    if note:
        about = w._paragraph(box, 480)
        about.say(note)
        about.pack(anchor=w.anchor, pady=(0, w.px(4)))

    def take(value):
        answer.append(value)
        box.destroy()

    for label, color, value in choices:
        dialog._button(box, label, color, lambda value=value: take(value)).pack(fill="x", pady=(w.px(6), 0))
    dialog._button(box, text("ui_cancel"), "plain", box.destroy).pack(anchor=w.anchor, pady=(w.px(14), 0))
    _wait(dialog, box)
    return answer[0] if answer else None


def next_cut(key):
    """When this device is cut for a prayer next, as words, or None."""
    return _coming(prayer_plans.stamp(), int(prayer_plans.clock() // 60)).get(key)


_seen = {}


def _coming(stamp, minute):
    """The list of devices asks this for every row, several times a minute."""
    if _seen.get("for") != (stamp, minute):
        document, now, found = prayer_plans.load() if stamp else prayer_plans.Document(), minute * 60, {}
        for plan in document.plans:
            cut = None if plan.who else prayer_plans.coming(document, plan, now)
            for key in (*plan.keys, *plan.people) if cut else ():
                found[key] = min(found.get(key, cut.start), cut.start)
        _seen.update({"for": (stamp, minute), "found": {key: prayer_when(document, start, now) for key, start in found.items()}})
    return _seen["found"]


class PrayerDialog:
    """Has what the dialogs of `gui_home` and `gui_plans` need, so that they open above it."""

    def __init__(self, devices):
        self.devices = devices
        self.window, self.directed, self.colors = devices.window, devices.directed, devices.colors
        w = self.window
        self.box, self.problem = w._dialog("ui_prayer")
        self.timer = None
        self.words = ""
        self._draw()
        self.timer = self.box.after(20_000, self._tick)
        self.box.bind("<Destroy>", lambda event: event.widget is self.box and self.timer and self.box.after_cancel(self.timer), add="+")
        _wait(devices, self.box)

    # what the other dialogs use
    def _button(self, *args):
        return self.devices._button(*args)

    def _ask(self, *args, **params):
        agreed = self.window._ask(*args, **params)
        self._take_over()
        return agreed

    def _take_over(self):
        if self.window.is_open(self.box):
            self.box.lift()
            self.box.grab_set()
            self.box.focus_set()

    # --- what it shows --------------------------------------------------------------------------

    def _names(self):
        home = self.devices.home
        return {**household.book().names, **({row.device.key: row.name for row in home.rows} if home else {})}

    def _tick(self):
        """Something begins or ends, and the phone may have changed something."""
        self.timer = self.box.after(20_000, self._tick)
        if not self.window.worker:
            self._draw(only_news=True)

    def _draw(self, only_news=False):
        document, now, names = prayer_plans.load(), int(prayer_plans.clock()), self._names()
        states = [list(prayer_state(document, plan, now)) for plan in document.plans]
        shown = repr((document.plans, document.place, document.paused > now, states, self.words))
        if only_news and shown == self.shown:
            return
        self.shown = shown
        w, box, colors = self.window, self.box, self.colors
        for old in box.winfo_children():
            if old is not self.problem and not isinstance(old, tk.Toplevel):
                old.destroy()
        self.problem.pack_forget()
        self.buttons = {}

        def paragraph(parent, words, color="dim", width=WIDE, pady=6):
            about = w._paragraph(parent, width, color)
            about.say(words)
            about.pack(anchor=w.anchor, pady=(w.px(pady), 0))

        day, place = prayer_plans.today(document, now), document.place
        moments, guessed = prayers.times(day, place)
        city = text("city_" + (place.city or "own"))
        w._label(box, self.directed(text("prayer_times_of", place=city)), 14, "text", bold=True).pack(anchor=w.anchor)
        row = tk.Frame(box, bg=box["bg"])
        row.pack(fill="x", pady=(w.px(6), 0))
        following = min((name for name, at in moments.items() if at > now), key=moments.get, default=None)
        for index, name in enumerate(moments):
            cell = tk.Frame(row, bg=colors["main" if name == following else "back"], pady=w.px(5))
            w._cell(cell, 0, index, len(moments))
            w._label(cell, text("prayer_" + name), 11, "text").pack()
            w._label(cell, f"{prayers.wall(moments[name], place):%H:%M}", 13, "text", bold=True).pack()
        paragraph(box, text("prayer_no_adhan"))
        for key, some in ("prayer_guessed", [n for n in NAMES if n in guessed]), ("prayer_missing", [n for n in NAMES if n not in moments]):
            if some:
                paragraph(box, text(key, names=listed(text("prayer_" + name) for name in some)), "warn")
        here, there = f"{datetime.fromtimestamp(now):%H:%M}", f"{prayers.wall(now, place):%H:%M}"
        if here != there:
            paragraph(box, text("prayer_clock", place=city, here=here, there=there), "warn")
        if document.plans:
            paragraph(box, text("prayer_needs_pc"))
            if not _starts_alone():
                paragraph(box, text("plans_autostart"), "bad")
        if document.paused > now:
            paragraph(box, text("prayer_holiday", time=prayer_when(document, document.paused, now)), "bad")
        frame, inside, limit = _scrolled(self, box)
        frame.pack(fill="x")
        for plan, state in zip(document.plans, states, strict=True):
            card = tk.Frame(inside, bg=colors["back"], padx=w.px(10), pady=w.px(8))
            card.pack(fill="x", pady=(w.px(8), 0))
            who = w._paragraph(card, WIDE - 30, "text", 13)
            who.say(prayer_who(plan, names))
            who.pack(anchor=w.anchor)
            paragraph(card, " ".join(prayer_rules(plan)), "dim", WIDE - 30, 2)
            for words, kind in state:
                paragraph(card, words, {"running": "bad", "off": "warn", "next": "text"}[kind], WIDE - 30, 2)
            line = tk.Frame(card, bg=card["bg"])
            line.pack(fill="x", pady=(w.px(6), 0))
            resting = not plan.enabled or plan.paused > now
            actions = [("ui_prayer_release", "main", self.release), ("ui_prayer_more", "plain", self.more)] if any(kind == "running" for _, kind in state) else []
            actions.append(("ui_prayer_on", "main", self.turn_on) if resting else ("ui_prayer_stop", "stop", self.stop))
            actions += [("ui_prayer_edit", "plain", self.edit)] + ([] if actions[0][0] == "ui_prayer_release" else [("ui_prayer_cut_now", "plain", self.cut_now)])
            for key, color, action in actions:
                button = self._button(line, text(key), color, lambda action=action, id=plan.id: action(id))
                button.pack(side=w.start, padx=w._after(8))
                self.buttons[key, plan.id] = button
        if not document.plans:
            paragraph(box, text("prayer_none"), "text", pady=12)
        if self.words:
            paragraph(box, self.words, "good")
        self.problem.width = w.em(WIDE)
        self.problem.pack(anchor=w.anchor)
        last = tk.Frame(box, bg=box["bg"])
        last.pack(fill="x", pady=(w.px(14), 0))
        for key, color, action in (("ui_prayer_new", "main", self.new), ("ui_prayer_place", "plain", self.place),
                                   ("ui_prayer_resume" if document.paused > now else "ui_prayer_pause", "plain", self.pause)):  # fmt: skip
            self.buttons[key] = self._button(last, text(key), color, action)
            self.buttons[key].pack(side=w.start, padx=w._after(8))
        self._button(last, text("ui_close"), "plain", box.destroy).pack(side=w.end)
        limit()
        if box.winfo_viewable():
            w._place(box)

    # --- what it does -----------------------------------------------------------------------------

    def _do(self, action, words=""):
        """`action` changes the file. If that begins or ends a cut now, it is done at once."""
        try:
            action()
            if prayer_plans.load().plans:
                self.devices.watch()
        except (AppError, OSError) as e:
            self.problem.say(e)
            return
        self.words = words
        self.problem.say("")
        if not prayer_plans.pending():
            self.devices._again()
        elif self.window.worker:
            pass  # the watcher sees the change and does it in a moment
        else:
            self._settle()
        self._draw()

    def _settle(self):
        w, news = self.window, []

        def done(home):
            self.words = ""
            if home:
                self.devices._show(home)
                if news and (names := [row.name for row in home.rows if row.resting and not row.cut]):
                    self.words = text("prayer_still_hours", names=listed(names))
            if w.is_open(self.box):
                self.problem.say(" ".join(problems))
                self._draw()

        def failed(problem):
            self.words = ""
            if w.is_open(self.box):
                self.problem.say(problem)
                self._draw()

        problems = []

        def emit(key, **params):
            if key == "prayer_freed":
                news.append(key)
            elif key in ("prayer_problem", "prayer_guarded"):
                problems.append(text(key, **params))

        w.stop_aside.set()
        w.run(lambda service: prayer_plans.settle(Control(service), emit), done, quiet=True, failed=failed)
        self.words = text("ui_working")

    def release(self, id):
        self._do(lambda: prayer_plans.release(prayer_plans.clock(), id))

    def more(self, id):
        self._do(lambda: prayer_plans.more(id, MORE, prayer_plans.clock()))

    def turn_on(self, id):
        self._do(lambda: prayer_plans.alter(id, enabled=True, paused=0))

    def cut_now(self, id):
        choices = [(text("length_" + ("hours_1" if minutes == 60 else f"minutes_{minutes}")), "plain", minutes) for minutes in BY_HAND]
        minutes = choose(self, "ui_prayer_cut_now", prayer_who(prayer_plans.load().plan(id), self._names()), choices, text("prayer_now_title"))
        if minutes:
            self._do(lambda: prayer_plans.begin(id, minutes, prayer_plans.clock()))

    def stop(self, id):
        """Like an alarm: only the next one, only today, for some days, or for good."""
        document, now = prayer_plans.load(), prayer_plans.clock()
        plan, today = document.plan(id), str(prayer_plans.today(document, now))
        coming = prayer_plans.coming_part(document, plan, now)

        def called(key, part):
            return text(key, name=slot_name(part.slot), time=prayer_when(document, part.start, now))

        choices = []
        if coming:
            choices.append((called("prayer_stop_next", coming), "main", lambda: prayer_plans.skip(id, coming.key)))
        parts = prayer_plans.parts(document, plan, now)
        if any(part.key.startswith(today) and part.end > now and not part.skipped for part in parts):
            choices.append((text("prayer_stop_today"), "plain", lambda: prayer_plans.skip(id, f"{today}/{WHOLE_DAY}")))
        back = [part for part in parts if part.skipped and part.start > now]
        if sum(part.key.startswith(today) for part in back) > 1:
            choices.append((text("prayer_back_today"), "plain", lambda: prayer_plans.skip(id, f"{today}/{WHOLE_DAY}", on=False)))
        choices += [(called("prayer_back", part), "plain", lambda part=part: prayer_plans.skip(id, part.key, on=False)) for part in back]
        choices.append((text("prayer_stop_days"), "plain", "days"))
        choices.append((text("prayer_stop_always"), "stop", lambda: prayer_plans.alter(id, enabled=False)))
        choices.append((text("prayer_stop_delete"), "stop", "delete"))
        answer = choose(self, "ui_prayer_stop", text("prayer_stop_note"), choices, text("prayer_stop_title"))
        if answer == "days":
            until = self._days()
            answer = until and (lambda: prayer_plans.alter(id, paused=until))
        elif answer == "delete":
            sure = self._ask("prayer_delete_ask", self.directed(text("prayer_stop_delete")), "stop", name=prayer_who(plan, self._names()))
            answer = sure and (lambda: prayer_plans.remove(id))
        if answer:
            self._do(answer)

    def _days(self):
        """Until when, in seconds since 1970, or None."""
        days = choose(self, "ui_prayer_pause", text("prayer_days_note"), [(text(f"prayer_days_{n}"), "plain", n) for n in HOLIDAYS], text("prayer_days_title"))
        document = prayer_plans.load()
        return days and prayers.at(prayer_plans.today(document, prayer_plans.clock()) + timedelta(days=days), 0, document.place)

    def pause(self):
        until = 0 if prayer_plans.load().paused > prayer_plans.clock() else self._days()
        if until is not None:
            self._do(lambda: prayer_plans.pause(until))

    def new(self):
        rows = self.devices.rows
        whole = len(rows) > 1 and len(rows) == len(rows[0].mates)
        keys = tuple(row.device.key for row in rows if not row.mine)
        self._edit(Plan(_all(), **({"people": keys[:1]} if whole else {"keys": keys})))

    def edit(self, id):
        self._edit(prayer_plans.load().plan(id))

    def _edit(self, old):
        plan = ask_plan(self, old)
        if plan and _agreed(self, plan):
            plan = with_name(plan, self._names(), old)
            mine = [row.device.key for row in self.devices.home.rows if row.mine] if self.devices.home else []

            def save():
                prayer_plans.keep(plan)
                prayer_plans.add_own(mine)

            self._do(save)

    def place(self):
        found = ask_place(self)
        if found:
            self._do(*found)


def _agreed(dialog, plan):
    """Protected devices need two more answers."""
    if not plan.sure:
        return True
    kind, names = "all" if plan.who == ALL else "guarded", ""
    if kind == "guarded":
        meant = _rows_of(dialog, plan)
        names = listed(dict.fromkeys(row.name for row in meant if row.guarded))
    return dialog._ask(f"prayer_sure_{kind}", dialog.directed(text("ui_go_on")), "stop", **({"names": names} if names else {})) and (
        dialog._ask(f"prayer_sure_{kind}_again", dialog.directed(text("ui_go_on")), "stop"))


def _rows_of(dialog, plan):
    home = dialog.devices.home
    rows = home.rows if home else ()
    if plan.who:
        return [row for row in rows if plan.who == ALL or not row.guarded]
    return [row for row in rows if row.device.key in plan.keys or set(row.mates) & {*plan.people}]


# --- making a plan ------------------------------------------------------------------------------------


class Row:
    """One prayer in the editor: a switch and some fields."""

    def __init__(self, editor, slot):
        self.editor, self.slot = editor, slot
        box = editor.box
        self.on = tk.BooleanVar(box, slot.on)
        clock = slot.anchor == CLOCK
        self.before = tk.StringVar(box, clock_text(slot.clock) if clock else str(abs(slot.before)))
        self.side = tk.StringVar(box, editor.sides[slot.before >= 0])
        self.end = tk.StringVar(box, editor.ends[slot.end])
        self.minutes = tk.StringVar(box, str(slot.minutes))

    def read(self):
        """Raises ValueError for what is no number."""
        end = next(end for end, label in self.editor.ends.items() if label == self.end.get())
        minutes, slot = int(self.minutes.get().strip() or 0), replace(self.slot, on=self.on.get(), end=end)
        if slot.anchor == CLOCK:
            return replace(slot, clock=minute_of(self.before.get()), before=0, minutes=minutes)
        before = int(self.before.get().strip() or 0)
        return replace(slot, before=before if self.side.get() == self.editor.sides[True] else -before, minutes=minutes)


class Editor:
    def __init__(self, dialog, plan):
        self.dialog, self.plan, self.answer = dialog, plan, None
        w = self.window = dialog.window
        self.document, self.now = prayer_plans.load(), int(prayer_plans.clock())
        say = dialog.directed
        self.box, _ = w._dialog("ui_prayer_edit" if plan.id else "ui_prayer_new")
        self.sides = {True: say(text("prayer_side_before")), False: say(text("prayer_side_after"))}
        self.ends = {LENGTH: say(text("prayer_end_length")), AFTER: say(text("prayer_end_after"))}
        outer, self.inside, self.limit = _scrolled(dialog, self.box)
        outer.pack(fill="both", expand=True)
        self._who()
        self._ways()
        self.table = tk.Frame(self.inside, bg=self.box["bg"])
        self.rows = []
        self.fill(plan.slots)
        self.preview = tk.Frame(self.box, bg=self.box["bg"])
        self.preview.pack(fill="x", pady=(w.px(8), 0))
        last = tk.Frame(self.box, bg=self.box["bg"])
        last.pack(fill="x", pady=(w.px(12), 0))
        self.act = self.box.act = dialog._button(last, text("ui_save"), "main", self.save)
        self.act.pack(side=w.start, padx=w._after(8))
        self.each = dialog._button(last, text("ui_prayer_each"), "plain", self.expand)
        dialog._button(last, text("ui_cancel"), "plain", self.box.destroy).pack(side=w.end)
        if any(self._times(plan.slots) == self._times(make()) for make in TEMPLATES.values()):
            self.each.pack(side=w.start)
        else:
            self.table.pack(anchor=w.anchor, pady=(w.px(10), 0))
        self.follow()
        self.limit()
        self.box.editor = self
        _wait(dialog, self.box)

    @staticmethod
    def _times(slots):
        return {(s.id, s.before, s.end, s.minutes, s.days, s.anchor) for s in slots if s.on}

    def expand(self):
        self.each.pack_forget()
        self.table.pack(anchor=self.window.anchor, pady=(self.window.px(10), 0))
        self.limit()
        self.window._place(self.box)

    # --- who ---

    def _who(self):
        w, box, plan = self.window, self.inside, self.plan
        w._label(box, self.dialog.directed(text("prayer_who")), 13, "text", bold=True).pack(anchor=w.anchor)
        line = tk.Frame(box, bg=box["bg"])
        line.pack(fill="x", pady=(w.px(4), 0))
        self.who, self.kinds = plan.who, {}
        for index, (kind, key) in enumerate((("", "prayer_who_these"), (OTHERS, "prayer_who_others_short"), (ALL, "prayer_who_all_short"))):
            self.kinds[kind] = self.dialog._button(line, text(key), "plain", lambda kind=kind: self.choose_who(kind))
            w._cell(self.kinds[kind], 0, index, 3)
        self.these, self.chosen = tk.Frame(box, bg=box["bg"]), {}
        home, people = self.dialog.devices.home, {}
        for row in home.rows if home else ():
            people.setdefault(row.mates or (row.device.key,), []).append(row)
        listed_keys, switches = set(), []

        def switch(kind, key, name, on):
            self.chosen[kind, key] = tk.BooleanVar(box, on)
            self.chosen[kind, key].trace_add("write", lambda *_: self.follow())
            switches.append(w._check(self.these, None, self.chosen[kind, key], label=name if len(name) < 34 else name[:33] + "…"))

        order = sorted(people.items(), key=lambda pair: (not any(r.named for r in pair[1]), not any(r.device.active for r in pair[1]), pair[1][0].name.casefold()))
        for mates, rows in order:
            listed_keys |= {*mates, *(row.device.key for row in rows)}
            if len(mates) > 1:
                switch("people", next((key for key in mates if key in plan.people), mates[0]), text("prayer_person", name=rows[0].name), bool({*mates} & {*plan.people}))
            for row in rows:
                link = f" · {self.dialog.devices._via(row.device).strip('—') or row.device.key}" if len(mates) > 1 else ""
                switch("keys", row.device.key, row.name + link, row.device.key in plan.keys)
        names = self.dialog._names()
        for kind in "people", "keys":  # chosen before, and not here now
            for key in getattr(plan, kind):
                if (kind, key) not in self.chosen and (kind == "keys" or key not in listed_keys):
                    switch(kind, key, names.get(key, key), True)
        for index, one in enumerate(switches):
            w._cell(one, index // 2, index % 2, 2)
            one.grid_configure(sticky=w.anchor)
        self.after_who = line

    def choose_who(self, kind):
        self.who = kind
        self.follow()
        self.limit()

    # --- when ---

    def _ways(self):
        w, box = self.window, self.inside
        w._label(box, self.dialog.directed(text("prayer_when")), 13, "text", bold=True).pack(anchor=w.anchor, pady=(w.px(12), 0))
        grid = tk.Frame(box, bg=box["bg"])
        grid.pack(fill="x")
        self.ways = {}
        for index, name in enumerate(TEMPLATES):
            self.ways[name] = self.dialog._button(grid, text("prayer_template_" + name), "plain", lambda name=name: self.use(name))
            w._cell(self.ways[name], index // 2, index % 2, 2, pady=(w.px(6), 0))

    def use(self, name):
        self.fill(TEMPLATES[name]())
        self.follow()
        self.limit()
        self.window._place(self.box)

    def fill(self, slots):
        """The usual prayers are always there, and then those that the user has added."""
        there = {slot.id: slot for slot in slots}
        usual = [there.get(slot.id, replace(slot, on=False)) for slot in USUAL_SLOTS]
        self.rows = [Row(self, slot) for slot in (*usual, *(slot for slot in slots if slot.id not in {u.id for u in usual}))]
        for row in self.rows:
            for value in row.on, row.before, row.side, row.end, row.minutes:
                value.trace_add("write", lambda *_: self.follow())
        self.draw_table()

    def draw_table(self):
        w, dialog, table = self.window, self.dialog, self.table
        for old in table.winfo_children():
            old.destroy()

        def put(widget, row, index, sticky=None):
            widget.grid(row=row, column=5 - index if w.anchor == "e" else index, sticky=sticky or w.anchor, padx=w._after(8), pady=(w.px(4), 0))

        for index, key in (2, "prayer_begins"), (3, "prayer_ends"):
            put(w._label(table, dialog.directed(text(key)), 11, "dim"), 0, index)
        moments = prayer_plans.times(prayer_plans.today(self.document, self.now), self.document.place)
        for number, row in enumerate(self.rows, 1):
            slot = row.slot
            put(w._check(table, None, row.on, label=slot_name(slot)), number, 0)
            at = moments.get(slot.anchor)
            put(w._label(table, f"{prayers.wall(at, self.document.place):%H:%M}" if at else "", 12, "dim"), number, 1)
            begin, end = tk.Frame(table, bg=table["bg"]), tk.Frame(table, bg=table["bg"])
            w._entry(begin, "", width=6 if slot.anchor == CLOCK else 4, justify="center", textvariable=row.before).pack(side=w.start, padx=w._after(4))
            if slot.anchor != CLOCK:
                w._menu(begin, row.side, list(self.sides.values())).pack(side=w.start)
                w._menu(end, row.end, list(self.ends.values())).pack(side=w.start, padx=w._after(4))
            w._entry(end, "", width=4, justify="center", textvariable=row.minutes).pack(side=w.start)
            put(begin, number, 2)
            put(end, number, 3)
            if slot.id != FRIDAY:
                put(dialog._button(table, text("ui_prayer_days"), "plain", lambda row=row: self.days(row)), number, 4)
        add = dialog._button(table, text("ui_prayer_add"), "plain", self.add)
        add.grid(row=len(self.rows) + 1, column=0, columnspan=6, sticky=w.anchor, pady=(w.px(8), 0))
        if len(self.rows) >= prayer_plans.MOST_SLOTS:
            add.configure(state="disabled", bg=dialog.colors["off"])

    def days(self, row):
        slot = ask_days(self._above(), row.slot)
        if slot is None:
            return
        at = self.rows.index(row)
        self.rows.pop(at)
        if slot:
            new = Row(self, slot)
            for name in ("on", "side", "end", "minutes") + (("before",) if (slot.anchor == CLOCK) == (row.slot.anchor == CLOCK) else ()):
                getattr(new, name).set(getattr(row, name).get())
            for value in new.on, new.before, new.side, new.end, new.minutes:
                value.trace_add("write", lambda *_: self.follow())
            self.rows.insert(at, new)
        self.draw_table()
        self.follow()
        self.limit()

    def add(self):
        found = choose(self._above(), "ui_prayer_add", "", [(text("prayer_" + slot.id), "plain", slot) for slot in EXTRA])
        if found:
            name = "" if found.id == "other" else text("prayer_" + found.id)
            try:
                slots = [row.read() for row in self.rows]
            except ValueError:
                return
            self.fill((*slots, replace(found, id="x" + prayer_plans.new_id(), name=name)))
            self.follow()
            self.limit()
            self.window._place(self.box)

    def _above(self):
        """For a dialog above this one."""
        return _Above(self.dialog, self.box)

    # --- the result ---

    def read(self):
        try:
            slots = tuple(row.read() for row in self.rows)
        except ValueError:
            raise AppError("plan_number") from None
        picked = {kind: () if self.who else tuple(key for (one, key), on in self.chosen.items() if one == kind and on.get()) for kind in ("keys", "people")}
        plan = replace(self.plan, slots=slots, who=self.who, **picked)
        sure = self.who == ALL or not self.who and any(row.guarded for row in _rows_of(self.dialog, plan))
        prayer_plans.check(plan)
        return replace(plan, sure=sure)

    def _says(self, plan):
        document, place = self.document, self.document.place
        id = plan.id or "new"
        trial = replace(plan, id=id, enabled=True, paused=0)
        document = replace(document, marks={}, paused=0)
        found, today = prayer_plans.cuts(document, trial, self.now, 1), prayer_plans.today(document, self.now)
        yield " ".join(prayer_rules(plan)), "text"
        for key, day in ("prayer_preview_today", today), ("prayer_preview_tomorrow", today + timedelta(days=1)):
            some = [text("prayer_preview_one", names=cut_names(cut), start=f"{prayers.wall(cut.start, place):%H:%M}", end=f"{prayers.wall(cut.end, place):%H:%M}")
                    for cut in found if prayers.wall(cut.start, place).date() == day or day == today and cut.start <= self.now]  # fmt: skip
            yield text(key, times=listed(some) if some else text("prayer_preview_none")), "dim"
        if any(cut.start <= self.now for cut in found) and plan.enabled:
            yield text("prayer_starts_now"), "warn"
        if plan.who:
            yield text(f"prayer_{plan.who}_note"), "bad" if plan.who == ALL else "dim"
        rows = _rows_of(self.dialog, plan)
        if with_hours := [row.name for row in rows if row.daily]:
            yield text("prayer_hours_note", names=listed(dict.fromkeys(with_hours))), "dim"
        if not plan.who and any(row.device.made_up_mac for row in rows):
            yield text("device_made_up_note"), "warn"

    def follow(self):
        if not hasattr(self, "act"):
            return
        w, colors = self.window, self.dialog.colors
        for kind, button in self.kinds.items():
            button.configure(bg=colors["main" if kind == self.who else "plain"])
        if self.who:
            self.these.pack_forget()
        else:
            self.these.pack(fill="x", pady=(w.px(6), 0), after=self.after_who)
        for old in self.preview.winfo_children():
            old.destroy()
        try:
            lines, good = list(self._says(self.read())), True
        except AppError as e:
            lines, good = [(str(e), "bad")], False
        for words, color in lines:
            about = w._paragraph(self.preview, WIDE, color)
            about.say(words)
            about.pack(anchor=w.anchor)
        self.act.configure(state="normal" if good else "disabled", bg=colors["main" if good else "off"])

    def save(self):
        self.answer = self.read()
        self.box.destroy()


class _Above:
    """The same helpers for a dialog that opens above `box`."""

    def __init__(self, dialog, box):
        self.dialog, self.box = dialog, box

    def __getattr__(self, name):
        return getattr(self.dialog, name)

    def _take_over(self):
        PrayerDialog._take_over(self)


def ask_plan(dialog, plan):
    """The changed `Plan`, or None."""
    return Editor(dialog, plan).answer


def ask_days(dialog, slot):
    """On which days, and until when. An own one can have another name and another prayer. Returns
    the `Slot`, False to take it away, or None."""
    w, say, answer = dialog.window, dialog.directed, [None]
    box, _ = w._dialog("ui_prayer_days")
    paragraph = _heading(dialog, box, slot_name(slot))
    own, grid = slot.id not in (*PRAYERS, FRIDAY), tk.Frame(box, bg=box["bg"])
    grid.pack(anchor=w.anchor, pady=(w.px(8), 0))
    name, last = tk.StringVar(box, slot.name), tk.StringVar(box, slot.last)
    ties = {say(text("prayer_clock_name")): CLOCK} | {say(text("prayer_" + one)): one for one in NAMES}
    tied = tk.StringVar(box, next(label for label, one in ties.items() if one == slot.anchor))
    if own:
        w._grid(grid, 0, say(text("prayer_name")), w._entry(grid, "", width=24, justify=w.start, textvariable=name))
        w._grid(grid, 1, say(text("prayer_tied")), w._menu(grid, tied, list(ties)))
    w._grid(grid, 2, say(text("prayer_last_day")), w._entry(grid, "", width=12, justify="center", textvariable=last))
    days = week_switches(dialog, box, slot.days)
    problem = paragraph("", "bad")

    def save():
        written = last.get().strip()
        try:
            until = written and str(date.fromisoformat(written))
        except ValueError:
            return problem.say(text("prayer_date_wrong"))
        if not any(day.get() for day in days):
            return problem.say(text("daily_no_day"))
        answer[0] = replace(slot, days=tuple(day.get() for day in days), last=until, name=name.get().strip()[:prayer_plans.MOST_NAME], anchor=ties[tied.get()])
        return box.destroy()

    def remove():
        answer[0] = False
        box.destroy()

    row = tk.Frame(box, bg=box["bg"])
    row.pack(fill="x", pady=(w.px(14), 0))
    dialog._button(row, text("ui_save"), "main", save).pack(side=w.start, padx=w._after(8))
    if own:
        dialog._button(row, text("prayer_stop_delete"), "stop", remove).pack(side=w.start)
    dialog._button(row, text("ui_cancel"), "plain", box.destroy).pack(side=w.end)
    box.fields, box.days, box.act = {"name": name, "last": last, "tied": tied}, days, save
    _wait(dialog, box)
    return answer[0]


def ask_place(dialog):
    """Where, how, and how the user's mosque differs. Returns (what to do, what to say), or None."""
    w, say, answer = dialog.window, dialog.directed, []
    document = prayer_plans.load()
    place = document.place
    box, _ = w._dialog("ui_prayer_place")
    grid = tk.Frame(box, bg=box["bg"])
    grid.pack(fill="x")
    menus, own = {}, []

    def menu(row, key, options, now):
        names = {say(text(label)): value for value, label in options}
        menus[key] = names, tk.StringVar(box, next(label for label, value in names.items() if value == now))
        w._grid(grid, row, say(text("prayer_" + key)), w._menu(grid, menus[key][1], list(names)))

    menu(0, "city", [(city, "city_" + city) for city in CITIES] + [("", "city_own")], place.city)
    point = CITIES.get(place.city, (place.lat, place.lon))  # to begin with when another one is chosen
    lat, lon = (tk.StringVar(box, str(number)) for number in point)
    for row, key, value in (1, "prayer_lat", lat), (2, "prayer_lon", lon):
        w._grid(grid, row, say(text(key)), w._entry(grid, "", width=10, justify="center", textvariable=value))
        own += grid.grid_slaves(row=row)
    menu(3, "method", [(name, "method_" + name) for name in METHODS], place.method)
    menu(4, "school", [(1, "prayer_school_1"), (2, "prayer_school_2")], place.asr)
    menu(5, "summer", [(name, "prayer_summer_" + name) for name in SUMMER], place.summer)
    menu(6, "notice", [(minutes, f"prayer_notice_{minutes}") for minutes in NOTICES], document.notice if document.notice in NOTICES else 2)
    ramadan = tk.BooleanVar(box, place.ramadan)
    later = w._check(box, "prayer_ramadan", ramadan)
    title = w._label(box, say(text("prayer_adjust")), 12, "text")
    title.pack(anchor=w.anchor, pady=(w.px(10), 0))
    line = tk.Frame(box, bg=box["bg"])
    line.pack(fill="x", pady=(w.px(4), 0))
    adjust, shown = [], []
    for index, name in enumerate(PRAYERS):
        cell = tk.Frame(line, bg=box["bg"])
        w._cell(cell, 0, index, len(PRAYERS))
        w._label(cell, text("prayer_" + name), 12, "text").pack()
        adjust.append(tk.StringVar(box, str(place.adjust[index])))
        w._entry(cell, "", width=5, justify="center", textvariable=adjust[-1]).pack()
        shown.append(w._label(cell, "", 13, "text", bold=True))
        shown[-1].pack()
    problem = w._paragraph(box, WIDTH, "bad")
    problem.pack(anchor=w.anchor)

    def chosen(key):
        names, value = menus[key]
        return names[value.get()]

    def read():
        city, numbers = chosen("city"), [int(value.get().strip() or 0) for value in adjust]
        point = (float(lat.get()), float(lon.get())) if not city else (0, 0)
        if any(abs(n) > prayers.MOST_ADJUST for n in numbers) or not (abs(point[0]) <= 90 and abs(point[1]) <= 180):
            raise ValueError
        return Place(city, *point, chosen("method"), chosen("school"), ramadan.get(), chosen("summer"), tuple(numbers))

    def follow(*_):
        for widget in own:
            widget.grid() if not chosen("city") else widget.grid_remove()
        if chosen("method") == "makkah":
            later.pack(anchor=w.anchor, before=title, pady=(w.px(6), 0))
        else:
            later.pack_forget()
        try:
            new, good = read(), True
        except ValueError:
            new, good = None, False
        moments = prayers.times(prayers.wall(prayer_plans.clock(), new).date(), new)[0] if good else {}
        for name, label in zip(PRAYERS, shown, strict=True):
            label.configure(text=f"{prayers.wall(moments[name], new):%H:%M}" if name in moments else "–")
        problem.say("" if good else text("prayer_place_wrong"))
        act.configure(state="normal" if good else "disabled", bg=dialog.colors["main" if good else "off"])

    def done(action, words=""):
        answer.append((action, words))
        box.destroy()

    def save():
        new, notice = read(), chosen("notice")
        done(lambda: prayer_plans.set_place(new, notice))

    def give():
        name = filedialog.asksaveasfilename(parent=box, defaultextension=".json", initialfile="prayer-plans.json", filetypes=[("JSON", "*.json")])
        if name:
            saved = json.dumps(prayer_plans.write(prayer_plans.load()), ensure_ascii=False, indent=1)
            done(lambda: paths.write_atomic(Path(name), saved.encode()), text("prayer_exported"))

    def take():
        name = filedialog.askopenfilename(parent=box, filetypes=[("JSON", "*.json")])
        if name:
            done(lambda: take_file(name), text("prayer_imported"))

    last = tk.Frame(box, bg=box["bg"])
    last.pack(fill="x", pady=(w.px(14), 0))
    act = dialog._button(last, text("ui_save"), "main", save)
    act.pack(side=w.start, padx=w._after(8))
    for key, action in ("ui_prayer_export", give), ("ui_prayer_import", take):
        dialog._button(last, text(key), "plain", action).pack(side=w.start, padx=w._after(8))
    dialog._button(last, text("ui_cancel"), "plain", box.destroy).pack(side=w.end)
    for value in (lat, lon, ramadan, *adjust, *(value for _, value in menus.values())):
        value.trace_add("write", follow)
    box.menus, box.fields, box.act = menus, {"lat": lat, "lon": lon, "adjust": adjust, "ramadan": ramadan}, act
    follow()
    _wait(dialog, box)
    return answer[0] if answer else None


def take_file(name):
    """The plans of a file that was saved here or by the app."""
    try:
        saved = Path(name).read_bytes()
        saved = json.loads(saved) if len(saved) < 2_000_000 else None
    except ValueError:
        saved = None
    prayer_plans.take(saved)


# --- the announcement ----------------------------------------------------------------------------------------


class Notice:
    """In a corner, above the other windows but without the keyboard, until the cut has begun."""

    def __init__(self, root, keys, colors):
        self.root, self.keys = root, []
        document, now = prayer_plans.load(), int(prayer_plans.clock())
        lines, self.until = [], 0
        for key in keys:
            id, _, part = key.partition("/")
            plan = document.plan(id)
            cut = plan and prayer_plans.coming(document, plan, now)
            if cut and cut.parts[0].key == part:
                self.keys.append((id, part))
                self.until = max(self.until, cut.start)
                shown = {"names": cut_names(cut), "time": prayer_when(document, cut.end, now), "who": prayer_who(plan, household.book().names)}
                lines.append((prayer_when(document, cut.start, now), text("prayer_soon_note", **shown)))
        if not lines:
            return root.destroy()
        from we_ip_changer import gui  # which imports the dialogs, this module among them

        size = max(root.winfo_fpixels("1i") / 96, 1)
        font = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
        root.title(text("app_title"))
        root.configure(bg=colors["card"], padx=int(16 * size), pady=int(12 * size), highlightthickness=1, highlightbackground=colors["title"])
        side, anchor = ("right", "e") if is_rtl() else ("left", "w")
        tk.Label(root, text=gui.directed(text("prayer_soon_title", time=lines[0][0])), bg=colors["card"], fg=colors["text"], font=(font, 13, "bold")).pack(anchor=anchor)
        for _, words in lines:
            about = gui.Paragraph(root, int(360 * size), (font, 11), side, "text")
            about.say(words)
            about.pack(anchor=anchor, pady=(int(4 * size), 0))
        row = tk.Frame(root, bg=colors["card"])
        row.pack(fill="x", pady=(int(10 * size), 0))
        self.buttons = {}
        for key, color, action in ("ui_ok_notice", "main", root.destroy), ("ui_prayer_skip", "plain", self.skip):
            self.buttons[key] = tk.Button(row, text=gui.directed(text(key)), bg=colors[color], fg="white", relief="flat", bd=0, command=action,
                                          padx=int(12 * size), pady=int(5 * size), font=(font, 11, "bold"), cursor="hand2")  # fmt: skip
            self.buttons[key].pack(side=side, padx=(0, int(8 * size)) if side == "left" else (int(8 * size), 0))
        root.resizable(False, False)
        gui._dress(root)
        root.attributes("-topmost", True)
        root.update_idletasks()
        x, y = root.winfo_screenwidth() - root.winfo_reqwidth(), root.winfo_screenheight() - root.winfo_reqheight()
        root.geometry(f"+{max(x - int(24 * size), 0)}+{max(y - int(90 * size), 0)}")
        root.after(max(int(self.until - now), 1) * 1000, root.destroy)
        return None

    def skip(self):
        """The watcher sees the change before the cut begins."""
        for id, part in self.keys:
            prayer_plans.skip(id, part)
        self.root.destroy()


def announce(keys):
    from we_ip_changer import config, gui

    try:
        settings = config.load()
        set_language(settings.window_language)
    except AppError:
        pass
    root = gui.new_root()
    Notice(root, keys, gui.COLORS)
    root.mainloop()
    return 0
