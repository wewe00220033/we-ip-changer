"""Hours that come back every week, together with cuts; the guest network; the DNS of the home."""

import socket
import threading
import time
from datetime import datetime, timedelta

import pytest
from fake_router import MADE_UP, PC, PHONE, TV
from test_devices import DAY, HOUR, MINUTE, control, problem  # noqa: F401

from we_ip_changer import cli, homenet, household, i18n
from we_ip_changer.daily import EVERY_DAY, NEVER, Daily, read
from we_ip_changer.devices import DAILY, DEVICE, HOME, Rule, cut_rule, daily_rule
from we_ip_changer.errors import AppError
from we_ip_changer.routers.huawei_hg630 import rule_data

NIGHT = Daily(22 * 60, 6 * 60)
LATE = Daily(23 * 60, 7 * 60)
MONDAY = datetime(2026, 3, 2)
WEEKDAYS = True, True, True, True, False, False, True  # nights before a school day
WLAN, LAN = "/api/ntwk/wlan_ssids", "/api/ntwk/lan_server"


def off(fake, mac, moment):
    return not fake.allows(mac, moment)


def names(fake):
    return {rule["RuleName"]: {d["MACAddress"] for d in rule["Devices"]} for rule in fake.rules}


# --- the hours themselves ---------------------------------------------------------------


@pytest.mark.parametrize("daily", [
    NIGHT, Daily(0, 6 * 60), Daily(20 * 60, 0), Daily(23 * 60 + 59, 1), Daily(6 * 60 + 1, 6 * 60),
    *(Daily(start, end, days) for start, end in ((1320, 360), (0, 360), (1200, 0))
      for days in (WEEKDAYS, (False,) * 6 + (True,), (True,) + (False,) * 6)),
])  # fmt: skip
def test_the_router_keeps_exactly_these_hours(fake, daily):
    """Every minute of two weeks, against a plain reading of what the user asked for."""
    assert daily.possible and read(str(daily)) == daily
    assert fake.change_rule("create", rule_data(daily_rule([PHONE], daily))) == 0
    wanted = set()
    for day in range(-1, 15):
        if daily.days[day % 7]:
            begin = MONDAY + timedelta(days=day, minutes=daily.start)
            length = (daily.end - daily.start) % (24 * 60)
            wanted.update(begin + timedelta(minutes=n) for n in range(length))
    for minute in range(14 * 24 * 60):
        now = MONDAY + timedelta(minutes=minute)
        last_minute = (now.hour, now.minute) == (23, 59)  # no rule can allow this one
        assert off(fake, PHONE, now) == (now in wanted) or last_minute, now
        assert daily.off_at(now) == (now in wanted), now


@pytest.mark.parametrize("daily", [
    Daily(14 * 60, 17 * 60), Daily(0, 0), Daily(600, 600), Daily(1320, 360, (False,) * 7), Daily(0, 1439), Daily(1, 2),
])  # fmt: skip
def test_what_does_not_fit_in_a_rule(daily):
    assert not daily.possible and read(str(daily)) is None


@pytest.mark.parametrize("minutes", [-120, -60, 60, 120, 180, 0])
@pytest.mark.parametrize("daily", [NIGHT, Daily(1320, 360, WEEKDAYS), Daily(30, 0, WEEKDAYS)])
def test_another_time_zone_means_the_same_moments(daily, minutes):
    moved = daily.shifted(minutes)
    assert moved.shifted(-minutes) == daily
    if not (daily.possible and moved.possible):
        return
    for minute in range(7 * 24 * 60):
        now = MONDAY + timedelta(minutes=minute)
        assert moved.off_at(now + timedelta(minutes=minutes)) == daily.off_at(now)


