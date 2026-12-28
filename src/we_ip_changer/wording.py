"""Sentences about plans and times, for the window and for the page for phones."""

import re
from dataclasses import replace
from datetime import date, datetime, timedelta

from we_ip_changer import measures, plans, prayer_plans, prayers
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


# --- cuts around the prayers ------------------------------------------------------------------------


def slot_name(slot):
    if slot.name and slot.id != prayer_plans.NOW:
        return slot.name
    known = (*prayers.NAMES, prayer_plans.FRIDAY, prayer_plans.NOW)
    return text("prayer_" + slot.id) if slot.id in known else text("prayer_other")


def exact_length(minutes):
    """An hour and a half has words too."""
    return span(minutes * 60) if minutes < 60 or minutes % 30 == 0 else length_text(minutes)


def cut_names(cut):
    return listed(dict.fromkeys(slot_name(part.slot) for part in cut.parts))


def _beside(slot, minutes):
    """So many minutes before what the slot is tied to; less than 0 is after it."""
    if slot.anchor == prayer_plans.CLOCK:
        return text("prayer_at_clock", time=clock_text((slot.clock - minutes) % (24 * 60)))
    key = "prayer_" + ("before" if minutes > 0 else "later" if minutes else "at") + ("_sun" if slot.anchor == "sunrise" else "")
    return text(key, length=exact_length(abs(minutes)))


def prayer_rules(plan):
    """What a plan does, as one sentence for all prayers that are alike."""
    alike = {}
    for slot in plan.slots:
        if slot.on:
            days = EVERY_DAY if slot.id == prayer_plans.FRIDAY else slot.days
            alike.setdefault((slot.anchor == "sunrise", slot.clock if slot.anchor == prayer_plans.CLOCK else None,
                              slot.before, slot.end, slot.minutes, days, slot.last), []).append(slot)  # fmt: skip
    for (*_, days, last), slots in alike.items():
        slot, names = slots[0], listed(slot_name(slot) for slot in slots)
        begin = _beside(slot, slot.before)
        if slot.end == prayer_plans.LENGTH:
            said = text("prayer_rule_length", names=names, begin=begin, length=exact_length(slot.minutes))
        else:
            said = text("prayer_rule_after", names=names, begin=begin, end=_beside(slot, -slot.minutes))
        if days != EVERY_DAY:
            said += " " + text("prayer_on_days", days=listed(text(f"day_{day}") for day in week_order() if days[day]))
        yield said + (" " + text("prayer_until_day", date=f"{date.fromisoformat(last):%d/%m/%Y}") if last else "")


def prayer_who(plan, names):
    """`names` has what the user calls each address. Where one is missing it is as it was when the plan was made."""
    if plan.who:
        return text("prayer_who_" + plan.who)
    if plan.name and any(key not in names for key in (*plan.people, *plan.keys)):
        return plan.name
    people = [text("prayer_person", name=names.get(key, key)) for key in plan.people]
    return listed(dict.fromkeys((*people, *(names.get(key, key) for key in plan.keys))))


def with_name(plan, names, old=None):
    """The plan with the names that its devices have now. A notice comes when nobody has asked the router for them."""
    if plan.who:
        return replace(plan, name="")
    if any(key not in names for key in (*plan.people, *plan.keys)):
        same = old and (old.people, old.keys) == (plan.people, plan.keys)
        return replace(plan, name=old.name if same else "")
    return replace(plan, name=re.sub("[\u2066-\u2069]", "", prayer_who(plan, names))[: prayer_plans.MOST_NAME])


def prayer_news(before, after, names):
    """What the plans from the other program change here."""
    def same(plan):
        return plan and replace(plan, updated=0)

    for plan in after.plans:
        if same(before.plan(plan.id)) != same(plan):
            off = [] if plan.enabled else [text("prayer_off")]
            yield text("phone_take_plan", name=prayer_who(plan, names), plan=" ".join([*prayer_rules(plan), *off]))
    for plan in before.plans:
        if not after.plan(plan.id):
            yield text("phone_take_stop", name=prayer_who(plan, names), plan=" ".join(prayer_rules(plan)))
    if (before.place, before.notice) != (after.place, after.notice):
        yield text("prayer_news_place")
    if (before.marks, before.paused) != (after.marks, after.paused):
        yield text("prayer_news_marks")


def prayer_when(document, moment, now):
    """On the clocks of that place."""
    return when(prayers.wall(moment, document.place), prayers.wall(now, document.place))


def prayer_state(document, plan, now):
    """How it is with a plan now: (sentence, kind)."""
    if cut := prayer_plans.running(document, plan, now):
        yield text("prayer_running", time=prayer_when(document, cut.end, now), names=cut_names(cut)), "running"
    if document.paused > now:
        return  # said once, for all of them
    if not plan.enabled:
        yield text("prayer_off"), "off"
    elif plan.paused > now:
        yield text("prayer_paused", time=prayer_when(document, plan.paused, now)), "off"
    if left_out := [part for part in prayer_plans.parts(document, plan, now) if part.skipped and part.start > now and plan.enabled]:
        yield text("prayer_skipped", names=listed(f"{slot_name(part.slot)} ({prayer_when(document, part.start, now)})" for part in left_out)), "off"
    if plan.enabled:
        cut = prayer_plans.coming(document, plan, now)
        yield (text("prayer_next", names=cut_names(cut), start=prayer_when(document, cut.start, now), time=f"{prayers.wall(cut.end, document.place):%H:%M}")
               if cut else text("prayer_no_next")), "next"  # fmt: skip
