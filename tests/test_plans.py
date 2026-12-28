"""Cuts that begin later, on a pretend router and with a clock that costs nothing."""

import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from fake_router import GUEST, MADE_UP, PC, PC_IP, PHONE, TV

from we_ip_changer import household, network, plans, watcher
from we_ip_changer.control import Control
from we_ip_changer.daily import DAY, EVERY_DAY, Daily
from we_ip_changer.errors import AppError, Cancelled
from we_ip_changer.plans import HOURS, ONCE, REPEAT, Plan
from we_ip_changer.service import Service

MINUTE, HOUR = 60, 3600


@pytest.fixture
def control(linked, emitted, pace, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    return Control(Service(emitted, pace))


@pytest.fixture
def watch(control, emitted, pace):
    """The real watcher for some minutes, as if this computer were on."""

    def go(minutes, one=None):
        worker = one or watcher.Watcher(control.service, emitted)
        end = pace.now() + minutes * MINUTE
        while pace.now() < end:
            worker._follow_phone_setting = lambda: None
            worker._guarded(worker._follow_plans)
            worker._end_cuts()
            pace.sleep_through(2)
        return worker

    return go


def code(action):
    with pytest.raises(AppError) as caught:
        action()
    return caught.value.code


def off_minutes(fake, pace, watch, minutes, mac=PHONE):
    """The minutes from now in which the internet does not work, looked at while they pass."""
    off, worker = [], None
    for minute in range(minutes):
        worker = watch(0.5, worker)
        if mac in fake.offline():
            off.append(minute)
        worker = watch(0.5, worker)
    return off


def in_minutes(pace, minutes):
    return pace.clock() + minutes * MINUTE


# --- what is allowed ------------------------------------------------------------------------------


@pytest.mark.parametrize("plan, wrong", [
    (Plan(ONCE, (PHONE,), length=0), "cut_length"),
    (Plan(ONCE, (PHONE,), length=6 * DAY + 1), "cut_length"),
    (Plan(HOURS, (PHONE,)), "periods_none"),
    (Plan(HOURS, (PHONE,), periods=((60, 60),)), "periods_empty"),
    (Plan(HOURS, (PHONE,), periods=((60, 120),), days=(False,) * 7), "daily_no_day"),
    (Plan(HOURS, (PHONE,), periods=((60, 121), (120, 180))), "periods_overlap"),
    (Plan(HOURS, (PHONE,), periods=((1380, 121), (120, 180))), "periods_overlap"),
    (Plan(REPEAT, (PHONE,), length=5, times=2, gap=4), "repeat_gap_short"),
    (Plan(REPEAT, (PHONE,), length=5, times=0, gap=5), "repeat_full"),
    (Plan(REPEAT, (PHONE,), length=10, times=4, gap=10), "repeat_full"),
    (Plan(REPEAT, (PHONE,), length=0, times=2, gap=10), "cut_length"),
])  # fmt: skip
def test_what_cannot_be_planned(plan, wrong):
    assert code(lambda: plans.add(plan)) == wrong and plans.load() == ()


@pytest.mark.parametrize("periods", [((60, 120), (120, 180)), ((1380, 120), (120, 180)), ((0, 1439),)])
def test_periods_may_touch(periods):
    plans.add(Plan(HOURS, (PHONE,), periods=periods))


def test_a_plan_is_the_same_after_it_was_saved():
    made = [plans.add(Plan(ONCE, (PHONE,), at=5.5, length=60)),
            plans.add(Plan(HOURS, (PHONE, TV), person=True, sure=True, periods=((60, 120), (180, 200)))),
            plans.add(Plan(REPEAT, (TV,), length=5, times=2, gap=10, per="day", random=True, again=False, cuts=((1.0, 2.0),)))]  # fmt: skip
    assert list(plans.load()) == made
    assert plans.of([PHONE]) == tuple(made[:2]) and plans.of([GUEST]) == ()
    plans.remove([made[0].id])
    assert list(plans.load()) == made[1:]


def test_not_too_many():
    for _ in range(plans.MOST_PLANS):
        plans.add(Plan(ONCE, (PHONE,), length=60))
    assert code(lambda: plans.add(Plan(ONCE, (PHONE,), length=60))) == "plans_many"


@pytest.mark.parametrize("damage", ["", "{}", "[1]", "[{}]", '[{"kind": "once"}]', "null", "[" * 9])
def test_a_damaged_file_plans_nothing(home, damage):
    plans.add(Plan(ONCE, (PHONE,), length=60))
    (home / "plans.json").write_text(damage, encoding="utf-8")
    assert plans.load() == () == plans.up_to_date(0)


@pytest.mark.parametrize("change", [
    {"kind": "x"}, {"length": 99999}, {"days": [True]}, {"periods": [[1]]}, {"new": 1}, {"keys": 5},
])  # fmt: skip
def test_a_plan_that_makes_no_sense_is_not_carried_out(home, change):
    plans.add(Plan(ONCE, (PHONE,), length=60))
    file = home / "plans.json"
    file.write_text(json.dumps([json.loads(file.read_text(encoding="utf-8"))[0] | change]), encoding="utf-8")
    assert plans.load() == ()


# --- when each cut is -----------------------------------------------------------------------------


@pytest.mark.parametrize("seed", list(map(str, range(40))))
@pytest.mark.parametrize("times, length, gap, per", [(2, 5, 20, "hour"), (4, 5, 10, "hour"), (3, 60, 60, "day"), (6, 1, 5, "hour")])
def test_random_cuts_keep_their_number_length_and_gap(seed, times, length, gap, per):
    size = plans.ROUNDS[per] * MINUTE
    plan = Plan(REPEAT, (PHONE,), at=1000, length=length, times=times, gap=gap, per=per, random=True, id=seed)
    cuts = []
    for n in range(4):
        plan = plan.at_round(1000 + n * size)
        assert plan.round == 1000 + n * size and len(plan.cuts) == times
        assert plan.cuts[0][0] >= plan.round and plan.cuts[-1][1] <= plan.round + size
        cuts += plan.cuts
    assert all(end - start == length * MINUTE for start, end in cuts)
    assert all(two[0] - one[1] >= gap * MINUTE for one, two in zip(cuts, cuts[1:], strict=False)), "also from one round to the next"


def test_random_cuts_are_not_always_the_same():
    plan = Plan(REPEAT, (PHONE,), at=HOUR, length=5, times=2, gap=5, random=True)
    assert len({replace(plan, id=str(seed)).at_round(HOUR + 1).cuts for seed in range(30)}) > 20
    assert len({plan.at_round(n * HOUR + 1).cuts[0][0] % HOUR for n in range(1, 31)}) > 15


def test_the_app_gets_the_same_random_cuts():
    """The same numbers are in PlansTest.kt."""
    plan = Plan(REPEAT, (PHONE,), id="0123456789ab", at=1_772_474_400, length=5, times=3, gap=10, random=True)
    found = plan.at_round(1_772_474_400 + 2 * HOUR + 30)
    assert found.round == 1_772_481_600 and [int(start - found.round) // 60 for start, _ in found.cuts] == [0, 19, 42]


def test_regular_cuts():
    plan = Plan(REPEAT, (PHONE,), at=HOUR, length=5, times=3, gap=10).at_round(HOUR + 1)
    assert plan.cuts == ((3600, 3900), (4500, 4800), (5400, 5700))


def test_a_round_is_chosen_only_once():
    plans.add(Plan(REPEAT, (PHONE,), at=100, length=5, times=2, gap=5, random=True))
    first = plans.up_to_date(200)
    assert first[0].cuts and all(plans.up_to_date(200 + n * 60) == first for n in range(50))
    assert plans.up_to_date(100 + HOUR) != first


def test_the_periods_of_some_days():
    monday = datetime(2026, 3, 2)
    plan = Plan(HOURS, (PHONE,), periods=((22 * 60, 60), (600, 720)), days=(True, False, True) + (False,) * 4)
    starts = [datetime.fromtimestamp(start) - monday for start, _ in plan.windows(monday.timestamp())]
    assert starts == [timedelta(days=d, hours=h) for d, h in ((0, 10), (0, 22), (2, 10), (2, 22), (7, 10), (7, 22))]
    night = (monday + timedelta(days=1, minutes=30)).timestamp()
    assert plan.windows(night)[0][1] - night == 30 * MINUTE, "the night that began on Monday"


# --- carried out by the watcher -----------------------------------------------------------------------


def test_a_cut_that_begins_later(control, fake, pace, watch, emitted):
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 5), length=10))
    assert off_minutes(fake, pace, watch, 30) == list(range(5, 15))
    assert fake.rules == [] and plans.load() == () and "plan_cut" in emitted.keys
    assert fake.session is None


