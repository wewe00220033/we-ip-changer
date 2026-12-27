"""Dialogs for cuts that the watcher begins: later, in several periods of the day, or repeated."""

import tkinter as tk
from datetime import datetime, timedelta
from tkinter import ttk

from we_ip_changer import autostart, measures, plans
from we_ip_changer.daily import EVERY_DAY, clock_text
from we_ip_changer.errors import AppError
from we_ip_changer.gui_home import WIDTH, _wait, minute_of, span, week_order, week_switches
from we_ip_changer.i18n import listed, text, when

LENGTHS, GAPS = (1, 5, 10, 15, 60, 120), (5, 10, 20, 30, 60)  # minutes
TIMES = 1, 2, 3, 4, 6, 8
SHOWN_PERIODS = 4  # in two columns


def whole_minute(moment):
    """The next one, unless it is one already."""
    whole = moment.replace(second=0, microsecond=0)
    return whole if whole == moment else whole + timedelta(minutes=1)


def next_of(row):
    """When the next planned cut of this device begins, or None."""
    now = datetime.now().timestamp()
    coming = [window[0] for plan in plans.of([row.device.key]) if (window := plan.coming(now))]
    return min((start for start in coming if start > now), default=None)


def length_text(minutes):
    """5 minutes or 2 hours, and 1h 25m for what has no name."""
    for size in (60, 1):
        if minutes % size == 0 and (size == 1 and minutes < 60 or size == 60 and 0 < minutes < 24 * 60):
            return span(minutes * 60)
    return measures.lasting(minutes * 60)


def describe(plan, now):
    """One plan as a sentence."""
    if plan.kind == plans.ONCE:
        begin = datetime.fromtimestamp(plan.at)
        return text("plan_once", start=when(begin), time=when(begin + timedelta(minutes=plan.length)))
    if plan.kind == plans.HOURS:
        times = listed(text("daily_times", start=clock_text(start), end=clock_text(end)) for start, end in sorted(plan.periods))
        if plan.days == EVERY_DAY:
            return text("plan_hours", times=times)
        return text("plan_hours_some", times=times, days=listed(text(f"day_{day}") for day in week_order() if plan.days[day]))
    key = f"plan_repeat_{plan.per}" + ("" if plan.again else "_once")
    said = text(key, times=plan.times, length=length_text(plan.length))
    return said + " " + text("plan_random" if plan.random else "plan_regular", gap=length_text(plan.gap))


class Begin:
    """Now or later, at the top of the question how long a cut should be."""

    def __init__(self, dialog, box, choices):
        w = self.window = dialog.window
        self.dialog, self.minutes, self.fields = dialog, 0, {}
        head = tk.Frame(box, bg=box["bg"])
        head.pack(fill="x", pady=(w.px(8), 0))
        w._label(head, dialog.directed(text("later_title")), 12, "text").pack(side=w.start, padx=w._after(20), pady=w.px(4))
        row = tk.Frame(box, bg=box["bg"])
        row.pack(fill="x", pady=(w.px(4), 0))
        self.buttons = {}
        for index, minutes in enumerate((*choices, None)):
            label = text("later_other" if minutes is None else f"later_{minutes}")
            self.buttons[minutes] = dialog._button(row, label, "plain", lambda minutes=minutes: self.choose(minutes))
            w._cell(self.buttons[minutes], 0, index, len(choices) + 1)
        self.own = tk.Frame(head, bg=box["bg"])
        for unit in ("hours", "minutes"):
            w._label(self.own, dialog.directed(text("unit_" + unit)), 12, "text").pack(side=w.start, padx=w._after(6))
            field = self.fields[unit] = w._entry(self.own, "0", width=4, justify="center")
            field.pack(side=w.start, padx=w._after(14))
            field.bind("<FocusIn>", lambda e: e.widget.select_range(0, "end"))
        self.note = w._paragraph(box, 580, "warn")
        self.after = row
        self.choose(0)

    def choose(self, minutes):
        w, self.minutes = self.window, minutes
        for value, button in self.buttons.items():
            button.configure(bg=self.dialog.colors["main" if value == minutes else "plain"])
        self.own.pack_forget()
        if minutes is None:
            self.own.pack(side=w.start)
            self.fields["minutes"].focus_set()
        self.note.pack_forget()
        self.note.say(text("later_now_note" if minutes == 0 else "later_note"))
        self.note.configure(fg=self.dialog.colors["dim" if minutes == 0 else "warn"])
        self.note.pack(anchor=w.anchor, pady=(w.px(6), 0), after=self.after)

    def later(self):
        """None for now, otherwise the time until then. Raises ValueError for what cannot be."""
        if self.minutes is not None:
            return timedelta(minutes=self.minutes) or None
        try:
            wanted = timedelta(**{unit: int(field.get().strip() or 0) for unit, field in self.fields.items()})
        except OverflowError:
            raise ValueError from None
        if not timedelta(minutes=1) <= wanted <= timedelta(minutes=plans.LONGEST_LATER):
            raise ValueError
        return wanted


