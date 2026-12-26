"""Dialogs that belong to the one with the devices: daily hours, the guest network, the DNS, and
what goes through the network."""

import re
import tkinter as tk
from datetime import datetime

from we_ip_changer.daily import EVERY_DAY, Daily, clock_text
from we_ip_changer.devices import unmarked
from we_ip_changer.homenet import PROTECTIVE
from we_ip_changer.i18n import is_rtl, listed, text, when
from we_ip_changer.usage import BUSY, PERIODS, WIFI, way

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
    w._label(box, say(text("daily_days")), 12, "text").pack(anchor=w.anchor, pady=(w.px(12), 0))
    week, days = part(4), [tk.BooleanVar(box, on) for on in shown.days]
    switches = [w._check(week, f"day_{day}", days[day]) for day in week_order()]
    widest = max(switch.winfo_reqwidth() for switch in switches) + w.px(10)
    columns = 7 if 7 * widest <= w.em(WIDTH) else 4
    for index, switch in enumerate(switches):
        w._cell(switch, index // columns, index % columns, columns)
        switch.grid_configure(sticky=w.anchor)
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


def speed_text(speed):
    """From bytes in a second to what providers count in."""
    kilobits = speed * 8 / 1000
    return text("speed_m", n=f"{kilobits / 1000:.1f}") if kilobits >= 1000 else text("speed_k", n=round(kilobits))


def size_text(size):
    millions = size / 1e6
    if millions < 1:
        return text("size_small")
    return text("size_g", n=f"{millions / 1000:.1f}") if millions >= 1000 else text("size_m", n=round(millions))


def _age(seconds):
    hours, minutes = divmod(round(seconds / 60), 60)
    return text("age_hours", hours=hours, minutes=minutes) if hours else text("age_minutes", minutes=max(minutes, 1))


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
    flows = [(name, home.usage.flow(name, home.usage.now)) for name, _ in _ways(home)]
    said = []
    for name, flow in flows:
        if flow:
            what = speed_text(flow.speed) if flow.speed >= BUSY else text("usage_quiet")
            said.append(text("usage_way", way=_way_name(name), what=what))
    return text("usage_now", ways=listed(said)) if said else None


def activity(home, row):
    """What is known about one device, for the lines below the list."""
    d, use = row.device, home.use(row)
    seen, busy = (home.usage.seen if home.usage else {}).get(d.key, (None, None))
    if use and d.active and not (row.cut or row.resting):
        seconds = round(home.usage.counts[-1].at - home.usage.now.at)
        if use.busy is None:
            yield text("use_among", speed=speed_text(use.speed), count=use.among)
        else:
            yield (text("use_busy", speed=speed_text(use.speed), seconds=seconds) if use.busy
                   else text("use_quiet", seconds=seconds))  # fmt: skip
    if busy and not (use and use.busy):
        yield text("last_busy", time=when(datetime.fromtimestamp(busy)))
    if seen and not d.active:
        yield text("last_online", time=when(datetime.fromtimestamp(seen)))
    if d.active and d.signal is not None:
        level = sum(d.signal > least for least in (-50, -61, -70))  # as the router's own page draws it
        yield text("device_signal", level=text(f"signal_{level}"), signal=d.signal)


def usage_facts(dialog, home):
    """What each way has carried: now, in the last minutes and in the last hours."""
    box, _ = dialog.window._dialog("ui_usage")
    use, lines = home.usage, []
    for name, names in _ways(home) if use else ():
        lines.append((text("usage_who", way=_way_name(name), names=listed(names)), "title"))
        said = []
        if flow := use.flow(name, use.now):
            seconds = flow.seconds
            said.append(text("usage_speed", down=speed_text(flow.down / seconds), up=speed_text(flow.up / seconds)))
        for period in PERIODS:
            if flow := use.flow(name, use.since(*period)):
                key = "usage_since" if flow.exact else "usage_least"
                said.append(text(key, age=_age(flow.seconds), down=size_text(flow.down), up=size_text(flow.up)))
        lines.append((" ".join(said) or text("usage_wait"), "text"))
    if not lines:
        lines.append((text("usage_none"), "warn"))
    _facts(dialog, box, [*lines, (text("usage_note"), "dim")])
    _choices(dialog, box, [])