def test_the_router_ends_it_when_the_computer_goes_off_in_between(control, fake, pace, watch):
    plans.add(Plan(REPEAT, (PHONE,), at=in_minutes(pace, 1), length=15, times=1, gap=5))
    watch(2)
    assert fake.offline() == {PHONE}
    pace.time += 13 * MINUTE + 30  # nobody looks any more
    assert fake.offline() == {PHONE}
    pace.time += MINUTE
    assert fake.offline() == set()


def test_nothing_is_read_while_nothing_is_due(control, fake, pace, watch, monkeypatch):
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 60), length=10))
    fake.log.clear()
    worker, looks, real = watch(1), [], plans.up_to_date
    monkeypatch.setattr(plans, "up_to_date", lambda now: looks.append(now) or real(now))
    watch(58, worker)
    assert fake.log == [] and looks == [], "not even the file"
    plans.add(Plan(ONCE, (TV,), at=in_minutes(pace, 1), length=10))
    watch(0.1, worker)
    assert looks


def test_a_cut_that_was_missed(control, fake, pace, watch, emitted):
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 5), length=10))
    pace.time += 20 * MINUTE  # the computer was off
    watch(5)
    assert fake.rules == [] and fake.log == [] and plans.load() == () and emitted.keys == ["plan_missed"]