@pytest.mark.parametrize("name", [
    "weip-daily-1400-1700-1111111", "weip-daily-2260-0600-1111111", "weip-daily-2200-0600-111111", "weip-daily-",
    "weip-dev-open-daily-1400-1700-1111111", "weip-dev-open-", "weip-", "weip-dev-opendaily-2200-0600-1111111",
    "x-weip-daily-2200-0600-1111111", "weip-daily-2200-0600-1111111-daily-2200-0600-1111111",
])  # fmt: skip
def test_other_names_are_somebody_elses(name):
    assert Rule("", name, (), ()).kind is None


def test_the_names_that_both_programs_use():
    end = datetime(2026, 3, 3, 1, 30)
    assert daily_rule([PHONE], NIGHT).name == "weip-daily-2200-0600-1111111"
    rule = cut_rule(HOME, [PHONE], MONDAY, end, Daily(1320, 360, WEEKDAYS))
    assert rule.name == "weip-home-202603030130-daily-2200-0600-1111001" and len(rule.name) <= 64
    assert (rule.kind, rule.until, rule.daily) == (HOME, end, Daily(1320, 360, WEEKDAYS))
    plain = cut_rule(DEVICE, [PHONE], MONDAY, None)
    assert (plain.name, plain.kind, plain.until, plain.daily) == ("weip-dev-open", DEVICE, None, None)


# --- on the router ------------------------------------------------------------------------


@pytest.fixture
def evening(control, fake, pace, monkeypatch):  # noqa: F811
    """Monday at 20:00, by a clock that the tests move."""
    start = datetime(2026, 3, 2, 20).timestamp() - pace.time
    monkeypatch.setattr(pace, "clock", lambda: start + pace.time)
    fake.now = lambda: datetime.fromtimestamp(pace.clock()) + fake.clock_error
    return control


def test_hours_for_a_person_with_the_computer_off(evening, fake):
    household.rename([PHONE, TV], "Sam")
    home = evening.set_daily([PHONE, TV], NIGHT)
    assert names(fake) == {"weip-daily-2200-0600-1111111": {PHONE, TV}}
    assert home.row(PHONE).daily == NIGHT and not home.row(PHONE).resting and not home.row(PHONE).cut
    for day in range(10):
        late = MONDAY + timedelta(days=day, hours=23)
        assert fake.offline(late) == fake.offline(late + 5 * HOUR) == {PHONE, TV}
        assert fake.offline(late - 2 * HOUR) == fake.offline(late + 8 * HOUR) == set()


def test_it_shows_that_the_hours_are_now(evening, pace):
    evening.set_daily([PHONE], NIGHT)
    pace.sleep(3 * 3600)
    row = evening.look().row(PHONE)
    assert row.resting and not row.cut and evening.look().to_dict()["devices"][1]["daily"]
    pace.sleep(8 * 3600)
    assert not evening.look().row(PHONE).resting


def test_a_cut_goes_first_and_the_hours_come_back(evening, fake, pace):
    evening.set_daily([PHONE], NIGHT)
    home = evening.cut([PHONE], HOUR)
    assert names(fake) == {"weip-dev-202603022100-daily-2200-0600-1111111": {PHONE}}
    assert home.row(PHONE).cut and home.row(PHONE).daily == NIGHT and home.row(PHONE).other_rule is None
    start = MONDAY + timedelta(hours=20)
    # Even if this program never runs again this week: the cut ends, and the hours are kept.
    assert off(fake, PHONE, start + 59 * MINUTE) and not off(fake, PHONE, start + 61 * MINUTE)
    for day in range(6):
        assert off(fake, PHONE, start + day * DAY + 3 * HOUR)
    pace.sleep(3700)
    assert evening.is_due()
    evening.catch_up()
    assert names(fake) == {"weip-daily-2200-0600-1111111": {PHONE}} and not evening.is_due()


def test_restoring_ends_only_the_cut(evening, fake):
    evening.set_daily([PHONE, TV], NIGHT)
    evening.cut([PHONE, TV], None)
    evening.restore([PHONE])
    assert names(fake) == {"weip-daily-2200-0600-1111111": {PHONE},
                           "weip-dev-open-daily-2200-0600-1111111": {TV}}  # fmt: skip
    evening.restore_all()
    assert names(fake) == {"weip-daily-2200-0600-1111111": {PHONE, TV}}