def _heading(dialog, box, name):
    w = dialog.window
    w._label(box, dialog.directed(name), 14, "text", bold=True).pack(anchor=w.anchor)

    def paragraph(words, color="dim"):
        about = w._paragraph(box, WIDTH, color)
        about.say(words)
        about.pack(anchor=w.anchor, pady=(w.px(6), 0))
        return about

    return paragraph


def _starts_alone():
    try:
        return autostart.state() in (autostart.ON, autostart.UNSUPPORTED)
    except (AppError, OSError):
        return False


def _scrolled(dialog, box):
    """A frame that scrolls when the screen is too low for all of it: (outer, inner, limit). Call
    `limit` when everything is in its place."""
    w = dialog.window
    outer = tk.Frame(box, bg=box["bg"])
    canvas = tk.Canvas(outer, bg=box["bg"], highlightthickness=0)
    inner, bar = tk.Frame(canvas, bg=box["bg"]), ttk.Scrollbar(outer, command=canvas.yview)
    place = canvas.create_window(0, 0, window=inner, anchor="nw")
    canvas.configure(yscrollcommand=bar.set)
    canvas.pack(side=w.start, fill="both", expand=True)
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(place, width=event.width))

    def turn(event):
        canvas.yview_scroll(-1 if event.delta > 0 or event.num == 4 else 1, "units")

    def limit():
        inner.update_idletasks()
        width, height = inner.winfo_reqwidth(), inner.winfo_reqheight()
        canvas.configure(width=width, height=height, scrollregion=(0, 0, width, height))
        box.update_idletasks()
        over = box.winfo_reqheight() - w.space[1]
        if over > 0 and outer.winfo_manager():
            bar.pack(side=w.end, fill="y")
            canvas.configure(height=max(height - over, w.px(60)))
            for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                box.bind(event, turn)

    return outer, inner, limit


