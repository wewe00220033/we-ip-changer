"""Cutting the internet, against a router that follows its rules on a clock of its own."""

import json
from datetime import datetime, timedelta

import pytest
from fake_router import GUEST, MADE_UP, PC, PC_IP, PHONE, TV, WAN_ID, host

from we_ip_changer import cli, config, credentials, household, i18n, network, watcher
from we_ip_changer.control import Control, shape
from we_ip_changer.devices import NEVER, cut_rule, end_of, mac_key, week_until
from we_ip_changer.errors import AppError, NoReply
from we_ip_changer.routers.huawei_hg630 import HuaweiHG630 as Router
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


# What a phone in Arabic may put around a number: marks, isolates, embeddings and a byte order mark.
@pytest.mark.parametrize("before, after", [
    ("\u200e", "\u200f"), ("\u2066", "\u2069"), ("\u2067", "\u2069"), ("\u2068", "\u2069"),
    ("\u202a", "\u202c"), ("\u202b", "\u202c"), ("\u202d", "\u202e"), ("\ufeff", "\u200b"),
])  # fmt: skip
def test_copied_text_with_signs_that_nobody_sees(control, fake, linked, before, after, capsys):
    def copied(value):
        return f" {before}{value[:4]}{after}{value[4:]}{after}\n"

    assert mac_key(copied(PHONE)) == PHONE
    home = control.look()
    assert home.find(copied(PHONE)) == PHONE and home.find(copied(home.row(TV).device.ip)) == TV
    assert home.add(copied(GUEST), copied("Kid's phone")) == GUEST
    assert household.book().names == {GUEST: "Kid's phone"}, "or the same name would make a second person"
    for wanted in (copied(GUEST), copied("kid's phone"), GUEST.replace(":", "-").lower()):
        assert cli._find(control.look(), wanted).device.key == GUEST


def test_an_emoji_in_a_name_stays_whole(control):
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"  # three people that joiners make one
    household.rename([PHONE], family)
    assert control.look().row(PHONE).name == family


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


@pytest.mark.parametrize("length", [timedelta(seconds=30), timedelta(days=31), -HOUR])
def test_lengths_that_a_rule_cannot_hold(control, fake, length):
    assert problem(lambda: control.cut([PHONE], length)) == "cut_length_long"
    assert problem(lambda: control.cut_all(length)) == "cut_length"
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
    assert fake.offline() == {PHONE} and home.row(PHONE).looks_like is None, "one link of a person"
    home = control.cut(home.row(PHONE).mates, HOUR)
    assert fake.offline() == {PHONE, GUEST}
    control.restore([GUEST])
    assert fake.offline() == {PHONE}
    control.restore(home.row(GUEST).mates)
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


# --- persons and the list ------------------------------------------------------------------


def test_a_person_has_everything_with_the_same_name(control, fake):
    two_access_points(fake)
    household.rename([PHONE, GUEST], "Kid")
    people = control.look().people
    assert [[r.device.key for r in rows] for rows in people] == [[PC], [PHONE, GUEST], [TV]]


def test_a_device_added_by_hand_is_cut_before_it_ever_joins(control, fake):
    home = control.look()
    assert home.add("00-00-5e-00-53-04", "Cousin") == GUEST
    home = home.with_book(household.book())
    assert home.row(GUEST).name == "Cousin" and not home.row(GUEST).device.active
    control.cut([GUEST], None)
    fake.hosts.append(host(GUEST, "their-phone", "192.168.1.20"))
    assert GUEST in fake.offline()
    row = control.look().row(GUEST)
    assert row.name == "Cousin" and row.cut


def test_adding_by_ip_and_what_is_no_address(control, fake):
    fake.hosts.insert(0, host(GUEST, "old", "192.168.1.8", active=False))
    home = control.look()
    assert home.add("192.168.1.8", "Kid") == PHONE, "the one that has this IP now"
    for wrong, code in (("192.168.1.77", "ip_unknown"), ("hello", "mac_wrong"), ("", "mac_wrong"),
                        ("01:00:5E:00:53:01", "mac_wrong"), ("FF:FF:FF:FF:FF:FF", "mac_wrong"),
                        ("00:00:00:00:00:00", "mac_wrong")):  # fmt: skip
        assert problem(lambda wrong=wrong: home.add(wrong, "x")) == code
    assert problem(lambda: home.add(TV, " ")) == "name_missing"
    assert household.book().names == {PHONE: "Kid"}