@pytest.mark.parametrize("everyone", [False, True])
def test_the_whole_home_with_different_hours(evening, fake, pace, everyone):
    evening.set_daily([PHONE], NIGHT)
    evening.set_daily([TV], LATE)
    home = (evening.cut_all if everyone else evening.cut_others)(HOUR)
    out = {PHONE, TV, MADE_UP} | ({PC} if everyone else set())
    assert fake.offline() == out and home.cut and home.left_out == () and home.all_cut == everyone
    assert len(fake.rules) == 3 and all(rule["RuleName"].startswith("weip-home-") for rule in fake.rules)
    pace.sleep(3700)
    evening.catch_up()
    hours = {"weip-daily-2200-0600-1111111": {PHONE}, "weip-daily-2300-0700-1111111": {TV}}
    assert names(fake) == hours
    evening.cut_others(None)
    evening.restore_others()
    assert names(fake) == hours


def test_the_whole_home_twice_keeps_the_hours_of_who_is_left_out(evening, fake):
    evening.set_daily([PHONE], NIGHT)
    evening.cut_others(None)
    household.protect([PHONE], True)
    evening.cut_others(HOUR)
    assert names(fake) == {"weip-daily-2200-0600-1111111": {PHONE}, "weip-home-202603022100": {TV, MADE_UP}}


def test_hours_behind_a_cut_that_is_under_way(evening, fake):
    evening.cut_others(2 * HOUR)
    evening.set_daily([PHONE], NIGHT)
    assert names(fake) == {"weip-home-202603022200": {TV, MADE_UP},
                           "weip-home-202603022200-daily-2200-0600-1111111": {PHONE}}  # fmt: skip
    evening.set_daily([TV], NIGHT)  # joins, and nobody is lost
    assert names(fake)["weip-home-202603022200-daily-2200-0600-1111111"] == {PHONE, TV}
    evening.set_daily([PHONE, TV], None)
    assert names(fake) == {"weip-home-202603022200": {TV, MADE_UP, PHONE}}
    evening.restore_others()
    assert fake.rules == []


def test_changing_and_removing(evening, fake):
    evening.set_daily([PHONE, TV], NIGHT)
    evening.set_daily([PHONE], LATE)
    assert names(fake) == {"weip-daily-2200-0600-1111111": {TV}, "weip-daily-2300-0700-1111111": {PHONE}}
    evening.set_daily([TV], None)
    evening.set_daily([PHONE], None)
    evening.set_daily([PHONE], None)
    assert fake.rules == []


def test_guests_and_hours_do_not_mix(evening, fake):
    evening.set_daily([PHONE], NIGHT)
    assert problem(lambda: evening.welcome([PHONE], HOUR)) == "guest_daily"
    evening.welcome([TV], HOUR)
    before = names(fake)
    assert problem(lambda: evening.set_daily([TV], NIGHT)) == "daily_guest"
    assert names(fake) == before


def test_own_devices_need_a_second_yes(evening, fake):
    assert problem(lambda: evening.set_daily([PC], NIGHT)) == "device_guarded" and fake.rules == []
    evening.set_daily([PC], NIGHT, sure=True)
    evening.set_daily([PC], None)  # giving the internet back never does
    assert fake.rules == []


def test_the_watcher_leaves_the_line_alone_during_own_hours(evening, pace):
    evening.set_daily([PC], NIGHT, sure=True)
    assert household.cuts().own_since is None
    pace.sleep(3 * 3600)
    evening.look()
    assert household.cuts().own_since
    pace.sleep(8 * 3600)
    evening.look()
    assert household.cuts().own_since is None