def show(dialog, rows, name):
    """What is planned for these rows, each with a button that stops it at once, and two for more."""
    w = dialog.window
    box, _ = w._dialog("ui_plans")
    paragraph = _heading(dialog, box, name)
    paragraph(text("plans_note"), "warn")
    if not _starts_alone():
        paragraph(text("plans_autostart"), "bad")
    now, answer = datetime.now().timestamp(), []

    def choose(action):
        answer.append(action)
        box.destroy()

    there = plans.of([row.device.key for row in rows])
    box.stops, (frame, inside, limit) = [], _scrolled(dialog, box)
    for plan in there:
        line = tk.Frame(inside, bg=dialog.colors["back"], padx=w.px(10), pady=w.px(8))
        line.pack(fill="x", pady=(w.px(8), 0))
        stop = dialog._button(line, text("ui_stop_plan"), "stop", lambda plan=plan: choose(lambda: dialog.stop_plan(plan)))
        stop.pack(side=w.end)
        about = w._paragraph(line, WIDTH - 170, "text")
        coming = plan.coming(now)
        about.say(describe(plan, now) + (" " + text("plan_next", time=when(datetime.fromtimestamp(coming[0])))
                                         if coming and coming[0] > now and plan.kind != plans.ONCE else ""))  # fmt: skip
        about.pack(side=w.start)
        box.stops.append(stop)
    if there:
        frame.pack(fill="x")
    else:
        paragraph(text("plans_none"), "text")
    guest, guarded = next((row for row in rows if row.guest), None), rows[0].guarded
    if guest:
        paragraph(text("daily_guest", name=guest.name), "bad")
    elif guarded:
        paragraph(text("repeat_guarded"))
    more = tk.Frame(box, bg=box["bg"])
    more.pack(fill="x", pady=(w.px(14), 0))
    box.more = []
    for index, (key, ask, able) in enumerate((("ui_periods", ask_periods, not guest),
                                              ("ui_repeat", ask_repeat, not guest and not guarded))):  # fmt: skip
        button = dialog._button(more, text(key), "main" if able else "off", lambda ask=ask: choose(lambda: _add(dialog, rows, name, ask)))
        button.configure(state="normal" if able else "disabled")
        w._cell(button, 0, index, 3)
        box.more.append(button)
    w._cell(dialog._button(more, text("ui_close"), "plain", box.destroy), 0, 2, 3)
    limit()
    _wait(dialog, box)
    if answer:
        answer[0]()


def _add(dialog, rows, name, ask):
    about = dialog.about(rows)
    plan = ask(dialog, name, about)
    if not plan:
        return None
    if about["sure"]:
        for key in ("ask_cut_guarded", "ask_cut_guarded_again"):
            if not dialog._ask(key, dialog.directed(text("ui_go_on")), "stop", name=name):
                return None
    return dialog.keep_plan(plan)


def _editor(dialog, box, make, shown):
    """The sentence that says what will happen or why it cannot be, and the buttons. `make` gives
    the `Plan`, or raises. Returns (follow, answer): call `follow` after every change."""
    w, answer = dialog.window, []
    result = w._paragraph(box, WIDTH, "text")
    result.pack(anchor=w.anchor, pady=(w.px(12), 0))
    last = tk.Frame(box, bg=box["bg"])
    last.pack(fill="x", pady=(w.px(16), 0))

    def save():
        answer.append(make())
        box.destroy()

    act = box.act = dialog._button(last, text("ui_start_plan"), "main", save)
    act.pack(side=w.start)
    dialog._button(last, text("ui_cancel"), "plain", box.destroy).pack(side=w.end)

    def follow(*_):
        try:
            plan = make()
            plans.check(plan)
            words, good = shown(plan), True
        except (AppError, ValueError) as e:
            words, good = str(e) if isinstance(e, AppError) else text("plan_number"), False
        result.configure(fg=dialog.colors["text" if good else "bad"])
        result.say(words)
        act.configure(state="normal" if good else "disabled", bg=dialog.colors["main" if good else "off"])

    return follow, answer