def test_only_what_is_left_of_a_cut(control, fake, pace, watch):
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 5), length=10))
    pace.time += 9 * MINUTE
    assert off_minutes(fake, pace, watch, 15) == list(range(6))


def test_less_than_a_minute_is_not_worth_it(control, fake, pace, watch, emitted):
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 5), length=10))
    pace.time += 14.5 * MINUTE
    watch(3)
    assert fake.log == [] and emitted.keys == ["plan_missed"]


def test_several_periods_every_day(control, fake, pace, watch):
    plans.add(Plan(HOURS, (PHONE,), periods=((20 * 60 + 10, 20 * 60 + 20), (20 * 60 + 40, 21 * 60))))
    assert off_minutes(fake, pace, watch, 70) == [*range(10, 20), *range(40, 60)]
    pace.time += (24 * 60 - 70) * MINUTE  # a day later
    assert off_minutes(fake, pace, watch, 70) == [*range(10, 20), *range(40, 60)]


def test_periods_that_touch(control, fake, pace, watch):
    plans.add(Plan(HOURS, (PHONE,), periods=((20 * 60 + 5, 20 * 60 + 10), (20 * 60 + 10, 20 * 60 + 15))))
    assert set(range(5, 15)) - set(off_minutes(fake, pace, watch, 20)) <= {10}


def test_twice_in_this_hour_and_never_again(control, fake, pace, watch):
    plans.add(Plan(REPEAT, (PHONE,), at=in_minutes(pace, 0), length=5, times=2, gap=20, random=True, again=False))
    off = off_minutes(fake, pace, watch, 130)
    assert len(off) == 10 and max(off) < 60 and plans.load() == () and fake.rules == []