@pytest.mark.parametrize("minutes, name", [(0, "2200-0600"), (3, "2200-0600"), (-60, "2100-0500"), (120, "0000-0800")])
def test_a_router_in_another_time_zone(evening, fake, minutes, name):
    fake.clock_error = timedelta(minutes=minutes)
    home = evening.set_daily([PHONE], NIGHT)
    assert list(names(fake)) == [f"weip-daily-{name}-1111111"]
    assert home.hours(home.row(PHONE)) == NIGHT


def test_what_the_router_cannot_do_is_refused(evening, fake):
    assert problem(lambda: evening.set_daily([PHONE], Daily(840, 1020))) == "daily_midnight"
    fake.clock_error = timedelta(minutes=-60)  # there it would end at 23:00
    assert problem(lambda: evening.set_daily([PHONE], Daily(1320, 0))) == "daily_clock"
    fake.clock_error, fake.clock_status = timedelta(), "Unsynchronized"
    assert problem(lambda: evening.set_daily([PHONE], NIGHT)) == "router_clock_wrong"
    assert fake.rules == []


# --- the clocks go forward and back -------------------------------------------------------


@pytest.fixture
def clocks(evening, fake, monkeypatch):
    """`clocks(60)` is summer time here, on this computer only. The router's clock never has it."""
    def go(minutes):
        fake.clock_error = timedelta(minutes=-minutes)
        monkeypatch.setattr(evening, "_utc", lambda: 120 + minutes)

    go(0)
    return go


def test_daily_hours_stay_the_same_when_the_clocks_change(evening, fake, clocks):
    said = []
    evening.emit = lambda key, **_: said.append(key)
    evening.set_daily([PHONE], Daily(1320, 360, WEEKDAYS))
    assert not evening.is_due()
    for minutes, name in ((60, "2100-0500"), (0, "2200-0600"), (60, "2100-0500")):
        clocks(minutes)
        assert evening.is_due(), "the watcher looks by itself"
        evening.catch_up()
        assert names(fake) == {f"weip-daily-{name}-1111001": {PHONE}} and not evening.is_due()
        home = evening.look()
        assert home.hours(home.row(PHONE)) == Daily(1320, 360, WEEKDAYS) and not home.row(PHONE).drifted
        assert names(fake) == {f"weip-daily-{name}-1111001": {PHONE}}, "only once"
    assert said.count("hours_moved") == 3 and "hours_not_moved" not in said


def test_days_move_too_when_hours_pass_midnight(evening, fake, clocks):
    evening.set_daily([PHONE], Daily(0, 360, (True,) + (False,) * 6))
    clocks(60)
    home = evening.look()
    assert list(names(fake)) == ["weip-daily-2300-0500-0000001"], "Sunday there"
    assert home.hours(home.row(PHONE)) == Daily(0, 360, (True,) + (False,) * 6), "already in this list"


def test_each_kind_of_hours_and_each_device(evening, fake, clocks):
    """The new hours of one device are the old ones of another."""
    evening.set_daily([PHONE], NIGHT)
    evening.set_daily([TV], Daily(1260, 300))
    evening.set_daily([PC], NIGHT, sure=True)
    clocks(60)
    evening.look()
    assert names(fake) == {"weip-daily-2100-0500-1111111": {PHONE, PC}, "weip-daily-2000-0400-1111111": {TV}}
    evening.look()
    assert set(names(fake)) == {"weip-daily-2100-0500-1111111", "weip-daily-2000-0400-1111111"}


def test_the_phone_was_first(evening, fake, clocks):
    evening.set_daily([PHONE], NIGHT)
    clocks(60)
    before = household.hours()
    evening.look()
    household.note_hours(before)  # as in another program, which has not looked yet
    for _ in range(2):
        evening.look()
        assert list(names(fake)) == ["weip-daily-2100-0500-1111111"]
    clocks(0)
    evening.look()
    assert list(names(fake)) == ["weip-daily-2200-0600-1111111"]


