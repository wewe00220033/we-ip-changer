"""Cuts around the prayers, on a pretend router and with a clock that costs nothing."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fake_router import GUEST, MADE_UP, PC, PC_IP, PHONE, TV

from we_ip_changer import household, network, paths, prayer_plans, prayers, watcher
from we_ip_changer.control import ALL, OTHERS, Control
from we_ip_changer.daily import EVERY_DAY, Daily
from we_ip_changer.errors import AppError
from we_ip_changer.prayer_plans import AFTER, CLOCK, Document, Made, Mark, Plan, Slot
from we_ip_changer.prayers import Place
from we_ip_changer.service import Service

MINUTE, HOUR = 60, 3600
CAIRO = Place()
MONDAY = date(2026, 3, 2)
FIVE = tuple(Slot(name, anchor=name) for name in prayers.PRAYERS)


def on_the_wall(moment):
    return f"{prayers.wall(moment, CAIRO):%H:%M}"


def adhan(name, day=MONDAY):
    return prayers.times(day, CAIRO)[0][name]


@pytest.fixture
def control(linked, emitted, pace, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    monkeypatch.setattr(prayer_plans, "clock", pace.clock)
    monkeypatch.setattr(paths, "launch", lambda *args: None)
    return Control(Service(emitted, pace))


@pytest.fixture
def at(pace):
    """Go to a moment. Every test begins at midday of a Monday."""
    def go(moment):
        pace.time += moment - pace.clock()

    go(adhan("dhuhr") - 2 * HOUR)
    return go


@pytest.fixture
def watch(control, emitted, pace):
    def go(minutes, one=None):
        worker = one or watcher.Watcher(control.service, emitted)
        worker._follow_phone_setting = lambda: None
        end = pace.now() + minutes * MINUTE
        while pace.now() < end:
            worker._guarded(worker._follow_prayers)
            worker._end_cuts()
            pace.sleep_through(2)
        return worker

    return go


@pytest.fixture
def off(fake, pace, watch):
    """The minutes from now in which the internet does not work, looked at while they pass."""
    def go(minutes, mac=PHONE, worker=None):
        found = []
        for minute in range(minutes):
            worker = watch(0.5, worker)
            if mac in fake.offline():
                found.append(minute)
            worker = watch(0.5, worker)
        return found

    return go


def code(action):
    with pytest.raises(AppError) as caught:
        action()
    return caught.value.code


def plan(*slots, keys=(PHONE,), **more):
    return prayer_plans.keep(Plan(slots or FIVE, keys=keys, **more))


def windows(made, now, ahead=0):
    document = replace(prayer_plans.load(), plans=(made,))
    return [(on_the_wall(cut.start), on_the_wall(cut.end)) for cut in prayer_plans.cuts(document, made, now, ahead)]


# --- when -----------------------------------------------------------------------------------------


def test_ten_minutes_before_for_three_quarters_of_an_hour():
    assert windows(Plan(FIVE, id="a"), adhan("fajr") - HOUR) == [
        ("04:44", "05:29"), ("11:57", "12:42"), ("15:16", "16:01"), ("17:45", "18:30"), ("19:02", "19:47")]  # fmt: skip


def test_both_kinds_of_an_end():
    slots = Slot("dhuhr", before=5, end=AFTER, minutes=20), Slot("asr", anchor="asr", before=0, minutes=15), Slot("isha", anchor="isha", before=-15, minutes=60)
    assert windows(Plan(slots, id="a"), adhan("fajr")) == [("12:02", "12:27"), ("15:26", "15:41"), ("19:27", "20:27")]


def test_friday_takes_the_place_of_dhuhr():
    friday, thursday = date(2026, 3, 6), date(2026, 3, 5)
    slots = Slot("dhuhr", minutes=30), Slot("friday", before=30, end=AFTER, minutes=60)
    made = Plan(slots, id="a")
    assert windows(made, adhan("fajr", thursday)) == [("11:57", "12:27")]
    assert windows(made, adhan("fajr", friday)) == [("11:36", "13:06")]
    assert windows(replace(made, slots=(replace(slots[0], minutes=240), slots[1])), adhan("fajr", friday)) == [("11:36", "13:06")], "not both"
    assert windows(replace(made, slots=(slots[0], replace(slots[1], on=False))), adhan("fajr", friday)) == [("11:56", "12:26")]
    assert windows(replace(made, slots=(replace(slots[0], on=False), slots[1])), adhan("fajr", thursday)) == []


def test_days_the_last_day_and_the_clock():
    only = Slot("x1", anchor=CLOCK, clock=20 * 60, before=0, minutes=90, days=(True,) + (False,) * 6, last="2026-03-09")
    made, found = Plan((only,), id="a"), []
    for n in range(15):
        found += [(MONDAY + timedelta(days=n)).isoformat()] * len(windows(made, prayers.at(MONDAY + timedelta(days=n), 60, CAIRO)))
    assert found == ["2026-03-02", "2026-03-09"]


def test_over_midnight():
    late = Plan((Slot("x1", anchor=CLOCK, clock=23 * 60 + 30, before=0, minutes=60),), id="a")
    assert windows(late, prayers.at(MONDAY, 10, CAIRO)) == [("23:30", "00:30"), ("23:30", "00:30")], "that of yesterday goes on"
    night = Plan((Slot("x1", anchor="fajr", before=300, minutes=60),), id="a")
    assert windows(night, prayers.at(MONDAY, 23 * 60 + 58, CAIRO), 1) == [("23:53", "00:53")], "that of tomorrow has begun"


def test_near_ones_become_one():
    def slots(length):
        return tuple(Slot(name, anchor=name, before=0, minutes=length) for name in ("maghrib", "isha"))

    apart = (adhan("isha") - adhan("maghrib")) // 60
    assert len(windows(Plan(slots(apart - 5), id="a"), adhan("dhuhr"))) == 2
    assert windows(Plan(slots(apart - 4), id="a"), adhan("dhuhr")) == [(on_the_wall(adhan("maghrib")), on_the_wall(adhan("isha") + (apart - 4) * 60))]


@pytest.mark.parametrize("night, passed", [(date(2026, 4, 24), 23), (date(2026, 10, 30), 25)])
def test_the_nights_when_the_clocks_change(night, passed):
    made = Plan((Slot("x1", anchor=CLOCK, clock=12 * 60, before=0, minutes=30),), id="a")
    document = Document(plans=(made,))
    found = prayer_plans.cuts(document, made, prayers.at(night - timedelta(days=1), 60, CAIRO), 1)
    assert found[1].start - found[0].start == passed * HOUR


@pytest.mark.parametrize("made, wrong", [
    (Plan(FIVE), "prayer_nobody"), (Plan(keys=(PHONE,)), "prayer_nothing"),
    (Plan((Slot("dhuhr", on=False),), keys=(PHONE,)), "prayer_nothing"),
    (Plan((Slot("dhuhr", days=(False,) * 7),), who=ALL), "daily_no_day"),
    (Plan((Slot("dhuhr", minutes=0),), who=ALL), "prayer_length"), (Plan((Slot("dhuhr", minutes=721),), who=ALL), "prayer_length"),
    (Plan((Slot("dhuhr", before=5, end=AFTER, minutes=-5),), who=ALL), "prayer_length"),
    (Plan((Slot("dhuhr", before=721),), who=ALL), "prayer_length"),
])  # fmt: skip
def test_what_cannot_be_planned(made, wrong):
    assert code(lambda: prayer_plans.keep(made)) == wrong and prayer_plans.load().plans == ()


def test_the_shortest_and_the_longest():
    plan(Slot("dhuhr", before=0, minutes=1), Slot("asr", anchor="asr", minutes=720), Slot("isha", before=-10, end=AFTER, minutes=11))


# --- the file ----------------------------------------------------------------------------------------


def test_everything_is_the_same_after_it_was_saved(control):
    first, second = plan(), plan(Slot("x1", name="تراويح", last="2026-03-19"), keys=(), people=(TV,), who="", sure=True, name="TV")
    prayer_plans.skip(first.id, "2026-03-02/dhuhr")
    prayer_plans.set_place(Place("", 21.42, 39.83, "makkah", 2, True, "on", (1, 2, 3, 4, 5)), 5)
    prayer_plans.pause(1_800_000_000)
    prayer_plans.remove(second.id)
    prayer_plans.change(lambda d: replace(d, made={first.id: Made(5_000_000_000, ("a",), (PHONE,), "x", 1, 2)}, told=(f"{first.id}/2026-03-02/dhuhr",)))
    saved = prayer_plans.load()
    assert saved.plans == (first,) and list(saved.gone) == [second.id] and saved.place.city == "" and saved.notice == 5
    assert prayer_plans.read(json.loads(json.dumps(prayer_plans.write(saved, local=True)))) == saved
    assert "made" not in prayer_plans.give() and "told" not in prayer_plans.give()


@pytest.mark.parametrize("damage", ["", "{}", "[1]", "null", '{"schema": 2}', "[" * 9])
def test_a_damaged_file_plans_nothing(home, damage):
    plan()
    (home / "prayer_plans.json").write_text(damage, encoding="utf-8")
    assert prayer_plans.load() == Document()


@pytest.mark.parametrize("where, value", [
    (("schema",), 2), (("place", "city"), "atlantis"), (("place", "lat"), 91), (("place", "lat"), True), (("place", "asr"), 3),
    (("place", "method"), "x"), (("place", "adjust"), [0]), (("place", "adjust"), [31, 0, 0, 0, 0]), (("place", "summer"), None),
    (("plans", 0, "who"), "x"), (("plans", 0, "keys"), ["x"]), (("plans", 0, "keys"), "x"), (("plans", 0, "keys"), []),
    (("plans", 0, "keys"), [PHONE.lower()]), (("plans", 0, "keys"), ["FF:FF:FF:FF:FF:FF"]),
    (("plans", 0, "sure"), 1), (("plans", 0, "id"), "a/b"), (("plans", 0, "id"), ""), (("plans", 0, "name"), "x" * 61),
    (("plans", 0, "slots"), []), (("plans", 0, "slots", 0, "id"), "*"), (("plans", 0, "slots", 0, "anchor"), "noon"),
    (("plans", 0, "slots", 0, "minutes"), 1.5), (("plans", 0, "slots", 0, "minutes"), "5"), (("plans", 0, "slots", 0, "clock"), 1440),
    (("plans", 0, "slots", 0, "days"), [True]), (("plans", 0, "slots", 0, "last"), "2026-13-01"), (("plans", 0, "slots", 0, "id"), "asr"),
    (("plans", 0, "updated"), -1), (("gone",), {"a/b": 1}), (("marks",), {"a/2026-03-02": {}}), (("marks",), {"a/x/dhuhr": {}}),
    (("marks",), []), (("own",), ["x"]), (("paused", "until"), 2**40),
])  # fmt: skip
def test_what_comes_from_a_phone_is_read_strictly(where, value):
    plan()
    saved = json.loads(json.dumps(prayer_plans.give()))
    prayer_plans.read(saved)
    place = saved
    for step in where[:-1]:
        place = place[step]
    place[where[-1]] = value
    assert code(lambda: prayer_plans.take(saved)) == "plans_damaged"


def test_as_many_plans_as_anybody_needs():
    for _ in range(prayer_plans.MOST_PLANS):
        made = plan()
    assert code(plan) == "plans_many"
    prayer_plans.keep(replace(made, name="changed"))
    assert prayer_plans.load().plans[-1].name == "changed" and len(prayer_plans.load().plans) == prayer_plans.MOST_PLANS


def test_old_marks_are_forgotten(control, pace):
    made = plan()
    prayer_plans.skip(made.id, "2026-03-02/dhuhr")
    pace.time += 5 * 24 * HOUR
    prayer_plans.skip(made.id, "2026-03-07/dhuhr")
    assert list(prayer_plans.load().marks) == [f"{made.id}/2026-03-07/dhuhr"]


# --- carried out by the watcher ------------------------------------------------------------------------


def test_the_phone_is_cut_for_the_prayer(fake, at, off, emitted):
    plan(Slot("dhuhr"))
    at(adhan("dhuhr") - 20 * MINUTE)
    assert off(70) == list(range(10, 55))
    assert fake.rules == [] and fake.session is None and {"prayer_cut", "prayer_soon"} <= {*emitted.keys}
    assert [*emitted.keys].count("prayer_soon") == 1, "once is enough"
    assert TV not in fake.offline()


def test_nothing_is_asked_while_nothing_is_due(fake, at, watch, monkeypatch):
    plan(Slot("dhuhr"))
    at(adhan("dhuhr") - 100 * MINUTE)
    fake.log.clear()
    worker, looks, real = watch(1), [], prayer_plans.load
    monkeypatch.setattr(prayer_plans, "load", lambda: looks.append(1) or real())
    watch(60, worker)
    assert fake.log == [] and looks == [], "not even the file"


def test_the_router_ends_it_when_the_computer_goes_off(fake, at, watch, pace):
    plan(Slot("dhuhr"))
    at(adhan("dhuhr") - 10 * MINUTE)
    watch(2)
    pace.time += 42.5 * MINUTE
    assert fake.offline() == {PHONE}
    pace.time += MINUTE
    assert fake.offline() == set()


@pytest.mark.parametrize("left, minutes", [(40, 40), (3, 3), (1.2, 1), (0.8, 0)])
def test_a_computer_that_comes_on_late_does_what_is_left(fake, at, off, left, minutes):
    plan(Slot("dhuhr"))
    at(adhan("dhuhr") + (35 - left) * MINUTE)
    fake.log.clear()
    assert len(off(45)) in ({minutes, minutes + 1} if minutes else {0})
    assert minutes or fake.log == []


def test_several_plans_in_one_login(fake, at, off, watch):
    plan(Slot("dhuhr"), keys=(PHONE,))
    plan(Slot("dhuhr", minutes=20), keys=(TV,))
    plan(Slot("dhuhr", minutes=20), keys=(GUEST,))
    at(adhan("dhuhr") - 10 * MINUTE)
    fake.log.clear()
    watch(1)
    assert fake.count("/api/system/user_login") == 1
    assert len(fake.rules) == 2, "the same end is one rule"
    assert off(40, TV) == list(range(19))


def test_a_device_in_two_plans_stays_offline_until_the_later_end(fake, at, off):
    plan(Slot("dhuhr", minutes=20))
    plan(Slot("dhuhr", minutes=40), keys=(PHONE, TV))
    at(adhan("dhuhr") - 10 * MINUTE)
    assert off(60) == list(range(40))


def test_everyone_else(fake, at, watch):
    household.protect([TV], True)
    plan(Slot("dhuhr"), keys=(), who=OTHERS)
    at(adhan("dhuhr"))
    watch(1)
    assert fake.offline() == {PHONE, MADE_UP}


def test_the_phone_of_the_owner_is_not_among_everyone_else(fake, at, watch):
    plan(Slot("dhuhr"), keys=(), who=OTHERS)
    prayer_plans.take(prayer_plans.give() | {"own": [PHONE]})
    at(adhan("dhuhr"))
    watch(1)
    assert fake.offline() == {TV, MADE_UP}


def test_really_everyone(fake, at, watch, monkeypatch):
    plan(Slot("dhuhr"), keys=(), who=ALL, sure=True)
    at(adhan("dhuhr"))
    watch(1)
    assert fake.offline() == {PC, PHONE, TV, MADE_UP} and household.cuts().own_since


def test_everyone_else_when_this_computer_is_not_found(fake, at, watch, emitted, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: "192.168.1.99")
    plan(Slot("dhuhr"), keys=(), who=OTHERS)
    plan(Slot("dhuhr"), keys=(TV,))
    at(adhan("dhuhr"))
    watch(2)
    assert fake.offline() == {TV} and emitted.keys.count("prayer_problem") == 1


def test_a_protected_device_does_not_keep_the_others_from_being_cut(fake, at, watch, emitted):
    household.protect([TV], True)
    plan(Slot("dhuhr"), keys=(PHONE, TV))
    at(adhan("dhuhr"))
    watch(3)
    assert fake.offline() == {PHONE} and emitted.keys.count("prayer_guarded") == 1
    plan(Slot("dhuhr"), keys=(TV,), sure=True)
    watch(1)
    assert fake.offline() == {PHONE, TV}


def test_a_person_with_a_device_that_came_later(fake, at, watch):
    household.rename([PHONE], "Kid")
    plan(Slot("dhuhr"), keys=(), people=(PHONE,))
    household.rename([MADE_UP], "Kid")
    at(adhan("dhuhr"))
    watch(1)
    assert fake.offline() == {PHONE, MADE_UP}


def test_cuts_of_the_user_and_guests_are_left_alone(control, fake, at, watch):
    at(adhan("dhuhr") - 5 * MINUTE)
    control.cut([PHONE], timedelta(hours=5))
    control.cut([TV], None)
    control.welcome([MADE_UP], timedelta(hours=5))
    before = [dict(rule) for rule in fake.rules]
    plan(Slot("dhuhr"), keys=(PHONE, TV, MADE_UP))
    watch(2)
    assert fake.rules == before
    assert not prayer_plans.release(prayer_plans.clock(), "other")
    prayer_plans.release(prayer_plans.clock())
    watch(1)
    assert fake.rules == before


# --- the daily hours -----------------------------------------------------------------------------------------


def test_hours_that_cover_all_of_it(control, fake, at, watch, emitted):
    control.set_daily([PHONE], Daily(23 * 60, 8 * 60, EVERY_DAY))
    before = [dict(rule) for rule in fake.rules]
    plan(Slot("fajr", anchor="fajr"))
    at(adhan("fajr", date(2026, 3, 3)) - 10 * MINUTE)
    watch(3)
    assert fake.rules == before and "prayer_asleep" in emitted.keys and "prayer_cut" not in emitted.keys


def test_hours_that_cover_a_part_of_it(control, fake, at, off):
    begin = adhan("isha") - 10 * MINUTE
    here = datetime.fromtimestamp(begin + 20 * MINUTE)
    control.set_daily([PHONE], Daily(here.hour * 60 + here.minute, 8 * 60, EVERY_DAY))
    plan(Slot("isha", anchor="isha"))
    at(begin - 5 * MINUTE)
    assert off(60) == list(range(5, 60)), "until the hours begin, and then because of them"
    assert [rule["RuleName"].startswith("weip-daily-") for rule in fake.rules] == [True]


def test_less_than_a_minute_is_left_by_the_hours(control, fake, at, watch):
    end = datetime.fromtimestamp(adhan("fajr", date(2026, 3, 3)) + 35 * MINUTE)
    control.set_daily([PHONE], Daily(23 * 60, end.hour * 60 + end.minute, EVERY_DAY))
    before = [dict(rule) for rule in fake.rules]
    plan(Slot("fajr", anchor="fajr"))
    at(adhan("fajr", date(2026, 3, 3)))
    watch(2)
    assert fake.rules == before


def test_the_hours_are_back_after_it_was_ended(control, fake, at, watch):
    control.set_daily([PHONE], Daily(23 * 60, 7 * 60, EVERY_DAY))
    before = [dict(rule) for rule in fake.rules]
    plan(Slot("dhuhr"))
    at(adhan("dhuhr"))
    worker = watch(1)
    assert fake.offline() == {PHONE}
    prayer_plans.release(prayer_plans.clock())
    watch(1, worker)
    assert fake.offline() == set() and [r["RuleName"] for r in fake.rules] == [r["RuleName"] for r in before]


# --- like an alarm ---------------------------------------------------------------------------------------------


def test_only_the_next_one_is_left_out(fake, at, off):
    made = plan(Slot("dhuhr", before=0, minutes=10), Slot("asr", anchor="asr", before=0, minutes=10))
    at(adhan("dhuhr") - 5 * MINUTE)
    part = prayer_plans.coming_part(prayer_plans.load(), made, prayer_plans.clock())
    assert part.key == "2026-03-02/dhuhr"
    prayer_plans.skip(made.id, part.key)
    assert off(20) == []
    at(adhan("asr") - 2 * MINUTE)
    assert off(20) == list(range(2, 12))
    at(adhan("dhuhr", date(2026, 3, 3)) - 2 * MINUTE)
    assert len(off(20)) == 10, "and tomorrow as always"


def test_a_whole_day_is_left_out_and_one_of_it_comes_back(fake, at, off):
    made = plan(*(Slot(n, anchor=n, before=0, minutes=10) for n in ("dhuhr", "asr", "isha")))
    prayer_plans.skip(made.id, "2026-03-02/*")
    at(adhan("dhuhr") - MINUTE)
    assert off(15) == []
    prayer_plans.skip(made.id, "2026-03-02/asr", on=False)
    at(adhan("asr"))
    assert len(off(15)) == 10
    at(adhan("isha"))
    assert off(15) == []
    prayer_plans.skip(made.id, "2026-03-02/*", on=False)
    assert len(off(15)) == 0, "it was over"
    at(adhan("dhuhr", date(2026, 3, 3)))
    assert len(off(15)) == 10


def test_the_internet_back_in_the_middle(fake, at, off, watch):
    made = plan(Slot("dhuhr"))
    at(adhan("dhuhr"))
    worker = watch(3)
    assert fake.offline() == {PHONE}
    assert prayer_plans.release(prayer_plans.clock())
    assert off(60, worker=worker) == [] and fake.rules == []
    assert off(5) == [], "nor by a watcher that was started again"
    at(adhan("dhuhr", date(2026, 3, 3)))
    assert off(5) == list(range(5))
    assert not prayer_plans.release(prayer_plans.clock(), made.id + "x")


def test_what_was_joined_to_it_still_comes(fake, at, off, watch):
    apart = (adhan("isha") - adhan("maghrib")) // 60
    plan(Slot("maghrib", anchor="maghrib", before=0, minutes=apart), Slot("isha", anchor="isha", before=0, minutes=20))
    at(adhan("maghrib"))
    worker = watch(5)
    assert fake.offline() == {PHONE}
    prayer_plans.release(prayer_plans.clock())
    assert off(apart + 30, worker=worker) == list(range(apart - 5, apart + 15))


def test_ending_one_plan_leaves_the_other(fake, at, watch):
    first, second = plan(Slot("dhuhr"), keys=(PHONE, TV)), plan(Slot("dhuhr", minutes=30), keys=(TV,))
    at(adhan("dhuhr"))
    worker = watch(1)
    prayer_plans.release(prayer_plans.clock(), first.id)
    watch(1, worker)
    assert fake.offline() == {TV}
    prayer_plans.release(prayer_plans.clock(), second.id)
    watch(1, worker)
    assert fake.offline() == set()


@pytest.mark.parametrize("action", [
    lambda made: prayer_plans.remove(made.id), lambda made: prayer_plans.alter(made.id, enabled=False),
    lambda made: prayer_plans.alter(made.id, paused=int(prayer_plans.clock()) + 5 * HOUR),
    lambda made: prayer_plans.pause(int(prayer_plans.clock()) + 5 * HOUR), lambda made: prayer_plans.skip(made.id, "2026-03-02/*"),
    lambda made: prayer_plans.keep(replace(made, keys=(TV,), slots=(Slot("asr", anchor="asr"),))),
])  # fmt: skip
def test_whatever_stops_it_brings_the_internet_back(fake, at, watch, action):
    made = plan(Slot("dhuhr"))
    at(adhan("dhuhr"))
    worker = watch(1)
    assert fake.offline() == {PHONE}
    action(made)
    watch(1, worker)
    assert fake.offline() == set() and fake.rules == []


def test_somebody_else_in_the_middle(fake, at, watch):
    made = plan(Slot("dhuhr"))
    at(adhan("dhuhr"))
    worker = watch(1)
    prayer_plans.keep(replace(made, keys=(TV,)))
    watch(1, worker)
    assert fake.offline() == {TV}


def test_ten_minutes_more_and_a_shorter_one(fake, at, off, watch):
    made = plan(Slot("dhuhr", before=0, minutes=20))
    at(adhan("dhuhr"))
    worker = watch(5)
    prayer_plans.more(made.id, 10, prayer_plans.clock())
    prayer_plans.more(made.id, 10, prayer_plans.clock())
    watch(1, worker)
    assert off(60, worker=worker) == list(range(34))
    at(adhan("dhuhr", date(2026, 3, 3)))
    worker = watch(5)
    prayer_plans.keep(replace(made, slots=(Slot("dhuhr", before=0, minutes=10),)))
    assert off(20, worker=worker) == list(range(5)), "tomorrow has its usual length, which is shorter now"


def test_a_cut_for_the_prayer_that_is_now(fake, at, off, watch):
    made = plan(Slot("asr", anchor="asr"), enabled=False)
    at(adhan("dhuhr"))
    prayer_plans.begin(made.id, 20, prayer_plans.clock())
    worker = watch(5)
    assert fake.offline() == {PHONE}
    prayer_plans.more(made.id, 10, prayer_plans.clock())
    assert off(40, worker=worker) == list(range(25))
    prayer_plans.begin(made.id, 20, prayer_plans.clock())
    watch(1, worker)
    assert fake.offline() == {PHONE}
    prayer_plans.release(prayer_plans.clock())
    watch(1, worker)
    assert fake.offline() == set()


def test_a_holiday_ends_by_itself(fake, at, off):
    plan(Slot("dhuhr", before=0, minutes=10))
    prayer_plans.pause(prayers.at(date(2026, 3, 4), 0, CAIRO))
    for day, minutes in (MONDAY, 0), (date(2026, 3, 3), 0), (date(2026, 3, 4), 10):
        at(adhan("dhuhr", day))
        assert len(off(15)) == minutes


def test_what_the_user_brings_back_with_the_usual_button_stays_online(control, fake, at, off, watch):
    plan(Slot("dhuhr"))
    at(adhan("dhuhr"))
    worker = watch(3)
    control.restore([PHONE])
    assert off(60, worker=worker) == []


# --- when something goes wrong -------------------------------------------------------------------------------------


def test_a_busy_router_is_asked_until_the_prayer_is_over(fake, at, watch, emitted):
    fake.other_admin = True
    plan(Slot("dhuhr", before=0))
    at(adhan("dhuhr"))
    worker = watch(20)
    assert emitted.keys.count("prayer_problem") == 1 and fake.offline() == set()
    fake.other_admin = False
    watch(6, worker)
    assert fake.offline() == {PHONE}


def test_a_wrong_password_is_tried_once(fake, at, watch, emitted, monkeypatch):
    import fake_router

    monkeypatch.setattr(fake_router, "PASSWORD", "changed")
    plan(Slot("dhuhr"))
    plan(Slot("dhuhr", minutes=20), keys=(TV,))
    at(adhan("dhuhr") - 10 * MINUTE)
    watch(60)
    assert fake.failures <= 1 and emitted.keys.count("prayer_problem") == 1


def test_a_router_without_room(fake, at, watch, emitted):
    fake.max_rules = 0
    plan(Slot("dhuhr"))
    at(adhan("dhuhr"))
    fake.log.clear()
    watch(30)
    assert emitted.keys.count("prayer_problem") == 1 and fake.count("/api/ntwk/macfilter", "create") == 1


def test_a_login_that_ended_is_no_success(fake, at, watch, emitted, monkeypatch):
    from we_ip_changer.routers import huawei_hg630

    with pytest.raises(AppError) as caught:
        huawei_hg630.unwrap_json("<html><title>Login</title></html>")
    assert caught.value.code == "reply_unreadable"
    fake.ignored = ["create"]
    plan(Slot("dhuhr", before=0))
    at(adhan("dhuhr"))
    worker = watch(2)
    assert "prayer_cut" not in emitted.keys and prayer_plans.load().made
    fake.ignored = []
    watch(5, worker)
    assert "prayer_cut" in emitted.keys and fake.offline() == {PHONE}


def test_bringing_back_is_tried_again(fake, at, watch):
    plan(Slot("dhuhr"))
    at(adhan("dhuhr"))
    worker = watch(1)
    fake.other_admin = True
    prayer_plans.release(prayer_plans.clock())
    watch(1, worker)
    fake.other_admin = False
    watch(3, worker)
    assert fake.offline() == set()


def test_a_surprise_does_not_end_the_watcher(at, watch, emitted, monkeypatch):
    plan(Slot("dhuhr"))
    at(adhan("dhuhr"))
    monkeypatch.setattr(Control, "cut_batch", lambda *a: 1 / 0)
    watch(1)
    assert "watch_problem" in emitted.keys


# --- the router's clock --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("night, before", [(date(2026, 4, 24), 15), (date(2026, 10, 30), 15), (date(2027, 4, 30), 45), (date(2027, 10, 29), 45)])
def test_a_router_that_knows_no_summer_time(control, fake, pace, at, off, night, before):
    """It stays two hours ahead of UTC, and a cut goes over the moment when the clocks change."""
    fake.now = lambda: datetime.fromtimestamp(pace.clock(), timezone(timedelta(hours=2))).replace(tzinfo=None)
    change = prayers.at(night, 0, CAIRO) - (HOUR if night.month == 10 else 0)  # that midnight comes twice
    assert prayers.offset(change - 1, CAIRO) != prayers.offset(change, CAIRO)
    start = change - before * MINUTE
    plan(Slot("x1", anchor=CLOCK, before=0, clock=1))  # only so that there is a file
    at(start)
    prayer_plans.begin(prayer_plans.load().plans[0].id, 90, pace.clock())
    prayer_plans.alter(prayer_plans.load().plans[0].id, enabled=False)
    assert off(100) == list(range(90))


def test_a_clock_that_is_wrong_by_minutes(fake, at, off):
    fake.clock_error = timedelta(minutes=37)
    plan(Slot("dhuhr"))
    at(adhan("dhuhr") - 15 * MINUTE)
    assert off(60) == list(range(5, 50))


# --- together with the phone ----------------------------------------------------------------------------------------------------


def test_the_last_change_counts(control, pace):
    made = plan(name="one")
    there = prayer_plans.load()
    pace.time += 60
    prayer_plans.keep(replace(made, name="two"))
    prayer_plans.take(prayer_plans.write(there))
    assert prayer_plans.load().plans[0].name == "two"
    newer = replace(there, plans=(replace(made, name="three", updated=prayer_plans._now() + 5),))
    assert prayer_plans.take(prayer_plans.write(newer)) and prayer_plans.load().plans[0].name == "three"
    assert not prayer_plans.take(prayer_plans.write(newer))


def test_a_plan_that_was_deleted_does_not_come_back(control, pace):
    made = plan()
    there = prayer_plans.write(prayer_plans.load())
    pace.time += 1
    prayer_plans.remove(made.id)
    prayer_plans.take(there)
    assert prayer_plans.load().plans == ()
    here = prayer_plans.load()
    assert prayer_plans.merge(prayer_plans.read(there), here).plans == ()


def test_both_ways_give_the_same(control, pace):
    made = plan()
    base = prayer_plans.load()
    one = replace(base, marks={f"{made.id}/2026-03-02/dhuhr": Mark(True, at=5), f"{made.id}/2026-03-02/asr": Mark(True, at=9)}, paused=7, paused_at=8)
    two = replace(base, marks={f"{made.id}/2026-03-02/dhuhr": Mark(False, 10, at=6)}, place=Place("giza"), place_at=9, own=(TV,))
    first, second = prayer_plans.merge(one, two), prayer_plans.merge(two, one)
    assert first == second and first.place.city == "giza" and first.paused == 7
    assert [mark.skip for mark in first.marks.values()] == [False, True]


def test_what_the_phone_says_in_the_middle_of_a_cut(fake, at, watch, pace):
    made = plan(Slot("dhuhr"))
    there = prayer_plans.load()
    at(adhan("dhuhr"))
    worker = watch(2)
    assert fake.offline() == {PHONE}
    said = replace(there, marks={f"{made.id}/2026-03-02/dhuhr": Mark(True, at=prayer_plans._now())})
    assert prayer_plans.take(prayer_plans.write(said))
    watch(0.2, worker)
    assert fake.offline() == set()


def test_the_same_document_as_in_the_app():
    """PrayerPlansTest.kt reads the same file and writes it again."""
    saved = json.loads((Path(__file__).parent / "fixtures" / "prayer_document.json").read_text(encoding="utf-8"))
    document = prayer_plans.read(saved)
    assert json.loads(json.dumps(prayer_plans.write(document))) == saved
    assert document.place == Place("giza", method="mwl", asr=2, adjust=(0, 1, -2, 0, 3)) and document.plans[0].who == OTHERS


def test_a_file_that_cannot_be_opened_is_not_replaced(monkeypatch):
    prayer_plans.keep(Plan((Slot("asr", anchor="asr"),), keys=("00:00:5E:00:53:03",)))
    there = prayer_plans._file().read_bytes()

    def busy(*args, **kwargs):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(type(prayer_plans._file()), "read_text", busy)
        assert prayer_plans.load() == prayer_plans.Document()
        with pytest.raises(PermissionError):
            prayer_plans.pause(5)
    assert prayer_plans._file().read_bytes() == there
