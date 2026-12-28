"""Who uses the network: what follows from the router's counters, and what must not be claimed."""

import json
import struct
import zlib
from dataclasses import replace

import pytest
from fake_router import GUEST, MADE_UP, PC, PC_IP, PHONE, TV, host
from test_devices import control  # noqa: F401
from test_gui import window  # noqa: F401
from test_gui_devices import devices  # noqa: F401
from test_gui_home import badge, look

from we_ip_changer import config, gui_devices, gui_home, household, i18n, icons, measures, network, usage
from we_ip_changer.devices import Device
from we_ip_changer.errors import AppError
from we_ip_changer.routers.huawei_hg630 import parse_devices, parse_traffic
from we_ip_changer.usage import WIFI, Count, Usage, Use, busy_from, flow, judge, judge_lately

MB = 1_000_000


def device(key, port="SSID1", active=True):
    return Device(key, key, "", active, "DHCP", 0, port)


def counts(ways, own=None, seconds=10, own_before=(0, 0), size=1000):
    """Two counts, with these (bytes to the devices, bytes from them) in between."""
    full = {name: (down, up, down // size, up // size) for name, (down, up) in ways.items()}
    old = Count(1000, dict.fromkeys(ways, (0, 0, 0, 0)), {PC: own_before} if own else {})
    return old, Count(1000 + seconds, full, {PC: own} if own else {})


def states(found):
    return {key: use.busy for key, use in found.items()}


# --- what follows -----------------------------------------------------------------------------


def test_everybody_on_a_quiet_way_is_quiet():
    there = [device(PC), device(PHONE), device(TV, "LAN4"), device(GUEST, "LAN4"), device(MADE_UP, "LAN4", False)]
    found = judge(*counts({WIFI: (9 * MB, 0), "LAN4": (20_000, 5_000)}), there, set())
    assert states(found) == {PC: None, PHONE: None, TV: False, GUEST: False}, "one that is away is not said to be quiet"
    assert found[PC].among == 2


def test_the_only_one_on_a_busy_way_is_busy():
    found = judge(*counts({"LAN1": (5 * MB, 0), "LAN4": (0, 5 * MB)}), [device(TV, "LAN1"), device(GUEST, "LAN4")], set())
    assert found == {TV: Use(True, 0.5 * MB), GUEST: Use(True, 0.5 * MB)}


def test_what_this_computer_moved_is_taken_off():
    two = [device(PC), device(PHONE)]
    assert states(judge(*counts({WIFI: (5 * MB, 0)}, own=(1000, 0)), two, {PC})) == {PC: False, PHONE: True}
    assert states(judge(*counts({WIFI: (40_000, 0)}, own=(20_000, 0)), two, {PC})) == {PC: False, PHONE: False}
    # Both count a little differently, so a small rest beside a lot of its own says nothing.
    assert states(judge(*counts({WIFI: (10 * MB, 0)}, own=(9 * MB, 0)), two, {PC})) == {PC: True}
    assert states(judge(*counts({WIFI: (9 * MB, 0)}, own=(9 * MB, 0)), two, {PC})) == {PC: True}
    assert states(judge(*counts({WIFI: (20 * MB, 0)}, own=(9 * MB, 0)), two, {PC})) == {PC: True, PHONE: True}


def test_three_on_a_busy_way_are_not_told_apart():
    three = [device(PC), device(PHONE), device(TV)]
    found = judge(*counts({WIFI: (5 * MB, 0)}, own=(1000, 0)), three, {PC})
    assert states(found) == {PC: False, PHONE: None, TV: None} and found[TV].among == 2


@pytest.mark.parametrize("own, before", [(None, (0, 0)), ((5, 5), (900, 900)), ((90 * MB, 0), (0, 0))])
def test_a_card_that_cannot_be_trusted_is_one_of_the_devices(own, before):
    """Unknown, started again meanwhile, or more than what came through the router."""
    found = judge(*counts({WIFI: (5 * MB, 0)}, own=own, own_before=before), [device(PC), device(PHONE)], {PC})
    assert states(found) == {PC: None, PHONE: None}


def test_the_limit():
    for speed, busy in ((busy_from(1) - 1, False), (busy_from(1), True)):
        assert states(judge(*counts({WIFI: (speed * 10, 0)}), [device(PHONE)], set())) == {PHONE: busy}


# Measured on a real HG630 V2 at night: bytes in a second on a cable port with four devices, and on
# the Wi-Fi with this computer (its own count, the router's count, packets) and one phone.
IDLE = 176, 182, 1371, 1283, 721, 521, 182, 171, 720, 912, 593, 1060, 2981, 418, 853
BESIDE = ((66864, 77068, 198), (85444, 100652, 235), (141550, 161017, 367), (92878, 107888, 249), (62012, 71977, 204),
          (70919, 84010, 229), (122958, 134579, 237), (109683, 123926, 216), (169689, 181686, 337), (116869, 138953, 260),
          (102302, 118664, 246), (148707, 162003, 270), (81894, 91255, 185), (40913, 49133, 144), (42798, 51983, 145))


@pytest.mark.parametrize("speed", IDLE)
def test_real_idle_devices_are_quiet(speed):
    four = [device(key, "LAN4") for key in (PC, PHONE, TV, GUEST)]
    assert set(states(judge(*counts({"LAN4": (speed * 10, 0)}), four, set())).values()) == {False}


@pytest.mark.parametrize("own, total, packets", BESIDE)
def test_the_own_traffic_of_a_real_evening_is_not_taken_for_the_phone(own, total, packets):
    old, new = Count(0, {WIFI: (0,) * 4}, {PC: (0, 0)}), Count(10, {WIFI: (total * 10, 0, packets * 10, 0)}, {PC: (own * 10, 0)})
    assert states(judge(old, new, [device(PC), device(PHONE)], {PC})).get(PHONE) is not True


def test_ordinary_use_shows_beside_a_busy_computer():
    """The router counts about 60 bytes more for each packet, and not a share of everything. So a
    phone with a small video is seen while this computer downloads."""
    own, packets, phone = 2_500_000, 2000, 250_000
    old = Count(0, {WIFI: (0,) * 4}, {PC: (0, 0)})
    new = Count(10, {WIFI: ((own + packets * 60 + phone) * 10, 0, packets * 10, 0)}, {PC: (own * 10, 0)})
    assert states(judge(old, new, [device(PC), device(PHONE)], {PC})) == {PC: True, PHONE: True}


def test_light_use_counts():
    """It took 8000 bytes in a second before."""
    assert states(judge(*counts({WIFI: (50_000, 0)}), [device(PHONE)], set())) == {PHONE: True}
    found = judge(*counts({WIFI: (60_000, 0)}), [device(PHONE), device(TV)], set())
    assert states(found) == {PHONE: None, TV: None} and found[PHONE].among == 2


# --- the counters -------------------------------------------------------------------------------


def test_a_counter_that_begins_again():
    old = Count(0, {WIFI: (2**32 - 1000, 10, 5000, 10)}, {})
    new = Count(10, {WIFI: (4000, 60, 5005, 11)}, {})
    assert flow(old, new, WIFI) == usage.Flow(5000, 50, 10, True, 6)


def test_a_restart_of_the_router_and_hours_with_many_packets_are_only_a_minimum():
    old = Count(0, {WIFI: (5000, 10, 5000, 10)}, {})
    assert flow(old, Count(10, {WIFI: (700, 60, 7, 1)}, {}), WIFI) == usage.Flow(700, 60, 10, False, 8)
    many = Count(18000, {WIFI: (6000, 10, 5000 + 2**32 // 1000, 10)}, {})
    assert flow(old, many, WIFI) == usage.Flow(1000, 0, 18000, False, 2**32 // 1000), "it may have turned once unseen"


def test_ways_that_come_and_go():
    old, new = counts({"LAN1": (5, 5)})
    assert flow(old, new, "LAN2") is None and judge(old, new, [device(PHONE)], set()) == {}
    assert flow(new, new, "LAN1") is None


def test_the_reply_of_the_router():
    numbers = {"sendbytes": 7, "receivebytes": 3, "sendpacket": 2, "receivepacket": 1, "senderror": 0}
    network_of_guests = numbers | {"name": "SPARE"}
    assert parse_traffic([numbers | {"ID": "LAN1"}], [numbers, network_of_guests]) == {
        "LAN1": (7, 3, 2, 1), WIFI: (14, 6, 4, 2)}  # fmt: skip
    assert parse_traffic([], []) == {}
    with pytest.raises(AppError) as caught:
        parse_traffic([{"ID": "LAN1"}], [])
    assert caught.value.code == "reply_unreadable"


@pytest.mark.parametrize("sent, signal", [("-41", -41), ("0", None), (None, None), ("", None), ("41", None)])
def test_the_signal(sent, signal):
    found = parse_devices([host(PHONE, "phone", "192.168.1.8") | {"Rssi": sent, "AssociatedDeviceRate": "130 Mbps"}])
    assert (found[0].signal, found[0].rate) == (signal, "130")


# --- with a router, again and again ---------------------------------------------------------------


def later(control, fake, pace, seconds=10, **moved):  # noqa: F811
    for name, down in moved.items():
        fake.move(name, down)
    pace.time += seconds


def test_the_second_count_says_who_is_busy(control, fake, pace):  # noqa: F811
    fake.hosts[2]["Layer2Interface"] = "LAN4"
    home = control.look()
    assert home.usage.devices == {} and home.usage.now is None
    later(control, fake, pace, LAN4=3 * MB)
    asked = len(fake.log)
    now = control.measure(home).usage
    assert states(now.devices) == {PC: False, PHONE: False, TV: True}
    paths = [path for method, path, _ in fake.log[asked:] if method == "GET"]
    assert paths[-2:] == ["/api/ntwk/lan_info", "/api/ntwk/wifi_info"] and len(paths) == 4
    assert fake.session is None
    posts = {path for method, path, _ in fake.log if method == "POST"}
    assert posts == {"/api/system/user_login", "/api/system/user_logout"}, "it only reads"


def test_a_cut_counts_only_once(control, fake):  # noqa: F811
    assert control.cut([PHONE], None).usage
    assert sum(path == "/api/ntwk/lan_info" for _, path, _ in fake.log) == 1


def test_when_somebody_was_last_there(control, fake, pace):  # noqa: F811
    home = control.look()
    later(control, fake, pace, WIFI=3 * MB)
    fake.hosts[1]["Active46"] = fake.hosts[2]["Active46"] = False
    busy = pace.clock()
    assert control.look().usage.seen[PC] == (busy, busy, None)
    later(control, fake, pace, seconds=7200)
    seen = control.look().usage.seen
    assert seen[PC] == (busy + 7200, busy, None) and seen[PHONE] == (busy - 10, None, None) and MADE_UP not in seen
    assert home.usage.seen[PHONE] == (busy - 10, None, None)


def test_a_shared_way_is_remembered_apart_from_what_is_certain(control, fake, pace):  # noqa: F811
    control.look()
    later(control, fake, pace, WIFI=3 * MB)
    moved = pace.clock()
    usage = control.look().usage
    assert usage.devices[PHONE].busy is None and usage.seen[PHONE] == (moved, None, moved)
    later(control, fake, pace, seconds=300)
    control.look()
    later(control, fake, pace)
    home = control.look()
    assert home.usage.devices[PHONE].busy is False
    kind, ago = home.glance(home.row(PHONE))[0]
    assert (kind, ago) == ("maybe", 310), "never as if it was the one"
    assert home.row(PHONE).device.active and home.shared(home.row(PHONE)) is None


def test_a_file_from_an_older_version(control, fake, pace, home):  # noqa: F811
    control.look()
    path = home / "traffic.json"
    saved = json.loads(path.read_text())
    saved["seen"] = {key: times[:2] for key, times in saved["seen"].items()}
    path.write_text(json.dumps(saved))
    later(control, fake, pace)
    assert len(control.look().usage.counts) == 2


# A video in portions: one every 20 seconds, and looks every 10.
def video(looks, portion=2 * MB, seconds=10):
    total, found = 0, []
    for n in range(looks):
        total += portion * (n % 2)
        found.append(Count(1000 + n * seconds, {"LAN4": (total, 0, total // 1000, 0)}, {}))
    return Usage(tuple(found), {})


def test_a_video_is_busy_between_its_portions_too():
    there = [device(TV, "LAN4")]
    for looks in range(3, 12):
        found = judge_lately(video(looks), there, set())[TV]
        assert found.busy, "it was quiet in the last ten seconds only"
        assert found.seconds <= 20 and found.speed <= 200_000, "the speed is that of the time it is about"
    assert video(5).lately("LAN4", busy_from(1)).seconds == 20 and video(5).lately("LAN4", 1e9).seconds == 10


def test_what_has_ended_is_over_soon():
    counts = [Count(1000 + n * 15, {"LAN4": (9 * MB, 0, 9000, 0) if n else (0, 0, 0, 0)}, {}) for n in range(8)]
    ended = [judge_lately(Usage(tuple(counts[: n + 1]), {}), [device(TV, "LAN4")], set())[TV].busy for n in range(1, 8)]
    assert ended == [True] * 5 + [False] * 2


def test_whoever_left_may_have_been_the_one():
    there = [device(TV, "LAN4"), device(GUEST, "LAN4", False)]
    usage = video(5)
    assert judge_lately(replace(usage, seen={GUEST: (1015, None, None)}), there, set())[TV].busy
    assert judge_lately(replace(usage, seen={GUEST: (1025, None, None)}), there, set())[TV].busy is False


def test_real_idle_devices_stay_quiet_over_the_whole_minute():
    total, found = 0, []
    for n, speed in enumerate((0, *IDLE)):
        total += speed * 10
        found.append(Count(1000 + n * 10, {"LAN4": (total, 0, total // 100, 0)}, {}))
        usage = Usage(tuple(found), {})
        assert not any(use.busy is not False for use in judge_lately(usage, [device(k, "LAN4") for k in (TV, PC, PHONE, GUEST)], set()).values())


def test_an_access_point_and_who_is_cut_are_not_asked():
    three = [device(TV, "LAN4"), device(PHONE, "LAN4"), device(GUEST, "LAN4")]
    old, new = counts({"LAN4": (3 * MB, 0)})
    assert states(judge(old, new, three, set())) == {TV: None, PHONE: None, GUEST: None}
    assert states(judge(old, new, three, set(), hubs={GUEST})) == {TV: None, PHONE: None}
    assert states(judge(old, new, three, set(), cut={PHONE}, hubs={GUEST})) == {TV: True}
    assert judge(old, new, three, set(), hubs={GUEST})[TV].among == 2
    assert states(judge(old, new, three, set(), cut={PHONE, TV}, hubs={GUEST})) == {GUEST: True}, "somebody behind it"
    assert states(judge(old, new, three, set(), cut={TV, PHONE, GUEST})) == {}
    # What an access point says now and then still belongs to the noise of the way.
    assert busy_from(1) < 4000 < busy_from(3)
    assert states(judge(*counts({"LAN4": (40_000, 0)}), three, set(), cut={PHONE}, hubs={GUEST})) == dict.fromkeys((TV, PHONE, GUEST), False)


def test_the_last_minutes_and_hours(control, fake, pace):  # noqa: F811
    control.look()
    later(control, fake, pace, 4 * 3600, WIFI=900 * MB)
    control.look()
    later(control, fake, pace, 400, WIFI=70 * MB)
    found = control.look().usage
    assert found.now is None, "that was too long ago to say something about now"
    minutes, hours = (found.flow(WIFI, found.since(*period)) for period in usage.PERIODS)
    assert (minutes.down, minutes.seconds) == (70 * MB, 400) and (hours.down, hours.seconds) == (970 * MB, 14800)
    later(control, fake, pace, 25 * 3600)
    assert len(control.look().usage.counts) == 1, "yesterday is over"


def test_the_file_stays_small(pace):
    for n in range(700):  # a whole day
        found = usage.note(Count(n * 120, {WIFI: (n, n, n, n)}, {}), "router", [], set())
    assert 100 < len(found.counts) < 400 and usage._file().stat().st_size < 40_000
    assert found.since(*usage.PERIODS[0]) and found.since(*usage.PERIODS[1])


def test_another_router_or_a_damaged_file_is_a_new_beginning(home):
    first = Count(0, {WIFI: (9, 9, 9, 9)}, {})
    usage.note(first, "router", [device(PHONE)], set())
    assert len(usage.note(Count(10, first.ways, {}), "router", [], set()).counts) == 2
    assert len(usage.note(Count(20, first.ways, {}), "other", [], set()).counts) == 1
    for damage in ("", "[]", "{}", '{"router": "r", "counts": [[1, {"WIFI": [1]}, {}]], "seen": {}}', '{"router": "r", "counts": 5}'):
        usage._file().write_text(damage)
        assert len(usage.note(Count(30, first.ways, {}), "r", [], set()).counts) == 1, damage
    assert json.loads(usage._file().read_text())["router"] == "r"


def test_a_clock_that_was_set_back_leaves_no_count_from_the_future():
    usage.note(Count(5000, {WIFI: (9, 9, 9, 9)}, {}), "router", [], set())
    assert len(usage.note(Count(100, {WIFI: (9, 9, 9, 9)}, {}), "router", [], set()).counts) == 1


def test_the_list_works_without_counters(control, fake):  # noqa: F811
    fake.counts = False
    home = control.look()
    assert len(home.rows) == 4 and home.usage is None and home.use(home.rows[0]) is None
    assert fake.session is None
    logins = [path for method, path, _ in fake.log if (method, path) == ("POST", "/api/system/user_login")]
    assert len(logins) == 1, "it is not worth another login"


def test_the_cards_of_this_computer():
    """On the computer that runs the tests: numbers that never fall, for real addresses only."""
    one, two = network.own_traffic(), network.own_traffic()
    assert all(len(mac) == 17 and before[0] <= two[mac][0] for mac, before in one.items() if mac in two)
    assert {mac.replace(":", "") for mac in one} <= network.own_macs() | {""}


# --- in the window --------------------------------------------------------------------------------


@pytest.fixture
def counted(devices, window, fake, pace):  # noqa: F811
    """`counted(LAN4=...)` lets that much pass and presses nothing: the second count comes alone."""

    def after(**moved):
        devices.refresh()
        window.settle()
        for name, down in moved.items():
            fake.move(name, down)
        pace.time += 10
        assert devices.timer
        window.root.after_cancel(devices.timer)
        devices._measure()
        window.settle()

    return after


def plain(words):
    """Without the line breaks and direction marks, which depend on the font."""
    marks = dict.fromkeys(map(ord, "\u202a\u202b\u202c\u200f\u200e"))
    return " ".join(words.translate(marks).split())


def _status(devices):
    return plain(devices.status["text"])


def test_busy_and_quiet_look_different(devices, counted, fake):  # noqa: F811
    fake.hosts[2]["Layer2Interface"] = "LAN4"
    counted(LAN4=3 * MB)
    assert look(devices, TV) == "busy" and badge(devices, TV, "device_busy")
    assert look(devices, PHONE) == "on" and badge(devices, PHONE, "device_quiet")
    picture = {key: str(devices.table.item(key, "image")[0]) for key in (PC, PHONE, TV)}
    names = {str(image): name for name, image in devices.pictures.items()}
    assert [names[picture[key]] for key in (PC, PHONE, TV)] == [("me", "", "s"), ("wifi", "", "s"), ("cable", "busy", "s")]
    speed = measures.speed(300_000)
    assert plain(speed) in _status(devices) and i18n.text("usage_quiet") in _status(devices)
    devices.choose(TV)
    said = plain(devices.details["text"])
    assert plain(i18n.text("use_busy", speed=speed, age=measures.lasting(10))) in said
    assert speed in devices.table.set(TV, "last") and names[picture[TV]][2] == "s"
    devices.click("ui_cut")
    counted(LAN4=3 * MB)  # what the device still sends does not reach the internet
    assert look(devices, TV) == "cut" and not badge(devices, TV, "device_busy")
    assert names[str(devices.table.item(TV, "image")[0])] == ("cable", "", "s")
    assert plain(speed) not in plain(devices.details["text"])


def test_a_person_is_busy_when_one_of_the_devices_is(devices, counted, fake):  # noqa: F811
    fake.hosts[2]["Layer2Interface"] = "LAN4"
    household.rename([PHONE, TV], "Sam")
    counted(LAN4=3 * MB)
    card = gui_devices.CARD + PHONE
    assert look(devices, card) == "busy_card" and badge(devices, card, "device_busy")
    assert not badge(devices, card, "device_quiet") and look(devices, PHONE) == "on_inside"


def test_nobody_is_blamed_when_several_share_a_busy_way(devices, counted):  # noqa: F811
    counted(WIFI=3 * MB)
    assert {look(devices, key) for key in (PHONE, TV)} == {"on"} and not badge(devices, PHONE, "device_busy")
    assert badge(devices, PHONE, "device_shared", way=i18n.text("way_wifi"))
    names = {str(image): name for name, image in devices.pictures.items()}
    assert names[str(devices.table.item(PHONE, "image")[0])][:2] == ("wifi", "shared")
    devices.choose(PHONE)
    assert plain(i18n.text("use_among", speed=measures.speed(300_000), count=3)) in plain(devices.details["text"])


def test_a_shared_way_is_still_told_when_it_is_quiet_again(devices, window, counted, pace):  # noqa: F811
    counted(WIFI=3 * MB)
    pace.time += 600
    counted()
    devices.choose(PHONE)
    assert not badge(devices, PHONE, "device_shared", way=i18n.text("way_wifi")) and badge(devices, PHONE, "device_quiet")
    said = plain(i18n.text("last_shared", time="|", age="|"))
    assert all(part.strip() in plain(devices.details["text"]) for part in said.split("|"))


def test_an_access_point_is_marked_and_taken_out(devices, counted, fake):  # noqa: F811
    for host in fake.hosts[1:3]:
        host["Layer2Interface"] = "LAN4"
    counted(LAN4=3 * MB)
    speed = measures.speed(300_000)
    assert badge(devices, PHONE, "device_shared", way="LAN4") and speed in devices.table.set(PHONE, "last")
    devices.choose(PHONE)
    assert plain(i18n.text("hub_hint")) in plain(devices.details["text"])
    devices.choose(TV)
    devices.click("ui_hub")
    assert badge(devices, TV, "device_hub") and household.book().hubs == (TV,)
    assert plain(i18n.text("hub_note")) in plain(devices.details["text"])
    counted(LAN4=3 * MB)
    assert look(devices, PHONE) == "busy" and not badge(devices, TV, "device_busy") and not badge(devices, TV, "device_shared", way="LAN4")
    devices.choose(TV)
    assert plain(devices.buttons["ui_hub"]["text"]) == plain(i18n.text("ui_not_hub"))
    devices.click("ui_hub")
    assert household.book().hubs == () and not badge(devices, TV, "device_hub")


def test_the_second_count_waits_for_an_open_question(devices, window, counted, fake):  # noqa: F811
    box, _ = window._dialog("ui_rename")
    window._place(box)
    asked = len(fake.log)
    devices._measure()
    assert not window.worker and len(fake.log) == asked and devices.timer
    box.destroy()
    devices._take_over()
    devices.box.destroy()
    devices._measure()
    assert not window.worker and window.errors == []


def _says_soon(devices):
    return plain(i18n.text("usage_soon")) in _status(devices)


def test_the_place_of_the_numbers_is_taken_from_the_beginning(devices, window, counted, fake):  # noqa: F811
    window.root.deiconify()  # the dialogs of a hidden window have no place on the screen
    window.settle()
    assert _says_soon(devices)

    def place():
        window.root.update()
        return devices.table.winfo_rooty() - devices.box.winfo_rooty()

    before = place()
    counted(LAN4=3 * MB)
    assert not _says_soon(devices) and place() == before
    fake.counts = False
    devices.refresh()
    window.settle()
    assert not _says_soon(devices)


def test_a_problem_with_the_second_count_leaves_the_list_alone(devices, window, counted, fake):  # noqa: F811
    window.settings = config.update({"live": False})
    devices.choose(TV)
    fake.other_admin = True
    devices._measure()
    window.settle()
    assert not _says_soon(devices) and devices.table.selection() == (TV,)
    assert len(devices.home.rows) == 4 and devices.problem["text"].strip("\u202b\u202c") == ""
    assert devices.timer is None and devices.buttons["ui_refresh"]["state"] == "normal"


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_dialog_with_the_numbers(devices, window, counted, monkeypatch, language):  # noqa: F811
    counted(WIFI=3 * MB)
    i18n.set_language(language)
    shown = []
    monkeypatch.setattr(gui_home, "_facts", lambda dialog, box, lines: shown.extend(words for words, _ in lines))
    monkeypatch.setattr(gui_home, "_wait", lambda dialog, box: box.destroy())
    devices.click("ui_usage")
    assert len(shown) == 3 and "desktop" in shown[0] and "2.4" in shown[1]
    assert shown[2] == i18n.text("usage_note") and window.errors == []


def test_the_dialog_says_when_it_is_only_a_minimum(devices, window, counted, fake, pace, monkeypatch):  # noqa: F811
    counted(WIFI=3 * MB)
    pace.time += 300
    fake.traffic["WIFI"] = [0, 0, 0, 0]  # the router was started again
    counted(WIFI=2 * MB)
    shown = []
    monkeypatch.setattr(gui_home, "_facts", lambda dialog, box, lines: shown.extend(words for words, _ in lines))
    monkeypatch.setattr(gui_home, "_wait", lambda dialog, box: box.destroy())
    devices.click("ui_usage")
    age, down, up = measures.lasting(310), measures.size(2 * MB), measures.size(0)
    assert i18n.text("usage_least", age=age, down=down, up=up) in shown[1]


def test_the_pictures():
    data = icons.png(("wifi", ""), 16)
    width, height = struct.unpack(">II", data[16:24])
    pixels = zlib.decompress(data[data.index(b"IDAT") + 4 : data.index(b"IEND") - 8])
    assert (width, height) == (36, 16) and len(pixels) == 16 * (1 + 4 * 36)
    drawn = {name: icons.png((name,), 24) for name in icons.SHAPES}
    assert len(set(drawn.values())) == 11
    assert PC_IP not in str(data)