def test_a_cut_ends_before_the_hours_move(evening, fake, clocks, pace):
    evening.set_daily([PHONE], NIGHT)
    evening.cut([PHONE], HOUR)
    clocks(60)
    home = evening.look()
    assert list(names(fake)) == ["weip-dev-202603022100-daily-2200-0600-1111111"] and not home.row(PHONE).drifted
    evening.restore([PHONE])
    assert list(names(fake)) == ["weip-daily-2100-0500-1111111"]


def test_hours_that_do_not_fit_on_the_other_clock(evening, fake, clocks):
    evening.set_daily([PHONE], Daily(1320, 30))
    clocks(60)
    home = evening.look()
    assert list(names(fake)) == ["weip-daily-2200-0030-1111111"], "still as it was"
    assert home.row(PHONE).drifted and not evening.is_due() and evening.follow(home).row(PHONE).drifted
    clocks(0)
    assert not evening.look().row(PHONE).drifted
    clocks(60)
    evening.look()
    home = evening.set_daily([PHONE], Daily(1380, 90))  # the user wants exactly what the router has
    assert not home.row(PHONE).drifted and home.hours(home.row(PHONE)) == Daily(1380, 90)


@pytest.mark.parametrize("minutes", [15, -15, 180, 600, -300])
def test_a_wrong_clock_moves_nothing(evening, fake, clocks, minutes):
    evening.set_daily([PHONE], NIGHT)
    clocks(minutes)
    assert not evening.look().row(PHONE).drifted
    assert list(names(fake)) == ["weip-daily-2200-0600-1111111"]
    clocks(60)
    evening.look()  # and what was meant is still known
    assert list(names(fake)) == ["weip-daily-2100-0500-1111111"]


def test_a_router_without_the_time_waits(evening, fake, clocks):
    evening.set_daily([PHONE], NIGHT)
    clocks(60)
    fake.clock_status = "Unsynchronized"
    evening.look()
    assert list(names(fake)) == ["weip-daily-2200-0600-1111111"] and evening.is_due()
    fake.clock_status = "Synchronized"
    evening.catch_up()
    assert list(names(fake)) == ["weip-daily-2100-0500-1111111"] and not evening.is_due()


def test_a_router_that_does_not_listen_is_asked_again(evening, fake, clocks, monkeypatch):
    evening.set_daily([PHONE], NIGHT)
    clocks(60)
    with monkeypatch.context() as broken:
        broken.setattr(evening, "_take_over", lambda *_: (_ for _ in ()).throw(AppError("cut_unconfirmed")))
        home = evening.look()  # the list itself is fine
        assert home.row(PHONE).drifted and evening.is_due()
        evening.follow(home)
    assert list(names(fake)) == ["weip-daily-2200-0600-1111111"]
    evening.catch_up()
    assert list(names(fake)) == ["weip-daily-2100-0500-1111111"] and not evening.look().row(PHONE).drifted


def test_the_open_list_writes_nothing(evening, fake, clocks):
    evening.set_daily([PHONE], NIGHT)
    home = evening.look()
    clocks(60)
    evening.follow(home)
    assert list(names(fake)) == ["weip-daily-2200-0600-1111111"] and evening.is_due()


@pytest.mark.parametrize("damage", ["", "[]", "{", '{"utc": 120, "seen": {"a": 1}}', '{"utc": null, "seen": {}}'])
def test_damaged_notes_count_as_unknown(evening, fake, clocks, damage, home):
    evening.set_daily([PHONE], NIGHT)
    (home / "hours.json").write_text(damage)
    clocks(60)
    evening.look()
    assert list(names(fake)) == ["weip-daily-2200-0600-1111111"], "nobody knows what was meant"
    clocks(0)
    evening.look()
    assert list(names(fake)) == ["weip-daily-2300-0700-1111111"]


def test_no_notes_without_hours(evening, home):
    evening.look()
    assert not (home / "hours.json").exists() and not evening.is_due()
    evening.set_daily([PHONE], NIGHT)
    evening.set_daily([PHONE], None)
    assert household.hours().seen == {} and not evening.is_due()