def test_a_person_keeps_a_device_that_the_router_forgot(control, fake):
    two_access_points(fake)
    household.rename([PHONE, GUEST], "Kid")
    fake.hosts = [h for h in fake.hosts if h["MACAddress"] != GUEST]
    home = control.look()
    assert set(home.row(PHONE).mates) == {PHONE, GUEST}
    control.cut(home.row(PHONE).mates, None)
    assert {d["MACAddress"] for d in fake.rules[0]["Devices"]} == {PHONE, GUEST}


def test_a_forgotten_device_comes_back_as_a_new_one(control, fake):
    control.look()
    household.rename([MADE_UP], "Visitor")
    household.forget([MADE_UP])
    assert control.look().row(MADE_UP) is None, "the router still lists it, offline"
    assert control.look().row(MADE_UP) is None
    fake.hosts[3] |= {"Active46": True, "Active": True}
    row = control.look().row(MADE_UP)
    assert row.new and row.name != "Visitor" and not row.named
    fake.hosts[3] |= {"Active46": False, "Active": False}
    assert control.look().row(MADE_UP), "and stays until it is removed again"


def test_a_file_from_before_0_7(control, home):
    household.protect([PHONE], True)
    path = home / "devices.json"
    old = json.loads(path.read_text())
    del old["hidden"]
    path.write_text(json.dumps(old))
    assert household.book().protected == (PHONE,) and control.look().row(PHONE).protected


def test_new_devices_stay_marked_until_the_user_has_seen_them(control, fake, emitted):
    control.emit = emitted
    assert control.look().strangers == (), "the first time every device is new, so none is"
    fake.hosts.append(host(GUEST, "guest", "192.168.1.20"))
    home = control.look()
    assert home.strangers == ("guest",) and emitted.keys.count("devices_arrived") == 1
    assert fake.rules == [], "nothing is cut by itself"
    assert control.look().strangers == ("guest",) and emitted.keys.count("devices_arrived") == 1
    fake.hosts.append(host("00:00:5E:00:53:06", "second", "192.168.1.21"))
    assert control.look().strangers == ("guest", "second"), "one more does not hide the first"
    assert household.strangers() == 2
    household.greet()
    assert household.strangers() == 0 and control.look().strangers == ()
    assert home.with_book(household.book()).strangers == ()


@pytest.mark.parametrize("known", [
    lambda: household.rename([GUEST], "Aunt"), lambda: household.forget([GUEST]),
])  # fmt: skip
def test_naming_or_removing_a_new_device_is_enough(control, fake, known):
    control.look()
    fake.hosts.append(host(GUEST, "guest", "192.168.1.20", active=False))
    assert control.look().strangers == ("guest",)
    known()
    assert control.look().strangers == ()


def test_the_button_counts_only_what_the_list_shows(control, fake, emitted):
    control.look()
    visitor = host(GUEST, "guest", "192.168.1.20")
    fake.hosts.append(visitor)
    assert control.look().strangers == ("guest",) and household.strangers() == 1
    fake.hosts.remove(visitor)  # the router forgets those that stay away
    assert control.look().strangers == () and household.strangers() == 0
    fake.hosts.append(visitor)
    assert control.look().strangers == ("guest",) and household.strangers() == 1, "nobody has seen it yet"
    assert emitted.keys.count("devices_arrived") == 2
    household.greet()
    fake.hosts.remove(visitor)
    control.look()
    fake.hosts.append(visitor)
    assert control.look().strangers == (), "known from now on"


def test_this_computer_is_never_a_stranger(control, fake, monkeypatch):
    control.look()
    monkeypatch.setattr(network, "own_macs", lambda: [GUEST])  # another card, or an address made up again
    fake.hosts.append(host(GUEST, "desktop", "192.168.1.20"))
    home = control.look()
    assert home.row(GUEST).mine and home.strangers == () and household.strangers() == 0
    monkeypatch.setattr(network, "own_macs", lambda: [PC])
    assert control.look().strangers == (), "it has been here before"