def test_again_every_hour(control, fake, pace, watch):
    plans.add(Plan(REPEAT, (PHONE,), at=in_minutes(pace, 0), length=5, times=2, gap=20))
    assert off_minutes(fake, pace, watch, 90) == [*range(5), *range(25, 30), *range(60, 65), *range(85, 90)]


def test_what_the_user_brings_back_stays_online(control, fake, pace, watch):
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=30))
    worker = watch(5)
    assert fake.offline() == {PHONE}
    control.restore([PHONE])
    watch(10, worker)
    watch(10)  # the watcher started again
    assert fake.offline() == set()


def test_a_longer_cut_is_not_shortened(control, fake, pace, watch, emitted):
    control.cut([PHONE], timedelta(hours=5))
    control.cut([TV], None)
    before = [dict(rule) for rule in fake.rules]
    plans.add(Plan(ONCE, (PHONE, TV), at=in_minutes(pace, 1), length=30))
    watch(3)
    assert fake.rules == before and "plan_nobody" in emitted.keys


def test_a_shorter_cut_becomes_longer(control, fake, pace, watch):
    control.cut([PHONE], timedelta(minutes=5))
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=30))
    assert off_minutes(fake, pace, watch, 40) == list(range(31))


def test_a_guest_keeps_the_time_that_was_promised(control, fake, pace, watch):
    control.welcome([PHONE], timedelta(hours=2))
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=30))
    assert off_minutes(fake, pace, watch, 40) == []


def test_the_daily_hours_go_on(control, fake, pace, watch):
    control.set_daily([PHONE], Daily(23 * 60, 7 * 60, EVERY_DAY))
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 10), length=10))
    assert off_minutes(fake, pace, watch, 30) == list(range(10, 20))
    assert not fake.allows(PHONE, datetime(2026, 3, 3, 23, 30)) and fake.allows(PHONE, datetime(2026, 3, 3, 12, 0))


@pytest.mark.parametrize("mac", [PC, PHONE])
def test_a_protected_device_needs_a_second_yes(control, fake, pace, watch, emitted, mac):
    household.protect([PHONE], True)
    plans.add(Plan(ONCE, (mac,), at=in_minutes(pace, 1), length=30))
    watch(3)
    assert fake.rules == [] and "plan_problem" in emitted.keys and plans.load() == ()
    plans.add(Plan(ONCE, (mac,), at=in_minutes(pace, 1), length=30, sure=True))
    watch(3)
    assert fake.offline() == {mac}


def test_never_again_and_again_for_a_protected_device(control, fake, pace, watch):
    """It may have been protected after the plan was made."""
    plans.add(Plan(REPEAT, (PHONE,), at=in_minutes(pace, 0), length=5, times=2, gap=20, sure=True))
    household.protect([PHONE], True)
    watch(50)
    assert fake.rules == []


def test_a_whole_person_with_a_device_that_came_later(control, fake, pace, watch):
    household.rename([PHONE], "Kid")
    plans.add(Plan(ONCE, (PHONE,), person=True, at=in_minutes(pace, 1), length=30))
    household.rename([MADE_UP], "Kid")
    watch(3)
    assert fake.offline() == {PHONE, MADE_UP}


def test_a_device_that_the_router_has_forgotten(control, fake, pace, watch):
    plans.add(Plan(ONCE, (GUEST,), at=in_minutes(pace, 1), length=30))
    watch(3)
    assert {d["MACAddress"] for d in fake.rules[0]["Devices"]} == {GUEST}


# --- when something goes wrong ----------------------------------------------------------------------------


def test_a_busy_router_is_asked_again_a_few_times(control, fake, pace, watch, emitted):
    fake.other_admin = True
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=60))
    worker = watch(2.5)
    assert emitted.keys.count("plan_problem") in (1, 2) and plans.load()
    fake.other_admin = False
    watch(2, worker)
    assert fake.offline() == {PHONE}