def ask_periods(dialog, name, about):
    """A `Plan` with some periods for every day, or None."""
    w, say = dialog.window, dialog.directed
    box, _ = w._dialog("ui_periods")
    paragraph = _heading(dialog, box, name)
    paragraph(text("plan_needs_pc"), "warn")
    paragraph(text("periods_note"))
    grid, fields = tk.Frame(box, bg=box["bg"]), []
    grid.pack(anchor=w.anchor, pady=(w.px(8), 0))

    def add_line(*_):
        line, count = tk.Frame(grid, bg=box["bg"]), len(fields)
        line.grid(row=count // 2, column=1 - count % 2 if w.anchor == "e" else count % 2, pady=(w.px(4), 0), padx=w._after(10))
        pair = []
        for key in ("periods_from", "periods_to"):
            w._label(line, say(text(key)), 12, "text").pack(side=w.start, padx=w._after(6))
            value = tk.StringVar(box, "")
            w._entry(line, "", width=6, justify="center", textvariable=value).pack(side=w.start, padx=w._after(16))
            pair.append(value)
        fields.append(pair)
        if len(fields) >= plans.MOST_PERIODS:
            more.pack_forget()

    def another():
        add_line()
        for value in fields[-1]:
            value.trace_add("write", lambda *_: follow())
        w._place(box)

    more = box.more = dialog._button(box, text("ui_more_periods"), "plain", another)
    for _ in range(SHOWN_PERIODS):
        add_line()
    more.pack(anchor=w.anchor, pady=(w.px(8), 0))
    days = week_switches(dialog, box, EVERY_DAY)

    def make():
        written = [[value.get().strip() for value in pair] for pair in fields]
        try:
            periods = tuple((minute_of(start), minute_of(end)) for start, end in written if start or end)
        except ValueError:
            raise AppError("daily_time") from None
        return plans.Plan(plans.HOURS, periods=periods, days=tuple(day.get() for day in days), **about)

    def shown(plan):
        said = describe(plan, 0)
        alone = len(plan.periods) == 1 and plan.periods[0][1] < plan.periods[0][0]
        return said + (" " + text("periods_use_daily") if alone else "")

    follow, answer = _editor(dialog, box, make, shown)
    for value in (*(value for pair in fields for value in pair), *days):
        value.trace_add("write", lambda *_: follow())
    box.fields, box.days = fields, days
    follow()
    _wait(dialog, box)
    return answer[0] if answer else None


def ask_repeat(dialog, name, about):
    """A `Plan` for cuts again and again, or None."""
    w = dialog.window
    box, _ = w._dialog("ui_repeat")
    paragraph = _heading(dialog, box, name)
    paragraph(text("plan_needs_pc"), "warn")
    grid = tk.Frame(box, bg=box["bg"])
    grid.pack(fill="x", pady=(w.px(10), 0))
    parts, menus = {}, {}

    def number(row, key, value, choices):
        """Written, or taken from the usual ones beside it."""
        place = tk.Frame(grid, bg=box["bg"])
        parts[key] = tk.StringVar(box, str(value))
        w._entry(place, "", width=5, justify="center", textvariable=parts[key]).pack(side=w.start, padx=w._after(8))
        for choice in choices:
            label = str(choice) if key == "times" else text(f"short_{choice}")
            button = dialog._button(place, label, "plain", lambda choice=choice: parts[key].set(str(choice)))
            button.configure(padx=w.px(7), pady=w.px(2))
            button.pack(side=w.start, padx=w._after(4))
        w._grid(grid, row, dialog.directed(text("repeat_" + key)), place)

    def menu(row, key, options):
        names = {dialog.directed(text(f"repeat_{key}_{option}")): option for option in options}
        menus[key] = names, tk.StringVar(box, next(iter(names)))
        w._grid(grid, row, dialog.directed(text("repeat_" + key)), w._menu(grid, menus[key][1], names))

    def chosen(key):
        names, value = menus[key]
        return names[value.get()]

    menu(0, "per", tuple(plans.ROUNDS))
    number(1, "times", 2, TIMES)
    number(2, "length", 5, LENGTHS)
    number(3, "gap", 10, GAPS)
    menu(4, "order", ("random", "regular"))
    menu(5, "until", ("stopped", "round"))

    def make():
        numbers = {key: int(value.get().strip() or 0) for key, value in parts.items()}
        begin = whole_minute(datetime.now()).timestamp()
        return plans.Plan(plans.REPEAT, at=begin, per=chosen("per"), random=chosen("order") == "random",
                          again=chosen("until") == "stopped", **numbers, **about)  # fmt: skip

    follow, answer = _editor(dialog, box, make, lambda plan: describe(plan, 0))
    for value in (*parts.values(), *(value for _, value in menus.values())):
        value.trace_add("write", lambda *_: follow())
    box.parts, box.menus = parts, menus
    follow()
    _wait(dialog, box)
    return answer[0] if answer else None