def test_a_phone_that_changed_its_address_is_new_with_a_hint(control, fake):
    household.rename([MADE_UP], "Kid")
    fake.hosts[3] |= {"HostName": "Galaxy"}
    control.look()
    fake.hosts.append(host(GUEST, "Galaxy", "192.168.1.20"))
    home = control.look()
    assert home.strangers == ("Galaxy",) and home.perhaps_known == (("Galaxy", "Kid"),)
    assert fake.rules == [], "only told: nothing is cut or linked by itself"
    after = home.with_book(household.Book(household.book().names))
    assert after.row(GUEST).looks_like == "Kid" and after.perhaps_known == (), "seen, so no longer said"
    control.look().link(GUEST, MADE_UP)
    home = control.look()
    assert home.strangers == home.perhaps_known == () and home.row(GUEST).mates == home.row(MADE_UP).mates


def test_two_new_ones_are_no_hint_for_each_other(control, fake):
    control.look()
    two_access_points(fake)
    fake.hosts.append(host("00:00:5E:00:53:06", "Phone-Wireless", "192.168.1.31", active=False))
    fake.hosts.append(host("00:00:5E:00:53:07", "Phone-Ethernet", "192.168.1.32", active=False))
    home = control.look()
    assert len(home.strangers) >= 2
    assert all(other not in home.strangers for _, other in home.perhaps_known)


def test_a_device_that_was_added_by_hand_is_not_new_when_it_joins(control, fake):
    control.look().add(GUEST, "Aunt")
    fake.hosts.append(host(GUEST, "guest", "192.168.1.20"))
    assert control.look().strangers == ()


# --- guests --------------------------------------------------------------------------------


@pytest.mark.parametrize("start", STARTS)
@pytest.mark.parametrize("length", LENGTHS)
def test_a_guest_is_online_exactly_for_the_time(fake, start, length):
    start = datetime.fromisoformat(start)
    end = end_of(start, length)
    fake.hosts = [host(PHONE, "", "")]
    from we_ip_changer.routers.huawei_hg630 import rule_data

    assert fake.change_rule("create", rule_data(cut_rule("guest", [PHONE], start, end))) == 0
    now = start
    while now < end:
        assert fake.allows(PHONE, now) or (now.hour, now.minute) == (23, 59)
        now += MINUTE
    for now in (end + timedelta(minutes=n) for n in range(int((start + 6 * DAY - end) / MINUTE))):
        assert not fake.allows(PHONE, now) or (now.hour * 60 + now.minute) == NEVER[0]


def test_a_guest_ends_with_the_computer_off_and_stays_offline(control, fake, pace):
    home = control.welcome([PHONE], 2 * HOUR)
    row = home.row(PHONE)
    assert row.guest and not row.cut and PHONE not in fake.offline()
    assert home.end(row.guest) == datetime.fromtimestamp(pace.clock()) + 2 * HOUR
    pace.time += 2 * 3600
    assert PHONE in fake.offline() and control.is_due(), "the router did it"
    pace.time += 24 * 3600
    control.catch_up()
    row = control.look().row(PHONE)
    assert row.cut and row.cut.until is None and not row.guest and len(fake.rules) == 1
    assert len(offline_minutes(fake, PHONE, fake.now(), 14)) == 14 * (24 * 60 - 1)
    control.restore([PHONE])
    assert fake.rules == []


def test_ended_guests_join_the_open_cut_even_on_a_full_router(control, fake, pace):
    control.welcome([PHONE], HOUR)
    control.welcome([TV], 2 * HOUR)
    fake.max_rules = 2
    pace.time += 3 * 3600
    control.look()
    assert fake.offline() == {PHONE, TV} and [r["RuleName"] for r in fake.rules] == ["weip-dev-open"]


def test_a_device_never_has_two_rules(control, fake):
    for act in (lambda: control.cut([PHONE], None), lambda: control.welcome([PHONE], HOUR),
                lambda: control.cut_others(HOUR), lambda: control.welcome([PHONE], DAY),
                lambda: control.cut([PHONE], HOUR)):  # fmt: skip
        act()
        assert sum(PHONE in [d["MACAddress"] for d in r["Devices"]] for r in fake.rules) == 1
    assert fake.offline() == {PHONE, TV, MADE_UP}