def test_the_time_zone_of_this_computer(evening, monkeypatch):
    """Whatever it is, here and in every month: the same as the system says."""
    for month in range(1, 13):
        moment = datetime(2027, month, 10, 12).timestamp()
        monkeypatch.setattr(evening.pace, "clock", lambda moment=moment: moment)
        assert evening._utc() == time.localtime(moment).tm_gmtoff // 60


def test_a_full_router_loses_nothing(evening, fake):
    evening.set_daily([PHONE], NIGHT)
    fake.max_rules = 1
    evening.cut([PHONE], HOUR)  # takes the place of its own rule
    evening.restore([PHONE])
    evening.set_daily([PHONE], LATE)
    assert names(fake) == {"weip-daily-2300-0700-1111111": {PHONE}}
    assert problem(lambda: evening.set_daily([TV], NIGHT)) == "rules_full"
    assert names(fake) == {"weip-daily-2300-0700-1111111": {PHONE}}


@pytest.mark.parametrize("lost", ["lost_replies", "lost_requests"])
def test_a_lost_answer(evening, fake, lost):
    getattr(fake, lost).append("create")
    if lost == "lost_replies":
        evening.set_daily([PHONE], NIGHT)
        assert names(fake) == {"weip-daily-2200-0600-1111111": {PHONE}}
    else:
        assert problem(lambda: evening.set_daily([PHONE], NIGHT)) == "cut_unconfirmed" and fake.rules == []


def test_a_forgotten_device_with_hours_stays_in_sight(evening, fake):
    evening.set_daily([PHONE], NIGHT)
    fake.hosts = [h for h in fake.hosts if h["MACAddress"] != PHONE]
    household.forget([PHONE])
    assert evening.look().row(PHONE).daily == NIGHT


def test_the_one_minute_of_a_cut_is_not_added_twice():
    rule = cut_rule(DEVICE, [PHONE], MONDAY, None, NIGHT)
    assert rule.week == (NEVER,) * 7 and rule.kind != DAILY
    assert EVERY_DAY == NIGHT.days


# --- the guest network ----------------------------------------------------------------------


def test_the_guest_network_is_only_switched(control, fake):  # noqa: F811
    before = dict(fake.guest)
    assert control.switch_guest_wifi(True).on
    assert fake.guest == before | {"Enable": True}
    assert not control.switch_guest_wifi(False).on
    assert fake.guest == before and fake.count(WLAN) == 2
    control.switch_guest_wifi(False)
    assert fake.count(WLAN) == 2 and fake.session is None
    assert "guest-key-1" not in repr(control.guest_wifi())


@pytest.mark.parametrize("mode, key, code", [
    ("None", "", "guest_wifi_open"), ("Basic", "guest-key-1", "guest_wifi_weak"), ("11i", "short", "guest_wifi_weak"),
    ("11i", "", "guest_wifi_weak"),
])  # fmt: skip
def test_a_guest_network_for_everybody_is_never_turned_on(control, fake, mode, key, code):  # noqa: F811
    fake.guest |= {"SecMode": mode, "WpaPreSharedKey": key}
    assert problem(lambda: control.switch_guest_wifi(True)) == code
    assert fake.count(WLAN) == 0
    fake.guest["Enable"] = True  # but it can be turned off
    assert not control.switch_guest_wifi(False).on and fake.guest["SecMode"] == mode


def test_a_guest_network_that_became_open_is_turned_off_again(control, fake):  # noqa: F811
    fake.fault = "opens"
    assert problem(lambda: control.switch_guest_wifi(True)) == "guest_wifi_unconfirmed"
    assert not fake.guest["Enable"]


def test_a_guest_network_that_did_not_listen(control, fake):  # noqa: F811
    fake.fault = "ignored"
    assert problem(lambda: control.switch_guest_wifi(True)) == "guest_wifi_unconfirmed"
    fake.fault = "no answer"
    assert control.switch_guest_wifi(True).on  # it did, only the answer was lost
    fake.guest = {}
    assert control.guest_wifi() is None and problem(lambda: control.switch_guest_wifi(True)) == "guest_wifi_none"