def test_it_does_not_ask_for_ever(control, fake, pace, watch, emitted):
    fake.other_admin = True
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=600))
    watch(60)
    assert emitted.keys.count("plan_problem") == plans.TRIES and plans.load() == ()


def test_a_wrong_password_is_tried_once(control, fake, pace, watch, emitted, monkeypatch):
    import fake_router

    monkeypatch.setattr(fake_router, "PASSWORD", "changed")
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=600))
    watch(30)
    assert fake.failures <= 1 and emitted.keys.count("plan_problem") == 1


def test_no_cut_by_a_router_with_a_wrong_clock(control, fake, pace, watch):
    fake.clock_status = "Unsynchronized"
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=60))
    watch(3)
    assert fake.rules == []


def test_the_clock_of_the_router_may_differ(control, fake, pace, watch):
    fake.clock_error = timedelta(minutes=37)
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 5), length=10))
    assert off_minutes(fake, pace, watch, 25) == list(range(5, 15))


def test_a_surprise_does_not_end_the_watcher(control, pace, watch, emitted, monkeypatch):
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=60))
    monkeypatch.setattr(Control, "cut_until", lambda *a: 1 / 0)
    watch(3)
    assert "watch_problem" in emitted.keys


def test_nothing_happens_before_the_router_is_linked(pace, emitted, home):
    plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 0), length=60))
    watcher.Watcher(Service(emitted, pace), emitted)._follow_plans()
    assert emitted.keys == []


# --- the user stops it ----------------------------------------------------------------------------------


def test_stopping_brings_the_internet_back(control, fake, pace, watch):
    plan = plans.add(Plan(REPEAT, (PHONE,), at=in_minutes(pace, 0), length=30, times=1, gap=5))
    worker = watch(2)
    now = pace.clock()
    going = plans.load()[0].running(now)
    assert fake.offline() == {PHONE} and going[0] <= now < going[1]
    plans.remove([plan.id])
    control.end_planned(plan.keys, going[1])
    assert fake.offline() == set() and fake.rules == []
    watch(120, worker)
    assert fake.rules == []


def test_stopping_leaves_every_other_cut_alone(control, fake, pace):
    control.cut([PHONE], timedelta(hours=3))
    control.cut([TV], None)
    before = [dict(rule) for rule in fake.rules]
    control.end_planned([PHONE, TV], in_minutes(pace, 30))
    assert fake.rules == before


def test_stopped_in_the_very_moment_of_a_cut(control, fake, pace, watch, monkeypatch):
    plan, real = plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=60)), Control.cut_until

    def slow(self, *args):
        done = real(self, *args)
        plans.remove([plan.id])
        return done

    monkeypatch.setattr(Control, "cut_until", slow)
    watch(3)
    assert fake.offline() == set() and fake.rules == []


def test_the_whole_watcher_notices_a_new_plan(control, fake, pace, emitted):
    """`run` itself, not only its parts: a cut begins on its minute, not at the next round."""
    seen = []
    pace.at(65, lambda: plans.add(Plan(ONCE, (PHONE,), at=in_minutes(pace, 1), length=10)))
    pace.at(130, lambda: seen.append(set(fake.offline())))
    pace.at(200, pace.cancel.set)
    try:
        watcher.Watcher(control.service, emitted).run()
    except Cancelled:
        pytest.fail("the watcher ends by itself")
    assert seen == [{PHONE}]


# --- longer than the router can count ---------------------------------------------------------------------


