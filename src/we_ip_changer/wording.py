"""Sentences about plans and times, for the window and for the page for phones."""

from datetime import datetime, timedelta

from we_ip_changer import measures, plans
from we_ip_changer.daily import EVERY_DAY, clock_text
from we_ip_changer.i18n import has, is_rtl, listed, text, when


def week_order():
    """The days as a calendar in this language shows them; 0 is Monday."""
    return [(day + 5) % 7 for day in range(7)] if is_rtl() else list(range(7))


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