# --- the DNS ------------------------------------------------------------------------------------


@pytest.fixture
def answering(monkeypatch):
    asked = []
    monkeypatch.setattr(homenet, "answers", lambda server: asked.append(server) or True)
    return asked


def test_a_protective_dns_and_back(control, fake, answering):  # noqa: F811
    before = dict(fake.lan)
    assert control.home_dns().choice is None
    assert control.set_home_dns("cloudflare").choice == "cloudflare"
    assert fake.lan == before | {"DNSServerone": "1.1.1.3", "DNSServertwo": "1.0.0.3"}
    assert control.set_home_dns("adguard").choice == "adguard"
    assert control.set_home_dns(None).choice is None
    assert fake.lan == before  # not AdGuard's predecessor, but what the user had
    writes = fake.count(LAN)
    control.set_home_dns(None)
    assert fake.count(LAN) == writes == 3
    assert not any(path == "/api/ntwk/wan" and method == "POST" for method, path, _ in fake.log)


def test_the_router_chooses_when_nothing_is_known(control, fake, answering):  # noqa: F811
    fake.lan |= {"DNSServerone": "1.1.1.3", "DNSServertwo": "1.0.0.3"}  # set by the phone
    assert control.set_home_dns(None).automatic and fake.lan["dnsmode"] == "true"
    control.set_home_dns("opendns")
    assert fake.lan["dnsmode"] == "false"
    assert control.set_home_dns(None).automatic


def test_a_silent_server_is_never_chosen(control, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(homenet, "answers", lambda server: False)
    assert problem(lambda: control.set_home_dns("cloudflare")) == "dns_silent" and fake.log == []


def test_dns_that_goes_wrong(control, fake, answering):  # noqa: F811
    before = dict(fake.lan)
    fake.fault = "breaks"
    assert problem(lambda: control.set_home_dns("cloudflare")) == "dns_unconfirmed"
    assert fake.lan == before
    fake.fault = "ignored"
    assert problem(lambda: control.set_home_dns("cloudflare")) == "dns_unconfirmed" and fake.lan == before
    fake.fault = "no answer"
    assert control.set_home_dns("cloudflare").choice == "cloudflare"
    fake.lan["ServerEnable"] = False
    assert problem(lambda: control.set_home_dns("adguard")) == "dns_unused"


@pytest.mark.parametrize("damage", ["{", "[]", '{"servers": ["1.1.1.1"]}', '{"servers": 5}'])
def test_a_damaged_note_counts_as_unknown(control, damage):  # noqa: F811
    household._write(household._dns_file(), {})
    household._dns_file().write_text(damage)
    assert household.dns_before() is None


@pytest.mark.parametrize("flags, answers, good", [(0x80, 1, True), (0x83, 0, False), (0x83, 1, False), (0x80, 0, False), (None, 0, False)])
def test_asking_a_server(flags, answers, good):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
        server.bind(("127.0.0.1", 0))
        server.settimeout(2)

        def reply():
            question, sender = server.recvfrom(512)
            head = question[:2] + bytes([0x81, flags or 0]) + question[4:6] + bytes([0, answers]) + bytes(4)
            if flags is not None:
                server.sendto(head + question[12:], sender)

        thread = threading.Thread(target=reply)
        thread.start()
        assert homenet.answers("127.0.0.1", server.getsockname()[1], timeout=0.3) == good
        thread.join()




def test_the_command_line_shows_the_hours(evening, fake, pace, capsys, monkeypatch):
    monkeypatch.setattr(cli, "Service", lambda say: evening.service)
    evening.set_daily([PHONE], NIGHT)
    cli.main(["devices"])
    assert i18n.text("device_daily", start="22:00", end="06:00") in capsys.readouterr().out
    pace.sleep(3 * 3600)
    cli.main(["devices"])
    assert i18n.text("device_resting", start="22:00", end="06:00") in capsys.readouterr().out