@pytest.mark.parametrize("days", [6.5, 7, 14, 30])
@pytest.mark.parametrize("daily", [False, True])
def test_a_long_cut_ends_on_its_day_by_the_router_itself(control, fake, pace, days, daily):
    if daily:
        control.set_daily([PHONE], Daily(23 * 60, 7 * 60, EVERY_DAY))
    start = fake.now()
    control.cut([PHONE], timedelta(days=days))
    end = start + timedelta(days=days)
    row = control.look().row(PHONE)
    assert row.cut.until == end and len(fake.rules) == 1, "the router keeps the day"
    pace.time += (days - 5.5) * DAY * MINUTE
    assert control.is_due() == (days > 6.5 or True)
    control.catch_up()  # any of: the watcher, the window that opens, the phone
    assert len(fake.rules) == 1 and not control.is_due()
    pace.time = (days * DAY - 2) * MINUTE
    assert PHONE in fake.offline()
    noon = end.replace(hour=12) if end.hour < 12 else end + timedelta(minutes=1)
    assert fake.allows(PHONE, noon), "nobody had to look at the end"


def test_a_long_cut_that_nobody_looked_at_stays(control, fake, pace):
    """The honest limit: the question says so before."""
    control.cut([PHONE], timedelta(days=10))
    pace.time += 11 * DAY * MINUTE
    assert fake.offline() == {PHONE}
    control.catch_up()
    assert fake.offline() == set() and fake.rules == []


def test_the_watcher_gives_a_long_cut_its_end(control, fake, pace, watch):
    control.cut([PHONE], timedelta(days=8))
    pace.time += DAY * MINUTE
    before = [dict(rule) for rule in fake.rules]
    watch(3)
    assert fake.rules == before
    pace.time += DAY * MINUTE
    watch(3)
    assert fake.rules != before and len(fake.rules) == 1
    pace.time = 8 * DAY * MINUTE + 60
    assert fake.offline() == set()


def test_no_more_than_a_month_and_only_for_devices(control, fake):
    assert code(lambda: control.cut([PHONE], timedelta(days=30, minutes=1))) == "cut_length_long"
    for action in (control.cut_all, lambda length: control.welcome([PHONE], length)):
        assert code(lambda action=action: action(timedelta(days=7))) == "cut_length"
    assert fake.rules == []


def test_a_usual_cut_is_never_taken_for_a_long_one(control, fake, pace):
    for hours in (1, 24, 143):
        control.cut([PHONE], timedelta(hours=hours))
        rule = control.look().row(PHONE).cut
        assert rule.far is None and rule.due(None) == rule.until
        control.restore([PHONE])


# --- the same plans on the phone ----------------------------------------------------------------------


def given(*more, stopped=()):
    return json.loads(json.dumps({**plans.give(), "stopped": list(stopped)} | ({"plans": list(more)} if more else {})))


def test_what_the_app_gets_and_gives_back(home):
    made = plans.add(Plan(HOURS, (PHONE,), periods=((600, 660),)))
    gone = plans.add(Plan(ONCE, (TV,), at=in_the_future(), length=5))
    plans.dealt_with(made.id, 1234)
    plans.remove([gone.id])
    assert not plans.load()[0].both
    found = json.loads(json.dumps(plans.give()))
    assert plans.load()[0].both and found["stopped"] == [gone.id]
    [one] = found["plans"]
    assert not {"both", "round", "cuts"} & set(one) and one["last"] == 1234
    new, stopped = plans.read_given(found)
    assert plans.news(new, stopped) == ((), ())
    for file in ("plans.json", "plans-stopped.json"):
        (home / file).unlink()
    assert plans.news(new, stopped) == (new, ())
    plans.take(new, stopped)
    assert plans.load() == (replace(made, last=1234, both=True),) and plans.stopped() == (gone.id,)


def in_the_future():
    return datetime(2100, 1, 1).timestamp()


def test_what_was_stopped_there_stops_here_and_never_comes_back():
    made = plans.add(Plan(HOURS, (PHONE,), periods=((600, 660),)))
    old = given()
    new, gone = plans.read_given(given(stopped=[made.id]))
    assert plans.news(new, gone) == ((), plans.load())
    plans.take(new, gone)
    assert plans.load() == ()
    plans.take(*plans.read_given(old))
    assert plans.load() == (), "an old link does not bring it back"