def test_who_can_be_a_guest(control, fake):
    household.protect([TV], True)
    for key in (PC, TV):
        assert problem(lambda key=key: control.welcome([key], HOUR)) == "device_guarded"
    for length in (None, timedelta(days=7)):
        assert problem(lambda length=length: control.welcome([PHONE], length)) == "cut_length"
    fake.clock_status = "Unsynchronized"
    assert problem(lambda: control.welcome([PHONE], HOUR)) == "router_clock_wrong"
    assert fake.rules == []


# --- the router's own Wi-Fi list --------------------------------------------------------------

WIFI = "/api/ntwk/wlanfilterone"


def test_the_wifi_list_gets_one_more_and_nothing_else_changes(control, fake, home):
    fake.allow_only(PC, PHONE)
    before = json.loads(json.dumps(fake.wifi_lists))
    seen = control.look()
    assert seen.lets_in(PHONE) and seen.lets_in(TV) is False and fake.count(WIFI) == 0
    seen = control.allow([TV], True)
    assert fake.allowed() == [PC, PHONE, TV] and seen.lets_in(TV)
    kept = json.loads((home / "wifi-lists.json").read_text())
    assert [e["MACAddress"] for e in kept[0]["entries"]] == [PC, PHONE]
    control.allow([TV], False)
    assert fake.wifi_lists == before
    control.allow([PHONE], True)
    assert fake.count(WIFI) == 2, "nothing to change, nothing sent"


def test_the_list_keeps_its_spelling(control, fake):
    fake.allow_only(PC.lower())
    control.allow([PHONE], True)
    assert fake.allowed() == [PC.lower(), PHONE.lower()]


def test_nobody_locks_themselves_out(control, fake, monkeypatch):
    fake.allow_only(PC, TV, PHONE)
    household.protect([TV], True)
    for key in (PC, TV):
        assert problem(lambda key=key: control.allow([PHONE, key], False)) == "wifi_guarded"
    monkeypatch.setattr(network, "own_address", lambda: None)
    assert problem(lambda: control.allow([PHONE], False)) == "own_device_unknown"
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    fake.allow_only(PHONE)
    assert problem(lambda: control.allow([PHONE], False)) == "wifi_last"
    fake.allow_only(*(f"00:00:5E:00:53:{n:02X}" for n in range(1, 33)))
    assert problem(lambda: control.allow([MADE_UP], True)) == "wifi_full"
    assert fake.count(WIFI) == 0


@pytest.mark.parametrize("on", [True, False])
def test_a_list_that_keeps_devices_out_is_never_changed(control, fake, on):
    """Used the other way round, it would let in exactly those that nobody wanted."""
    fake.allow_only(PC)
    fake.wifi_lists[0] |= {"MACAddressControlEnabled": on, "MacFilterPolicy": 0}
    seen = control.look()
    assert seen.lets_in(TV) is None and seen.wifi_blocks == on
    assert problem(lambda: control.allow([TV], True)) == "wifi_open"
    assert problem(lambda: control.open_wifi(HOUR)) == problem(control.close_wifi) == "wifi_no_list"
    assert fake.count(WIFI) == 0


@pytest.fixture(params=[False, True], ids=["keeps", "forgets"])
def listed(fake, request):
    """On a router that keeps a list while it is not in use, and on one that forgets it."""
    fake.wifi_forgets = request.param
    fake.allow_only(PC, PHONE, TV)
    return fake


def in_use(fake):
    return fake.wifi_lists[0]["MACAddressControlEnabled"]


