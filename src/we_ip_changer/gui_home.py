"""Dialogs that belong to the one with the devices: daily hours, the guest network, the DNS,
what goes through the network, and when a device was here."""

import re
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import ttk

from we_ip_changer import measures, timeline
from we_ip_changer.daily import EVERY_DAY, Daily, clock_text
from we_ip_changer.devices import unmarked
from we_ip_changer.homenet import PROTECTIVE
from we_ip_changer.i18n import has, is_rtl, listed, text, when
from we_ip_changer.usage import PERIODS, WIFI, busy_from, way

GIVEN_UP = object()  # the user closed the dialog without an answer
WIDTH = 610  # of the words. With the largest text this just fits on a screen of 1024 x 768
USUAL = (22, 6), (23, 7), (0, 6)  # hours that one button fills in


def minute_of(written):
    """22:00, 2200, 22 or 9:30, also with Arabic digits."""
    found = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?", unmarked(written).strip())
    hours, minutes = (int(n or 0) for n in found.groups()) if found else (99, 0)
    if hours > 23 or minutes > 59:
        raise ValueError
    return hours * 60 + minutes


def week_order():
    """The days as a calendar in this language shows them; 0 is Monday."""
    return [(day + 5) % 7 for day in range(7)] if is_rtl() else list(range(7))


def hours_text(daily):
    times = {"start": clock_text(daily.start), "end": clock_text(daily.end)}
    if daily.days == EVERY_DAY:
        return text("daily_every", **times)
    days = [text(f"day_{day}") for day in week_order() if daily.days[day]]
    return text("daily_some", days=listed(days), **times)