def test_a_cut_that_the_phone_has_made_is_not_made_again():
    made = plans.add(Plan(HOURS, (PHONE,), periods=((600, 660),)))
    one = given()["plans"][0]
    plans.take(*plans.read_given({"plans": [one | {"last": 5000}], "stopped": []}))
    assert plans.load()[0].last == 5000
    plans.take(*plans.read_given({"plans": [one], "stopped": []}))
    assert plans.load()[0].last == 5000 and plans.load()[0].id == made.id


@pytest.mark.parametrize("change", [
    {"keys": []}, {"keys": ["FF:FF:FF:FF:FF:FF"]}, {"keys": ["x"]}, {"keys": [PHONE.lower()]}, {"id": ""}, {"id": 5}, {"id": "x" * 99},
    {"kind": "x"}, {"periods": [[1, 1]]}, {"periods": []}, {"unknown": 1}, {"days": [True]}, {"last": "x"},
    {"length": 5.5}, {"length": True}, {"person": 1}, {"sure": "yes"}, {"random": 0}, {"times": 2.0},
])  # fmt: skip
def test_a_link_that_somebody_made_up(change):
    plans.add(Plan(HOURS, (PHONE,), periods=((600, 660),)))
    one = given()["plans"][0]
    assert plans.read_given({"plans": [one], "stopped": []})
    assert code(lambda: plans.read_given({"plans": [one | change], "stopped": []})) == "plans_damaged"


@pytest.mark.parametrize("found", [None, [], {}, {"plans": 5, "stopped": []}, {"plans": [], "stopped": [5]}, {"plans": [], "stopped": ["x"] * 101}])
def test_a_damaged_link(found):
    assert code(lambda: plans.read_given(found)) == "plans_damaged"


def test_no_more_than_fit():
    plans.add(Plan(HOURS, (PHONE,), periods=((600, 660),)))
    one = given()["plans"][0]
    many = {"plans": [one | {"id": f"n{n}"} for n in range(plans.MOST_PLANS)], "stopped": []}
    assert code(lambda: plans.take(*plans.read_given(many))) == "plans_many" and len(plans.load()) == 1


@pytest.mark.parametrize("ahead", [-90, 0, 90])
def test_whoever_comes_second_changes_nothing(control, fake, pace, ahead):
    """The clock of the phone may be a little different, and so may the end that it has chosen."""
    end = pace.clock() + 30 * MINUTE
    assert control.cut_until((PHONE,), end + ahead)
    before, asked = json.dumps(fake.rules), len(fake.log)
    assert control.cut_until((PHONE,), end) == ""
    assert json.dumps(fake.rules) == before
    assert {path for method, path, _ in fake.log[asked:] if method == "POST"} == {"/api/system/user_login", "/api/system/user_logout"}


def test_what_is_over_does_not_come_back_from_the_phone():
    plans.add(Plan(REPEAT, (PHONE,), at=in_the_future(), length=5, times=2, gap=5, again=False))
    plans.add(Plan(ONCE, (PHONE,), at=in_the_future(), length=5))
    found = given()
    for one in found["plans"]:
        one |= {"at": 1_772_474_400, "id": "old" + one["kind"]}
    assert plans.news(*plans.read_given(found)) == ((), ())


@pytest.mark.parametrize("change", [{"at": float("nan")}, {"at": 1e300}, {"last": -1}, {"periods": [[0, 99999]]}, {"periods": [[-1, 5]]}])
def test_numbers_that_cannot_be_are_refused(change):
    plans.add(Plan(HOURS, (PHONE,), periods=((600, 660),)))
    one = given()["plans"][0]
    assert code(lambda: plans.read_given({"plans": [one | change], "stopped": []})) == "plans_damaged"