def test_open_to_a_guest_and_back(control, listed):
    before = json.loads(json.dumps(listed.wifi_lists))
    seen = control.open_wifi(None)
    assert not in_use(listed) and seen.wifi_off and not seen.wifi and not seen.shut_out
    assert seen.lets_in(PHONE) and not seen.lets_in(GUEST) and seen.wifi_until is None
    listed.hosts.append(host(GUEST, "visitor", "192.168.1.60"))
    seen = control.look()
    assert [r.name for r in seen.shut_out] == ["visitor"]
    assert not control.allow([GUEST], True).shut_out and not in_use(listed)
    seen = control.close_wifi()
    assert in_use(listed) and listed.allowed() == [PC, PHONE, TV, GUEST] and seen.wifi and not seen.wifi_off
    assert household.wifi_open() is None
    listed.wifi_lists[0]["MACAddresses"].pop()
    assert listed.wifi_lists == before, "nothing else has changed"


def test_everyone_off_the_list_leaves_when_it_is_used_again(control, listed):
    control.open_wifi(HOUR)
    control.allow([TV], False)
    assert [r.name for r in control.look().shut_out] == ["tv"]
    control.close_wifi()
    assert listed.allowed() == [PC, PHONE]


def test_no_way_to_lock_oneself_out(control, listed, monkeypatch):
    listed.allow_only(PHONE)
    control.open_wifi(HOUR)
    sent = listed.count(WIFI)
    assert problem(control.close_wifi) == "wifi_lockout"
    listed.hosts[0]["Layer2Interface"] = "LAN1"  # by cable, so the list is not about it
    household.protect([TV], True)
    assert problem(control.close_wifi) == "wifi_lockout"
    monkeypatch.setattr(network, "own_address", lambda: None)
    assert problem(control.close_wifi) == "own_device_unknown"
    assert listed.count(WIFI) == sent and not in_use(listed)
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    household.protect([TV], False)
    control.close_wifi()
    assert in_use(listed) and listed.allowed() == [PHONE]


def test_the_wifi_closes_on_time(control, listed, pace, monkeypatch, emitted):
    control.open_wifi(HOUR)
    watch(control, pace, listed, 55, monkeypatch, emitted)
    assert not in_use(listed)
    watch(control, pace, listed, 10, monkeypatch, emitted)
    assert in_use(listed) and listed.allowed() == [PC, PHONE, TV] and "wifi_closed" in emitted.keys
    assert household.wifi_open() is None and not control.is_due()


def test_a_timer_that_would_lock_out_gives_up_and_says_so(control, listed, pace, monkeypatch, emitted):
    listed.allow_only(PHONE)
    control.open_wifi(HOUR)
    control.cut([TV], 3 * HOUR)
    sent = listed.count(WIFI)
    watch(control, pace, listed, 90, monkeypatch, emitted)
    assert not in_use(listed) and listed.count(WIFI) == sent and emitted.keys.count("watch_problem") == 1
    assert control.look().wifi_off and household.wifi_open().until is None
    watch(control, pace, listed, 100, monkeypatch, emitted)
    assert listed.rules == [], "the other end is still remembered"


def test_a_list_turned_on_and_off_from_elsewhere(control, fake):
    fake.allow_only(PC, PHONE)
    control.open_wifi(HOUR)
    fake.wifi_lists[0]["MACAddressControlEnabled"] = True
    seen = control.look()
    assert seen.wifi and not seen.wifi_off and household.wifi_open() is None and not control.is_due()
    fake.wifi_lists[0]["MACAddressControlEnabled"] = False
    assert control.look().wifi_off, "the phone app opened it"
    control.allow([TV], True)
    control.close_wifi()
    assert in_use(fake) and fake.allowed() == [PC, PHONE, TV]


def test_two_networks_open_and_close_together(control, fake):
    fake.allow_only(PC, PHONE)
    fake.wifi_lists[1] |= {"MACAddressControlEnabled": True, "MacFilterPolicy": 1,
                           "MACAddresses": [{"MACAddress": PC}, {"MACAddress": PHONE}, {"MACAddress": TV}]}  # fmt: skip
    before = json.loads(json.dumps(fake.wifi_lists))
    control.open_wifi(None)
    assert not any(one["MACAddressControlEnabled"] for one in fake.wifi_lists)
    control.close_wifi()
    assert fake.wifi_lists == before


