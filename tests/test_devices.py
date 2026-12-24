"""Cutting the internet, against a router that follows its rules on a clock of its own."""

import json
from datetime import datetime, timedelta

import pytest
from fake_router import GUEST, MADE_UP, PC, PC_IP, PHONE, TV, WAN_ID, host, real_wans

from we_ip_changer import cli, config, credentials, history, household, i18n, network, watcher
from we_ip_changer.control import Control, shape
from we_ip_changer.devices import NEVER, cut_rule, end_of, mac_key, week_until
from we_ip_changer.errors import AppError
from we_ip_changer.service import Service

RULES, WAN = "/api/ntwk/macfilter", "/api/ntwk/wan"
MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)


@pytest.fixture
def control(linked, emitted, pace, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    return Control(Service(emitted, pace))


def problem(action):
    with pytest.raises(AppError) as caught:
        action()
    return caught.value.code


def offline_minutes(fake, mac, start, days=7):
    """Every minute without internet in the days after `start`."""
    moments = (start + timedelta(minutes=n) for n in range(days * 24 * 60))
    return [m for m in moments if not fake.allows(mac, m)]


# --- the times in a rule --------------------------------------------------------------


LENGTHS = MINUTE, 5 * MINUTE, 3 * HOUR, 4 * HOUR, 12 * HOUR, DAY, 2.5 * DAY, 6 * DAY
STARTS = "2026-03-02 20:00:00", "2026-03-04 23:57:30", "2026-03-08 00:00:00", "2026-12-31 23:59:59"


@pytest.mark.parametrize("length", LENGTHS)
@pytest.mark.parametrize("start", STARTS)
def test_a_timed_cut_covers_exactly_its_time(fake, start, length):
    start = datetime.fromisoformat(start)
    end = end_of(start, length)
    assert end >= start + length or end.date() - start.date() == 6 * DAY
    assert end - start - length <= 2 * MINUTE
    fake.hosts, week = [host(PHONE, "", "")], week_until(start, end)
    from we_ip_changer.routers.huawei_hg630 import rule_data

    assert fake.change_rule("create", rule_data(cut_rule("dev", [PHONE], start, end))) == 0
    now = start
    while now < end:  # offline all the time, except the one minute that a rule must allow
        assert not fake.allows(PHONE, now) or (now.hour * 60 + now.minute) == NEVER[0]
        now += MINUTE
    same_week = (end + timedelta(minutes=n) for n in range(int((start + 6 * DAY - end) / MINUTE)))
    for now in same_week:  # and the router ends it by itself
        assert fake.allows(PHONE, now) or (now.hour, now.minute) == (23, 59)
    assert len(week) == 7


def test_addresses_in_any_spelling():
    assert mac_key("00-00-5e-00-53-01") == mac_key("00005E005301") == PC
    assert mac_key("192.168.1.7") == mac_key(None) == mac_key("") == ""


# --- one device --------------------------------------------------------------------------


def test_the_list(control, fake):
    home = control.look()
    assert [r.name for r in home.rows] == ["desktop", "phone", "tv", MADE_UP]
    assert [r.mine for r in home.rows] == [True, False, False, False]
    assert [r.device.made_up_mac for r in home.rows] == [False, False, False, True]
    assert home.row(TV).device.source == "Static" and home.row(PHONE).device.lease == 7260
    assert fake.session is None
    assert not any(method == "POST" and path == RULES for method, path, _ in fake.log)


def test_the_router_ends_a_timed_cut_while_the_computer_is_off(control, fake, pace):
    """The owner cuts a phone, turns the computer off and leaves until the next evening."""
    control.cut([PHONE], 2 * HOUR)
    assert fake.offline() == {PHONE}
    sent = len(fake.log)
    pace.time += 119 * 60
    assert fake.offline() == {PHONE}
    pace.time += 60
    assert fake.offline() == set()
    assert len(fake.log) == sent, "nothing was asked from the computer"
    # The next evening the program opens and deletes the rule, so next Monday is free too.
    pace.time += 24 * 3600
    assert control.is_due()
    control.catch_up()
    assert fake.rules == [] and not control.is_due()
    assert offline_minutes(fake, PHONE, fake.now(), 8) == []


def test_a_cut_past_midnight(control, fake, pace):
    control.cut([PHONE], 6 * HOUR)
    for hours, cut in ((3, True), (4.5, True), (5.9, True), (6.1, False), (30, False)):
        assert (PHONE in fake.offline(datetime.fromtimestamp(pace.clock()) + hours * HOUR)) == cut


def test_the_routers_clock_counts(control, fake, pace):
    fake.clock_error = -3 * HOUR
    home = control.cut([PHONE], HOUR)
    assert home.end(home.row(PHONE).cut) == datetime.fromtimestamp(pace.clock()) + HOUR
    pace.time += 59 * 60
    assert fake.offline() == {PHONE}
    pace.time += 60
    assert fake.offline() == set() and control.is_due()


def test_restoring_before_the_time(control, fake):
    control.cut([PHONE], DAY)
    home = control.restore([PHONE])
    assert fake.rules == [] and home.row(PHONE).cut is None and not control.is_due()


def test_an_open_cut_stays(control, fake, pace):
    home = control.cut([PHONE], None)
    assert home.row(PHONE).cut.until is None and not control.is_due()
    left = 7 * 24 * 60 - len(offline_minutes(fake, PHONE, fake.now()))
    assert left == 7, "one minute a day"
    pace.time += 30 * 24 * 3600
    assert control.look().row(PHONE).cut and not control.is_due()


def test_changing_the_length_replaces_the_rule(control, fake):
    control.cut([PHONE], None)
    control.cut([PHONE], HOUR)
    assert len(fake.rules) == 1 and control.look().row(PHONE).cut.until


def test_cuts_with_the_same_end_share_a_rule(control, fake):
    control.cut([PHONE], None)
    control.cut([TV], None)
    assert len(fake.rules) == 1 and fake.offline() == {PHONE, TV}
    control.restore([PHONE])
    assert fake.offline() == {TV}


def test_own_and_protected_devices_need_a_second_yes(control, fake):
    household.protect([PHONE], True)
    for key in (PC, PHONE):
        assert problem(lambda key=key: control.cut([key], HOUR)) == "device_guarded"
    assert fake.rules == []
    control.cut([PC], HOUR, sure=True)
    assert fake.offline() == {PC}


def test_a_wrong_clock_refuses_only_timed_cuts(control, fake):
    fake.clock_status = "Unsynchronized"
    assert problem(lambda: control.cut([PHONE], HOUR)) == "router_clock_wrong"
    assert fake.rules == []
    control.cut([PHONE], None)
    assert fake.offline() == {PHONE}


def test_a_wrong_clock_deletes_nothing(control, fake, pace):
    control.cut([PHONE], HOUR)
    fake.clock_status = "Unsynchronized"
    pace.time += 2 * 3600
    control.look()
    assert len(fake.rules) == 1


@pytest.mark.parametrize("length", [timedelta(seconds=30), timedelta(days=7), -HOUR])
def test_lengths_that_a_rule_cannot_hold(control, fake, length):
    assert problem(lambda: control.cut([PHONE], length)) == "cut_length"
    assert problem(lambda: control.cut_line(length)) == "cut_length"
    assert fake.rules == [] and fake.triggers == []


@pytest.mark.parametrize("lost", ["lost_replies", "lost_requests"])
@pytest.mark.parametrize("action", ["create", "delete"])
def test_a_lost_answer_is_checked_not_guessed(control, fake, lost, action):
    getattr(fake, lost).append(action)
    if (lost, action) == ("lost_requests", "create"):
        assert problem(lambda: control.cut([PHONE], HOUR)) == "cut_unconfirmed"
        assert fake.rules == []
        return
    control.cut([PHONE], HOUR)
    assert fake.offline() == {PHONE}
    control.restore([PHONE])
    assert fake.rules == []


def test_a_router_that_does_not_do_it_is_reported(control, fake):
    fake.ignored = ["create"]
    assert problem(lambda: control.cut([PHONE], HOUR)) == "cut_unconfirmed"
    fake.ignored = []
    control.cut([PHONE], HOUR)
    fake.ignored = ["delete"]
    assert problem(lambda: control.restore([PHONE])) == "restore_unconfirmed"


def test_a_full_router(control, fake):
    fake.max_rules = 0
    assert problem(lambda: control.cut([PHONE], HOUR)) == "rules_full"


def own_rule(fake, mac=TV, **changes):
    rule = {"ID": "InternetGatewayDevice.X_TimeRule.90.", "RuleName": "homework", "Enable": 1,
            "TimeMode": "0", "DailyFrom": "08:00", "DailyTo": "21:00",
            "Devices": [{"MACAddress": mac}]} | changes  # fmt: skip
    fake.rules.append(rule)
    return dict(rule)


def test_rules_made_on_the_routers_page_are_never_touched(control, fake, pace):
    before = own_rule(fake)
    assert control.look().row(TV).other_rule == "homework"
    assert problem(lambda: control.cut([TV], HOUR)) == "device_other_rule"
    assert control.cut_others(HOUR).left_out == ("tv",)
    pace.time += 2 * 3600
    control.catch_up()
    control.cut([PHONE], None)
    control.restore_all()
    assert fake.rules == [before]


def test_an_unreadable_rule_of_somebody_else_does_no_harm(control, fake):
    own_rule(fake, DailyFrom="?")
    control.cut([PHONE], HOUR)
    assert PHONE in fake.offline()


# --- what a real router showed ---------------------------------------------------------


def test_an_old_row_with_the_same_ip_is_not_this_computer(control, fake, monkeypatch):
    fake.hosts.append(host(GUEST, "old", PC_IP, active=False))
    assert [r.device.key for r in control.look().rows if r.mine] == [PC]
    # The card's own address counts, even when an IP address says otherwise.
    monkeypatch.setattr(network, "own_macs", lambda: {TV.replace(":", ""), "0A0000000001"})
    assert [r.device.key for r in control.look().rows if r.mine] == [TV]
    assert problem(lambda: control.cut([TV], HOUR)) == "device_guarded"


def test_the_cards_of_this_computer_are_readable():
    cards = network.own_macs()
    assert cards and all(mac_key(mac) for mac in cards)


def test_names_and_ports(control, fake):
    fake.hosts.append(host(GUEST, "given-by-itself", "192.168.1.20", port="LAN4", actual="Chosen"))
    home = control.look()
    assert home.row(GUEST).name == "Chosen" and home.row(GUEST).device.wired
    assert not home.row(PHONE).device.wired and home.row(PHONE).name == "phone"


def two_access_points(fake):
    """One phone on the router's Wi-Fi and, under another address, behind a second access point."""
    fake.hosts = [host(PC, "desktop", PC_IP), host(PHONE, "Phone-Wireless", "192.168.1.8"),
                  host(GUEST, "Phone-Ethernet", "192.168.1.20", port="LAN4", active=False),
                  host(TV, "tv", "192.168.1.9")]  # fmt: skip


def test_one_phone_in_two_rows(control, fake):
    two_access_points(fake)
    home = control.look()
    assert home.row(PHONE).looks_like == "Phone-Ethernet" and home.row(TV).looks_like is None
    control.cut([PHONE], None)
    assert fake.offline() == {PHONE}, "a likeness alone never cuts another device"
    control.restore([PHONE])
    household.rename([PHONE], "Kid")
    household.rename([GUEST], "kid")
    home = control.cut([PHONE], HOUR)
    assert fake.offline() == {PHONE, GUEST} and home.row(PHONE).looks_like is None
    control.restore([GUEST])
    assert fake.offline() == set() and fake.rules == []


def test_linking_two_rows(control, fake):
    two_access_points(fake)
    fake.hosts.append(host(MADE_UP, "third", "192.168.1.10"))
    household.rename([MADE_UP], "Phone-Wireless")  # the name that the link would take
    control.look().link(PHONE, GUEST)
    home = control.look()
    assert set(home.row(PHONE).mates) == {PHONE, GUEST} and home.row(MADE_UP).mates == (MADE_UP,)
    assert home.row(GUEST).name == home.row(PHONE).name == "Phone-Wireless 2"
    # A name that the user chose stays, whichever row it is on, and a group takes another row in.
    household.rename([PHONE, GUEST], "Kid")
    home.link(TV, GUEST)
    home = control.look()
    assert set(home.row(TV).mates) == {PHONE, GUEST, TV} and home.row(TV).name == "Kid"


def test_what_counts_as_alike(control, fake):
    def hint(**other):
        first = host(PHONE, "Galaxy", "192.168.1.8", actual="Kid-Wireless")
        fake.hosts = [host(PC, "desktop", PC_IP), first, host(GUEST, **{"ip": "192.168.1.20"} | other)]
        return control.look().row(PHONE).looks_like

    assert hint(name="galaxy", active=False, actual="Something-Ethernet") == "Something-Ethernet"
    assert hint(name="", active=False, actual="Kid-Ethernet") == "Kid-Ethernet"
    assert hint(name="Galaxy", active=True, actual="Other") is None, "both online: two of one model"
    assert hint(name="", active=False) is None and hint(name="tablet", active=False) is None


def test_who_a_cut_of_everyone_else_is_for(control, fake):
    fake.hosts.append(host(GUEST, "old", "192.168.1.20", active=False))
    household.protect([TV], True)
    assert {r.device.key for r in control.look().others} == {PHONE, MADE_UP, GUEST}
    control.cut_others(HOUR)
    assert fake.offline() == {PHONE, MADE_UP, GUEST}


def test_protecting_one_row_guards_the_other(control, fake):
    two_access_points(fake)
    household.rename([PHONE], "Mine")
    household.rename([GUEST], "Mine")
    household.protect([GUEST], True)
    assert problem(lambda: control.cut([PHONE], HOUR)) == "device_guarded"
    control.cut_others(HOUR)
    assert fake.offline() == {TV}


def test_the_right_line_among_those_of_a_real_router(control, fake):
    fake.extra_wans = real_wans()
    control.cut_line(None)
    assert fake.stay_down
    control.restore_line()
    assert not fake.stay_down


# --- everyone else -------------------------------------------------------------------------


def test_everyone_except_mine(control, fake, pace):
    household.protect([PHONE], True)
    home = control.cut_others(3 * HOUR)
    assert fake.offline() == {TV, MADE_UP} and len(fake.rules) == 1
    fake.hosts.append(host(GUEST, "guest", "192.168.1.20"))
    home = control.look()
    assert home.outside == ("guest",) and home.row(GUEST).new
    pace.time += 3 * 3600
    assert fake.offline() == set()


def test_restoring_everyone_else_keeps_a_single_cut(control, fake):
    control.cut([PHONE], None)
    control.cut_others(HOUR)
    assert fake.offline() == {PHONE, TV, MADE_UP}
    control.restore_others()
    assert fake.offline() == {PHONE}
    control.restore_all()
    assert fake.rules == []


def test_without_knowing_the_own_device_nobody_is_cut(control, fake, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: "192.168.1.99")
    assert problem(lambda: control.cut_others(HOUR)) == "own_device_unknown"
    monkeypatch.setattr(network, "own_address", lambda: None)
    assert problem(lambda: control.cut_others(HOUR)) == "own_device_unknown"
    assert fake.rules == []


def test_a_device_that_left_the_list_can_still_be_restored(control, fake):
    control.cut([PHONE], None)
    fake.hosts = [h for h in fake.hosts if h["MACAddress"] != PHONE]
    assert control.look().row(PHONE).cut
    control.restore([PHONE])
    assert fake.rules == []


# --- the whole line ----------------------------------------------------------------------------


def test_the_whole_line(control, fake):
    control.cut_line(None)
    assert fake.stay_down and household.cuts().line and not control.is_due()
    assert control.look().line, "the router still answers"
    control.restore_line()
    assert not fake.stay_down and household.cuts().line is None
    assert [e["event"] for e in history.read()] == ["line_cut", "line_back"]


def test_a_router_that_dials_by_itself(control, fake):
    fake.redials_by_itself = True
    assert problem(lambda: control.cut_line(None)) == "line_came_back"
    assert household.cuts().line is None


def test_a_refused_restore_is_not_forgotten(control, fake):
    control.cut_line(HOUR)
    fake.refuse_connects = 99
    assert problem(control.restore_line) == "connect_failed"
    assert household.cuts().line


def watch(control, pace, fake, minutes, monkeypatch, emitted):
    """The watcher as it really runs, with the public IP following the fake line."""
    from we_ip_changer import publicip

    monkeypatch.setattr(publicip, "lookup",
                        lambda *a: publicip.PublicIP(None if fake.stay_down else fake.ip))  # fmt: skip
    pace.cancel.clear()
    pace.at(pace.time + minutes * 60, pace.cancel.set)
    watcher.Watcher(control.service, emitted).run()


def test_the_watcher_leaves_a_cut_line_alone(control, fake, pace, monkeypatch, emitted):
    config.update({"rotate_minutes": 30})
    control.cut_line(None)
    watch(control, pace, fake, 300, monkeypatch, emitted)
    assert fake.stay_down and fake.triggers == [1] and fake.count(WAN, "pppreset") == 0
    assert "watch_healing" not in emitted.keys


def test_the_watcher_ends_a_timed_cut(control, fake, pace, monkeypatch, emitted):
    control.cut_line(HOUR)
    watch(control, pace, fake, 55, monkeypatch, emitted)
    assert fake.stay_down
    watch(control, pace, fake, 10, monkeypatch, emitted)
    assert fake.triggers == [1, 2] and household.cuts().line is None


def test_the_watcher_still_repairs_an_accident(control, fake, pace, monkeypatch, emitted):
    fake.stay_down = True
    watch(control, pace, fake, 60, monkeypatch, emitted)
    assert "watch_healing" in emitted.keys


def test_the_watcher_notices_a_line_brought_back_elsewhere(control, fake, pace, monkeypatch, emitted):
    control.cut_line(None)
    fake.stay_down = False
    watch(control, pace, fake, 10, monkeypatch, emitted)
    assert household.cuts().line is None


def test_the_watcher_deletes_ended_rules(control, fake, pace, monkeypatch, emitted):
    control.cut([PHONE], HOUR)
    watch(control, pace, fake, 70, monkeypatch, emitted)
    assert fake.rules == []


# --- memory -----------------------------------------------------------------------------------


def test_names_and_protection(control):
    household.rename([PHONE], "  my   phone ")
    household.protect([PHONE], True)
    row = control.look().row(PHONE)
    assert row.name == "my phone" and row.protected
    household.rename([PHONE], "")
    assert control.look().row(PHONE).name == "phone"


def test_a_damaged_file_never_drops_the_protection(control, fake, home):
    household.protect([PHONE], True)
    (home / "devices.json").write_text("{")
    assert problem(lambda: control.cut([PHONE], HOUR)) == "devices_file_damaged"
    assert problem(lambda: household.protect([TV], True)) == "devices_file_damaged"
    assert fake.rules == []


# --- the read-only check --------------------------------------------------------------------------


def test_the_report_changes_nothing_and_tells_no_secret(control, fake):
    own_rule(fake)
    household.rename([PHONE], "Nickname")
    fake.log.clear()
    lines = [i18n.text(key, **params) for key, params in control.report()]
    whole = "\n".join(lines)
    assert i18n.text("report_ready") in lines
    assert {a for m, p, a in fake.log if m == "POST" and "user_log" not in p} == set()
    secrets = [PC, PHONE, "5E:00:53", "192.168", fake.ip, "SECRET", "desktop", "phone", "homework",
               "Nickname", WAN_ID, fake.host]  # fmt: skip
    assert [s for s in secrets if s.lower() in whole.lower()] == []
    assert "Mondayenable" not in whole and "DailyFrom" in whole


def test_the_report_names_what_is_missing(control, fake):
    fake.clock_status = "Unsynchronized"
    keys = [key for key, _ in control.report()]
    assert "report_not_ready" in keys and "report_ready" not in keys


def test_shapes_hide_what_they_hold():
    assert shape({"Password": "abc", "n": 5, "on": True}) == "{Password: text, n: number, on: True}"
    assert shape([{"MACAddress": "aa:bb:cc:dd:ee:01"}] * 2) == "[2x {MACAddress: address xx:xx:xx:xx:xx:xx}]"


# --- the command line ------------------------------------------------------------------------------


@pytest.fixture
def run(control, monkeypatch, capsys):
    monkeypatch.setattr(watcher, "is_running", lambda: True)

    def go(*args):
        code = cli.main(list(args))
        return code, capsys.readouterr()

    return go


def test_commands(run, fake):
    code, out = run("devices", "--json")
    assert code == 0 and len(json.loads(out.out)["devices"]) == 4
    assert run("cut", "phone", "2h", "--yes")[0] == 0
    assert fake.offline() == {PHONE}
    assert run("restore", PHONE)[0] == 0 and fake.rules == []
    assert run("cut", "desktop", "2h", "--yes")[0] == 1 and fake.rules == []
    assert run("cut", "others", "1d12h", "--yes")[0] == 0
    assert run("restore", "others")[0] == 0 and fake.rules == []
    assert run("cut", "all", "open", "--yes")[0] == 0 and fake.stay_down
    assert run("restore", "all")[0] == 0 and not fake.stay_down
    assert run("cut", "nobody", "2h", "--yes")[0] == 1
    assert "report" not in run("router-report")[1].err


@pytest.mark.parametrize("value", ["", "2x", "h", "abc"])
def test_a_wrong_length_never_reaches_the_router(run, fake, value):
    with pytest.raises(SystemExit):
        run("cut", "phone", value, "--yes")
    assert fake.log == []


def test_nothing_is_asked_before_setup(home, emitted, pace):
    assert not credentials.exist() and not Control(Service(emitted, pace)).is_due()