def week_switches(dialog, box, on):
    """A switch for each day on which something begins. Returns their variables, from Monday."""
    w = dialog.window
    w._label(box, dialog.directed(text("daily_days")), 12, "text").pack(anchor=w.anchor, pady=(w.px(12), 0))
    week, days = tk.Frame(box, bg=box["bg"]), [tk.BooleanVar(box, day) for day in on]
    week.pack(fill="x", pady=(w.px(4), 0))
    switches = [w._check(week, f"day_{day}", days[day]) for day in week_order()]
    widest = max(switch.winfo_reqwidth() for switch in switches) + w.px(10)
    columns = 7 if 7 * widest <= w.em(WIDTH) else 4
    for index, switch in enumerate(switches):
        w._cell(switch, index // columns, index % columns, columns)
        switch.grid_configure(sticky=w.anchor)
    return days


def ask_hours(dialog, name, now, made_up):
    """A `Daily`, None to have none any more, or GIVEN_UP. `now` is what there is already."""
    w, say = dialog.window, dialog.directed
    box, _ = w._dialog("ui_daily")
    card, answer = box["bg"], [GIVEN_UP]
    shown = now or Daily(22 * 60, 6 * 60)

    def part(pady=12):
        frame = tk.Frame(box, bg=card)
        frame.pack(fill="x", pady=(w.px(pady), 0))
        return frame

    def choose(value):
        answer[0] = value
        box.destroy()

    def paragraph(words, color="dim"):
        about = w._paragraph(box, WIDTH, color)
        about.say(words)
        about.pack(anchor=w.anchor, pady=(w.px(6), 0))
        return about

    w._label(box, say(name), 14, "text", bold=True).pack(anchor=w.anchor)
    paragraph(text("daily_note"))
    times, fields = part(), []
    for key, minute in (("daily_from", shown.start), ("daily_to", shown.end)):
        w._label(times, say(text(key)), 12, "text").pack(side=w.start, padx=w._after(6))
        value = tk.StringVar(box, clock_text(minute))
        w._entry(times, "", width=6, justify="center", textvariable=value).pack(side=w.start, padx=w._after(16))
        fields.append(value)
    quick = part()
    for index, (start, end) in enumerate(USUAL):
        def fill(start=start, end=end):
            fields[0].set(clock_text(start * 60))
            fields[1].set(clock_text(end * 60))

        label = text("daily_times", start=clock_text(start * 60), end=clock_text(end * 60))
        w._cell(dialog._button(quick, label, "plain", fill), 0, index, len(USUAL))
    days = week_switches(dialog, box, shown.days)
    result = paragraph("", "text")
    warning = paragraph("", "warn") if made_up else None

    def wanted():
        try:
            return Daily(*(minute_of(value.get()) for value in fields), tuple(day.get() for day in days))
        except ValueError:
            return None

    def follow(*_):
        """What is written, as a sentence, or why it cannot be."""
        daily = wanted()
        good = bool(daily and daily.possible)
        if good:
            why = ""
        elif not daily:
            why = text("daily_time")
        else:
            why = text("daily_midnight") if any(daily.days) else text("daily_no_day")
        result.configure(fg=dialog.colors["text" if good else "bad"])
        result.say(hours_text(daily) if good else why)
        if warning:  # one thing at a time, so that a small screen has room
            warning.say(text("device_made_up_note") if good else "")
        save.configure(state="normal" if good else "disabled", bg=dialog.colors["main" if good else "off"])

    last = part(16)
    save = dialog._button(last, text("ui_save"), "main", lambda: choose(wanted()))
    save.pack(side=w.start, padx=w._after(8))
    if now:
        dialog._button(last, text("ui_daily_off"), "plain", lambda: choose(None)).pack(side=w.start)
    dialog._button(last, text("ui_cancel"), "plain", box.destroy).pack(side=w.end)
    box.act, box.fields, box.days = save, fields, days
    for value in (*fields, *days):
        value.trace_add("write", follow)
    follow()
    _wait(dialog, box)
    return answer[0]


def _wait(dialog, box):
    dialog.window._place(box)
    box.focus_set()
    dialog.window.root.wait_window(box)
    dialog._take_over()


def _facts(dialog, box, lines):
    w = dialog.window
    for words, color in lines:
        about = w._paragraph(box, WIDTH, color)
        about.say(words)
        about.pack(anchor=w.anchor, pady=(0, w.px(8)))


def guest_network(dialog, found):
    """What the guest network is like, and its switch."""
    dialog._again()
    if not found:
        return dialog.problem.say(text("guest_wifi_none"))
    box, _ = dialog.window._dialog("ui_guest_wifi")
    lines = [(text("guest_wifi_on" if found.on else "guest_wifi_off"), "good" if found.on else "text")]
    if not found.safe:
        lines.append((text("guest_wifi_open" if found.open else "guest_wifi_weak"), "bad"))
    lines.append((text("guest_wifi_apart"), "good") if found.apart else (text("guest_wifi_together"), "warn"))
    lines.append((text("guest_wifi_note"), "dim"))
    _facts(dialog, box, lines)
    answer = []

    def choose():
        answer.append(not found.on)
        box.destroy()

    _choices(dialog, box, [(text("ui_guest_wifi_off" if found.on else "ui_guest_wifi_on"),
                            "stop" if found.on else "main" if found.safe else "off", choose, found.on or found.safe)])  # fmt: skip
    if not answer or not dialog._ask(
        "ask_guest_wifi_on" if answer[0] else "ask_guest_wifi_off", dialog.directed(text("ui_go_on")),
        "main" if answer[0] else "stop",
    ):  # fmt: skip
        return None
    return dialog._run(lambda control: control.switch_guest_wifi(answer[0]),
                       lambda now: guest_network(dialog, now))  # fmt: skip


def _choices(dialog, box, choices):
    """A button for each (label, colour, action, whether it can be used), and one that closes."""
    w = dialog.window
    for label, color, action, able in choices:
        button = dialog._button(box, label, color, action)
        button.configure(state="normal" if able else "disabled")
        button.pack(fill="x", pady=(w.px(6), 0))
    dialog._button(box, text("ui_close"), "plain", box.destroy).pack(anchor=w.anchor, pady=(w.px(16), 0))
    _wait(dialog, box)


def home_dns(dialog, found):
    """Who turns names into addresses for the whole home."""
    dialog._again()
    box, _ = dialog.window._dialog("ui_dns")
    if found.choice:
        now = text("dns_now", name=text("dns_" + found.choice))
    elif found.servers:
        now = text("dns_now_other", servers=" · ".join(dict.fromkeys(found.servers)))
    else:
        now = text("dns_now_automatic")
    _facts(dialog, box, [(now, "good" if found.choice else "text"), (text("dns_note"), "dim"),
                         (text("dns_limits"), "warn")])  # fmt: skip
    answer = []

    def choose(name):
        answer.append(name)
        box.destroy()

    choices = [
        (text("dns_" + name), "off" if name == found.choice else "main" if name == "cloudflare" else "plain",
         lambda name=name: choose(name), name != found.choice)
        for name in PROTECTIVE
    ]  # fmt: skip
    choices.append((text("dns_before"), "plain" if found.choice else "off", lambda: choose(None), bool(found.choice)))
    _choices(dialog, box, choices)
    if not answer:
        return None
    question = ("ask_dns", {"name": text("dns_" + answer[0])}) if answer[0] else ("ask_dns_before", {})
    if not dialog._ask(question[0], dialog.directed(text("ui_go_on")), **question[1]):
        return None
    return dialog._run(lambda control: control.set_home_dns(answer[0]), lambda now: home_dns(dialog, now))


# --- what goes through the network -------------------------------------------------------


def _ways(home):
    """Each way that somebody is on now, with their names. The Wi-Fi comes first."""
    ways = {}
    for row in home.rows:
        if row.device.active and way(row.device.port):
            ways.setdefault(way(row.device.port), []).append(row.name)
    return sorted(ways.items(), key=lambda item: (item[0] != WIFI, item[0]))


def _way_name(name):
    return text("via_wifi") if name == WIFI else text("via_cable", port=name)


def moving(home):
    """One sentence about now, or None before the second count."""
    if not home.usage or not home.usage.now:
        return None
    said = []
    for name, names in _ways(home):
        if flow := home.usage.flow(name, home.usage.now):
            what = measures.speed(flow.speed) if flow.speed >= busy_from(len(names)) else text("usage_quiet")
            said.append(text("usage_way", way=_way_name(name), what=what))
    return text("usage_now", ways=listed(said)) if said else None


def shared_way(home, row):
    """The way of a device that somebody uses now while nobody can tell who, or None."""
    use = home.use(row) if row.device.active and not (row.cut or row.resting) else None
    if not use or use.busy is not None:
        return None
    name = way(row.device.port)
    return text("way_wifi") if name == WIFI else name


def _counted(unit, count):
    """Arabic has other words for one, two, a few and many, and names for a quarter and a half."""
    own = f"span_{unit}_{count}"
    return text(own) if has(own) else text(f"span_{unit}_" + ("few" if count <= 10 else "many"), count=count)


def span(seconds):
    """How long, the way people say it, and never longer than it was."""
    minutes = int(max(seconds, 0) // 60)
    if not minutes:
        return text("span_seconds")
    if minutes < 60:
        return _counted("minute", minutes)
    days, halves = minutes // 1440, minutes // 30
    if not days:
        hours = _counted("hour", halves // 2)
        return text("span_half", hours=hours) if halves % 2 else hours
    return _counted("day", days) if days < 30 else _counted("month", days // 30)


def glance(home, row):
    """What to know about a device at first sight, and the sign for how long ago that was."""
    for kind, value in home.glance(row):
        if kind == "busy":
            yield text("glance_busy", speed=measures.speed(value)), "s"
        else:
            yield text("glance_" + kind, age=span(value)), measures.unit(value)


def _ago(home, moment):
    now = home.presence.now if home.presence else home.usage.counts[-1].at
    return {"time": when(datetime.fromtimestamp(moment)), "age": measures.lasting(now - moment)}


def activity(home, row):
    """What is known about one device, for the lines below the list."""
    d, use, presence = row.device, home.use(row), home.presence
    busy = (home.usage.seen if home.usage else {}).get(d.key, (None, None))[1]
    if use and d.active and not (row.cut or row.resting):
        age = measures.lasting(home.usage.counts[-1].at - home.usage.now.at)
        if use.busy is None:
            yield text("use_among", speed=measures.speed(use.speed), count=use.among)
        else:
            yield (text("use_busy", speed=measures.speed(use.speed), age=age) if use.busy
                   else text("use_quiet", age=age))  # fmt: skip
    if busy and not (use and use.busy):
        yield text("last_busy", **_ago(home, busy))
    if d.active and presence and (joined := presence.since(d.key)):
        yield text("joined_before" if joined[1] else "joined_at", **_ago(home, joined[0]))
    if not d.active:
        kind, value = next(iter(home.glance(row)), (None, 0))
        if kind:
            yield text("left_at" if kind == "left" else "last_online", **_ago(home, presence.now - value))
    if d.active and d.signal is not None:
        level = sum(d.signal > least for least in (-50, -61, -70))  # as the router's own page draws it
        yield text("device_signal", level=text(f"signal_{level}"), signal=measures.signal(d.signal))


def usage_facts(dialog, home):
    """What each way has carried: now, in the last minutes and in the last hours."""
    box, _ = dialog.window._dialog("ui_usage")
    use, lines = home.usage, []
    for name, names in _ways(home) if use else ():
        lines.append((text("usage_who", way=_way_name(name), names=listed(names)), "title"))
        said = []
        if flow := use.flow(name, use.now):
            seconds = flow.seconds
            said.append(text("usage_speed", down=measures.speed(flow.down / seconds), up=measures.speed(flow.up / seconds)))
        for period in PERIODS:
            if flow := use.flow(name, use.since(*period)):
                key = "usage_since" if flow.exact else "usage_least"
                said.append(text(key, age=measures.lasting(flow.seconds), down=measures.size(flow.down), up=measures.size(flow.up)))
        lines.append((" ".join(said) or text("usage_wait"), "text"))
    if not lines:
        lines.append((text("usage_none"), "warn"))
    _facts(dialog, box, [*lines, (text("usage_note"), "dim")])
    _choices(dialog, box, [])


# --- when a device was here -------------------------------------------------------------------


def _day(start, now):
    back = (now.date() - start.date()).days
    return text(("day_today", "day_yesterday")[back]) if back < 2 else measures.ltr(f"{start:%d/%m}")


def _clock(moment, end=False):
    """The end of a day is 24:00 and not the beginning of the next one."""
    return "24:00" if end and moment.hour == moment.minute == moment.second == 0 else f"{moment:%H:%M}"


def timeline_lines(home, row, days=7):
    """The whole report about one device, as (text, colour). What nobody saw is said too."""
    d, presence = row.device, home.presence
    yield row.name, "title"
    where = [d.ip, d.key]
    yield measures.ltr(" · ".join(filter(None, where))), "dim"
    for words in activity(home, row):
        yield words, "text"
    name, usage = way(d.port), home.usage
    if d.active and name and usage and (flow := usage.flow(name, usage.since(*PERIODS[1]))):
        others = sum(r.device.active and way(r.device.port) == name for r in home.rows) - 1
        key = "timeline_usage" if flow.exact else "timeline_usage_least"
        yield text(key, way=_way_name(name), age=measures.lasting(flow.seconds), down=measures.size(flow.down),
                   up=measures.size(flow.up)), "text"  # fmt: skip
        yield text("timeline_shared", count=others) if others else text("timeline_alone"), "warn" if others else "good"
    found = timeline.days(presence, d.key, days) if presence else []
    logged = [day for day in found if day.times]
    if logged:
        yield text("timeline_total", days=len(logged), age=measures.lasting(sum(day.joined for day in logged))), "text"
    now = datetime.fromtimestamp(presence.now) if presence else None
    for day in found:
        said = _day(day.start, now)
        if day.times:
            said = text("timeline_day", day=said, age=measures.lasting(day.joined))
        yield said, "title"
        for begin, end, joined in day.times:
            key, color = {True: ("timeline_on", "good"), False: ("timeline_off", "text"),
                          None: ("timeline_unknown", "dim")}[joined]  # fmt: skip
            yield text(key, times=measures.hours(_clock(begin), _clock(end, True)),
                       age=measures.lasting((end - begin).total_seconds())), color  # fmt: skip
        if day.seen:
            looks = [text("timeline_look", state=text(("look_away", "look_online", "look_busy")[state]),
                          time=measures.ltr(_clock(begin) if end - begin < timedelta(minutes=1)
                                            else f"{_clock(begin)} → {_clock(end)}"))
                     for begin, end, state in day.seen]  # fmt: skip
            yield text("timeline_looks", looks=listed(looks)), "dim"
    if not found:
        yield text("timeline_nothing"), "warn"
    yield "", "dim"
    yield text("timeline_note" if logged else "timeline_note_cable"), "dim"


def timeline_report(dialog, home, rows):
    """When each of these devices was here, in one long text to read and copy."""
    w = dialog.window
    box, _ = w._dialog("ui_timeline")
    middle = tk.Frame(box, bg=box["bg"])
    middle.pack(fill="both", expand=True)
    lines = w._lines(middle, dialog.colors["back"], width=78, height=20)
    bar = ttk.Scrollbar(middle, command=lines.yview)
    lines.configure(yscrollcommand=bar.set)
    bar.pack(side=w.end, fill="y")
    lines.pack(side=w.start, fill="both", expand=True)
    written = []
    for row in rows:
        for words, color in timeline_lines(home, row):
            if color == "title" and written:
                w._draw_line(lines, "", "text", w.start)
                written.append("")
            w._draw_line(lines, dialog.directed(words), color, w.start)
            written.append(words)
    lines.see("1.0")
    last = tk.Frame(box, bg=box["bg"])
    last.pack(fill="x", pady=(w.px(12), 0))
    copied = w._label(last, "", 12, "good")
    dialog._button(last, text("ui_copy_report"), "main", lambda: w._copy("\n".join(written), copied)).pack(side=w.start)
    copied.pack(side=w.start, padx=w._before(8))
    dialog._button(last, text("ui_close"), "plain", box.destroy).pack(side=w.end)
    _wait(dialog, box)