@pytest.mark.parametrize("fault", ["loses", "ignored"])
def test_opening_that_went_wrong_is_undone(control, fake, fault):
    fake.allow_only(PC, PHONE)
    before = json.loads(json.dumps(fake.wifi_lists))
    fake.wifi_fault = fault
    assert problem(lambda: control.open_wifi(HOUR)) == "wifi_unconfirmed"
    assert fake.wifi_lists == before and household.wifi_open() is None
    assert control.look().wifi and not control.is_due()


@pytest.mark.parametrize("fault", ["loses", "opens", "ignored"])
def test_closing_that_went_wrong_leaves_it_open(control, fake, fault):
    fake.allow_only(PC, PHONE)
    control.open_wifi(HOUR)
    fake.wifi_fault = fault
    assert problem(control.close_wifi) == "wifi_unconfirmed"
    assert not in_use(fake) and fake.allowed() == [PC, PHONE] and control.look().wifi_until
    control.close_wifi()
    assert in_use(fake)


def test_how_long_the_wifi_can_be_open(control, fake):
    fake.allow_only(PC)
    for length in (timedelta(0), timedelta(days=7)):
        assert problem(lambda length=length: control.open_wifi(length)) == "cut_length"
    assert fake.count(WIFI) == 0


def test_a_damaged_note_about_the_wifi(control, fake, home):
    fake.allow_only(PC)
    control.open_wifi(HOUR)
    (home / "wifi-open.json").write_text("{")
    seen = control.look()
    assert seen.wifi_off and seen.wifi_until is None, "the router still has the list"
    control.close_wifi()
    assert in_use(fake)


@pytest.mark.parametrize("fault", ["loses", "opens", "ignored"])
def test_a_wifi_list_that_came_out_wrong_is_put_back(control, fake, fault):
    fake.allow_only(PC, PHONE)
    before = json.loads(json.dumps(fake.wifi_lists))
    fake.wifi_fault = fault
    assert problem(lambda: control.allow([TV], True)) == "wifi_unconfirmed"
    assert fake.wifi_lists == before


def test_wifi_that_drops_while_it_changes(control, fake, monkeypatch):
    fake.allow_only(PC)
    fake.wifi_fault = "no answer"
    read, gone = Router.wifi_lists, [True] * 4

    def flaky(self):
        if fake.count(WIFI) and gone:
            gone.pop()
            raise NoReply("router_unreachable", host="", reason="")
        return read(self)

    monkeypatch.setattr(Router, "wifi_lists", flaky)
    control.allow([TV], True)
    assert fake.allowed() == [PC, TV]


def test_an_unreadable_wifi_list_is_never_written(control, fake):
    fake.allow_only(PC)
    fake.wifi_lists[0]["MACAddresses"].append({"MACAddress": "?"})
    assert len(control.look().rows) == 4
    assert problem(lambda: control.allow([TV], True)) == "wifi_open" and fake.count(WIFI) == 0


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


# --- everyone and me ---------------------------------------------------------------------------

EVERYONE = {PC, PHONE, TV, MADE_UP}


def test_everyone_and_me(control, fake, pace):
    household.protect([TV], True)
    home = control.cut_all(HOUR)
    assert fake.offline() == EVERYONE and home.all_cut and household.cuts().own_since
    assert fake.triggers == [] and not fake.stay_down, "the line itself is left alone"
    pace.time += 3700
    assert fake.offline() == set(), "the router ends it by itself"
    assert control.is_due()
    control.catch_up()
    assert fake.rules == [] and household.cuts().own_since is None


def test_everyone_and_me_until_restored(control, fake, pace):
    control.cut_all(None)
    pace.time += 30 * 86400
    assert fake.offline() == EVERYONE and not control.is_due()
    home = control.restore_others()
    assert fake.rules == [] and not home.all_cut and household.cuts().own_since is None


def test_from_everyone_to_everyone_else_and_back(control, fake):
    control.cut_all(HOUR)
    home = control.cut_others(HOUR)
    assert fake.offline() == EVERYONE - {PC} and len(fake.rules) == 1
    assert home.cut and not home.all_cut and household.cuts().own_since is None
    assert control.cut_all(HOUR).all_cut and len(fake.rules) == 1


def test_my_own_longer_cut_stays(control, fake, pace):
    control.cut([PC], 2 * HOUR, sure=True)
    control.cut_all(HOUR)
    pace.time += 3700
    control.look()
    assert fake.offline() == {PC} and household.cuts().own_since


def watch(control, pace, fake, minutes, monkeypatch, emitted):
    """The watcher as it really runs, with the public IP following the line and the rules."""
    from we_ip_changer import publicip

    monkeypatch.setattr(publicip, "lookup", lambda *a: publicip.PublicIP(
        None if fake.stay_down or PC in fake.offline() else fake.ip))  # fmt: skip
    pace.cancel.clear()
    pace.at(pace.time + minutes * 60, pace.cancel.set)
    watcher.Watcher(control.service, emitted).run()


@pytest.mark.parametrize("cut", ["cut_all", "cut"])
def test_the_watcher_leaves_a_cut_of_this_computer_alone(control, fake, pace, monkeypatch, emitted, cut):
    config.update({"rotate_minutes": 30})
    control.cut_all(None) if cut == "cut_all" else control.cut([PC], None, sure=True)
    watch(control, pace, fake, 300, monkeypatch, emitted)
    assert PC in fake.offline() and fake.triggers == [] and fake.count(WAN, "pppreset") == 0
    assert "watch_healing" not in emitted.keys


def test_the_watcher_deletes_an_ended_cut_of_everyone(control, fake, pace, monkeypatch, emitted):
    control.cut_all(HOUR)
    watch(control, pace, fake, 55, monkeypatch, emitted)
    assert fake.offline() == EVERYONE
    watch(control, pace, fake, 15, monkeypatch, emitted)
    assert fake.rules == [] and household.cuts().own_since is None
    assert "watch_healing" not in emitted.keys


def test_the_watcher_still_repairs_an_accident(control, fake, pace, monkeypatch, emitted):
    fake.stay_down = True
    watch(control, pace, fake, 60, monkeypatch, emitted)
    assert "watch_healing" in emitted.keys


def test_the_watcher_leaves_a_cut_from_the_phone_alone(control, fake, pace, monkeypatch, emitted):
    control.cut_all(HOUR)
    household.note_own(None)  # nothing is known here of what the phone did
    household.note_due(None)
    watch(control, pace, fake, 40, monkeypatch, emitted)
    assert "watch_cut_elsewhere" in emitted.keys and "watch_healing" not in emitted.keys
    assert fake.offline() == EVERYONE and fake.triggers == [] and fake.count(WAN, "pppreset") == 0
    watch(control, pace, fake, 40, monkeypatch, emitted)
    assert fake.rules == [] and household.cuts().own_since is None, "and it tidies up in time"


def test_the_watcher_notices_a_cut_ended_elsewhere(control, fake, pace, monkeypatch, emitted):
    control.cut_all(None)
    fake.rules.clear()
    watch(control, pace, fake, 10, monkeypatch, emitted)
    assert household.cuts().own_since is None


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
    assert run("cut", "phone", "9d", "--yes")[0] == 0 and fake.offline() == {PHONE}
    assert run("restore", PHONE)[0] == 0 and fake.rules == []
    assert run("cut", "phone", "31d", "--yes")[0] == 1 and run("cut", "all", "9d", "--yes")[0] == 1 and fake.rules == []
    assert run("cut", "desktop", "2h", "--yes")[0] == 1 and fake.rules == []
    assert run("cut", "others", "1d12h", "--yes")[0] == 0
    assert run("restore", "others")[0] == 0 and fake.rules == []
    code, out = run("cut", "all", "open", "--yes")
    assert code == 0 and fake.offline() == EVERYONE
    assert i18n.text("line_cut_open") in out.out
    assert run("restore", "all")[0] == 0 and fake.rules == []
    assert run("cut", "nobody", "2h", "--yes")[0] == 1
    assert "report" not in run("router-report")[1].err


@pytest.mark.parametrize("value", ["", "2x", "h", "abc"])
def test_a_wrong_length_never_reaches_the_router(run, fake, value):
    with pytest.raises(SystemExit):
        run("cut", "phone", value, "--yes")
    assert fake.log == []


def test_nothing_is_asked_before_setup(home, emitted, pace):
    assert not credentials.exist() and not Control(Service(emitted, pace)).is_due()
