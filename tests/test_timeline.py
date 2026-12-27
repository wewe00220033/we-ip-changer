"""When a device was here: from the router's own log and from the times when the list was open."""

import json
from datetime import datetime, timedelta

import pytest
from fake_router import GUEST, MADE_UP, PC, PHONE, TV
from test_devices import control  # noqa: F401
from test_gui import window  # noqa: F401
from test_gui_devices import devices  # noqa: F401
from test_usage import counted, later, plain  # noqa: F401

from we_ip_changer import gui_devices, gui_home, household, i18n, measures, timeline
from we_ip_changer.errors import AppError
from we_ip_changer.i18n import text
from we_ip_changer.routers.huawei_hg630 import parse_log
from we_ip_changer.timeline import AWAY, BUSY, ONLINE, days, note, read

MB = 1_000_000
NOON = datetime(2026, 3, 2, 12, 0)
HERE = NOON.timestamp()
OLD = datetime(2010, 1, 1, 2, 0)  # what the router believes right after a restart


def at(minutes, seconds=0):
    return NOON + timedelta(minutes=minutes, seconds=seconds)


def spans(found):
    """Times as minutes from noon."""
    return [tuple(round((value - HERE) / 60, 2) for value in span[:2]) + tuple(span[2:]) for span in found]


# --- the units ------------------------------------------------------------------------------


def test_every_time_has_one_unit():
    ages = 0, 12, 59, 60, 300, 7200, 3 * 86400, 29 * 86400, 30 * 86400, 200 * 86400
    assert [plain(measures.age(n)) for n in ages] == ["0s", "12s", "59s", "1m", "5m", "2h", "3d", "29d", "1mo", "6mo"]
    assert [measures.unit(n) for n in ages] == ["s", "s", "s", "m", "m", "h", "d", "d", "mo", "mo"]


def test_how_long_something_was():
    lengths = 5, 60, 61, 5100, 7200, 7205, 86400 + 7200, 45 * 86400
    assert [plain(measures.lasting(n)) for n in lengths] == ["5s", "1m", "1m 1s", "1h 25m", "2h", "2h", "1d 2h", "1mo 15d"]


def test_speeds_sizes_and_the_signal():
    assert [plain(measures.speed(n)) for n in (0, 12_500, 125_000, 1_250_000)] == ["0 Kb/s", "100 Kb/s", "1.0 Mb/s", "10.0 Mb/s"]
    assert [plain(measures.size(n)) for n in (5, 3 * MB, 1234 * MB)] == ["<1 MB", "3 MB", "1.2 GB"]
    assert plain(measures.signal(-37)) == "-37 dBm"


@pytest.mark.parametrize("written", [measures.age(5), measures.speed(9e5), measures.size(9e7), measures.signal(-37), measures.hours("10:00", "11:00")])
def test_a_number_stays_in_order_and_on_one_line(written):
    assert written[0] == written[-1] == "\u200e" and " " not in written


# --- what the router writes -------------------------------------------------------------------


def reply(*lines, **shows):
    return {"LogContent": "\r\n".join(lines), "DisplayLevel": "Debug", "DisplayType": 0} | shows


def test_the_lines_of_the_log():
    found = parse_log(reply(
        "2026-03-02 12:05:00|User Level|Notice| 00:00:5e:00:53:01 is disconnected.",
        "2026-03-02 12:04:00|User Level|Notice|Sam&#39;s phone 02:00:5E:00:53:02 is connected.",
        "2026-03-02 12:03:00|User Level|Informational|admin login success", "half a line", "2026-13-02 12:00:00|a|b|c", "",
    ))  # fmt: skip
    assert found == [(at(3), None, False), (at(4), "02:00:5E:00:53:02", True), (at(5), "00:00:5E:00:53:01", False)]


def test_a_log_without_everything_says_nothing():
    line = "2026-03-02 12:05:00|User Level|Notice| 00:00:5E:00:53:01 is connected."
    assert parse_log(reply(line, DisplayLevel="Error")) is None and parse_log(reply(line, DisplayType=2)) is None
    for damaged in ([], {}, {"LogContent": "x"}, None):
        with pytest.raises(AppError):
            parse_log(damaged)


# --- from lines to times ----------------------------------------------------------------------


def test_who_was_there_before_the_log_begins():
    covered, there = read([(at(-60), None, False), (at(-50), PHONE, False), (at(-30), TV, True), (at(-20), PHONE, True)], NOON, HERE)
    assert spans(covered) == [(-60, 0)]
    assert spans(there[PHONE]) == [(-60, -50), (-20, 0)] and spans(there[TV]) == [(-30, 0)]


def test_lines_that_are_there_twice_or_missing():
    lines = [(at(-60), PHONE, True), (at(-50), PHONE, True), (at(-40), PHONE, False), (at(-30), PHONE, False), (at(-10), PHONE, True)]
    assert spans(read(lines, NOON, HERE)[1][PHONE]) == [(-60, -40), (-10, 0)]


def test_the_clock_of_the_router_is_another_one():
    lines = [(at(-60) + timedelta(hours=3), PHONE, True)]
    assert spans(read(lines, NOON + timedelta(hours=3), HERE)[1][PHONE]) == [(-60, 0)]


def test_a_restart():
    """Nobody saw the time between the last line and the first one after it, and what came before
    the router knew the time is put right before that moment."""
    lines = [(at(-60), PHONE, True), (at(-50), None, False),
             (OLD, None, False), (OLD + timedelta(seconds=30), PHONE, True), (OLD + timedelta(seconds=90), None, False),
             (at(-20), None, False)]  # fmt: skip
    covered, there = read(lines, NOON, HERE)
    assert spans(covered) == [(-60, -50), (-21.5, 0)] and spans(there[PHONE]) == [(-60, -50), (-21, 0)]


def test_who_leaves_first_after_a_restart_was_not_there_all_the_time():
    lines = [(at(-60), TV, True), (OLD, None, False), (OLD + timedelta(seconds=60), None, False), (at(-20), None, False), (at(-10), PHONE, False)]
    assert PHONE not in read(lines, NOON, HERE)[1]


def test_two_restarts_in_a_row():
    lines = [(at(-60), PHONE, True), (OLD, None, False), (OLD + timedelta(seconds=60), PHONE, True),
             (OLD, None, False), (OLD + timedelta(seconds=30), TV, True), (at(-20), None, False)]  # fmt: skip
    covered, there = read(lines, NOON, HERE)
    assert len(covered) == 3 and spans(there[TV]) == [(-20, 0)] and len(there[PHONE]) == 2
    assert there[PHONE][-1][1] <= covered[1][1] < covered[2][0] + 1


# --- added up -----------------------------------------------------------------------------------


def log(*lines, now=0):
    return read([(at(minute), key, joins) for minute, key, joins in lines], at(now), HERE + now * 60)


def test_short_breaks_are_not_shown():
    lines = [(-60, PHONE, True)]
    for minute in range(-55, -5, 5):
        lines += [(minute, PHONE, False), (minute + 0.2, PHONE, True)]
    lines += [(-5, PHONE, False), (-2, PHONE, True)]
    found = note(HERE, "r", {}, log(*lines))
    assert spans(found.joined[PHONE]) == [(-60, -5), (-2, 0)]


def test_the_log_is_added_to_what_is_known():
    note(HERE, "r", {}, log((-60, PHONE, True), (-30, TV, True), (-10, TV, False)))
    # The old lines are gone, and the phone has not moved since.
    found = note(HERE + 3600, "r", {}, log((-5, None, False), (20, TV, True), now=60), [PHONE, TV])
    assert spans(found.covered) == [(-60, 60)]
    assert spans(found.joined[PHONE]) == [(-60, 60)] and spans(found.joined[TV]) == [(-30, -10), (20, 60)]
    assert found.since(PHONE) == (HERE - 3600, True) and found.since(TV) == (HERE + 1200, False)


def test_what_the_log_has_lost_stays_unknown():
    note(HERE, "r", {}, log((-60, PHONE, True)))
    found = note(HERE + 36000, "r", {}, log((500, None, False), (550, PHONE, False), now=600))
    assert spans(found.covered) == [(-60, 0), (500, 600)]
    assert spans(found.times(PHONE)) == [(-60, 0, True), (0, 500, None), (500, 550, True), (550, 600, False)]
    assert found.since(PHONE) is None and found.left(PHONE) == HERE + 550 * 60


def test_without_a_new_log_nothing_is_claimed_about_now():
    note(HERE, "r", {}, log((-60, PHONE, True), (-60, TV, True), (-10, TV, False)))
    found = note(HERE + 7200, "r", {PHONE: ONLINE})
    assert found.since(PHONE) is None and found.left(TV) is None and found.met(PHONE) == HERE + 7200
    [day] = days(found, PHONE)
    assert [(span[0].hour, span[2]) for span in day.times] == [(12, None), (11, True), (0, None)]


def test_looks_that_follow_each_other_are_one():
    for seconds, state in (0, ONLINE), (10, BUSY), (70, ONLINE), (400, ONLINE), (420, AWAY), (430, AWAY):
        found = note(HERE + seconds, "r", {PHONE: state, TV: AWAY})
    assert found.seen == {PHONE: [(HERE, HERE + 70, BUSY), (HERE + 400, HERE + 400, ONLINE), (HERE + 420, HERE + 430, AWAY)]}


def test_the_file_is_limited(home):
    for n in range(700):
        found = note(HERE + n * 600, "r", {PHONE: ONLINE})
    assert len(found.seen[PHONE]) == timeline.MOST and timeline._file().stat().st_size < 20_000
    assert note(HERE + 40 * 86400, "r", {TV: ONLINE}).seen.keys() == {TV}, "a month is enough"


def test_another_router_damage_or_an_old_clock_is_a_new_beginning(home):
    note(HERE, "r", {PHONE: ONLINE}, log((-60, PHONE, True)))
    assert note(HERE + 10, "other", {TV: ONLINE}).joined == {}
    for damage in ("", "[]", "{}", '{"router":"r","covered":5}', '{"router":"r","covered":[],"joined":{"a":[1]},"seen":{}}'):
        timeline._file().write_text(damage)
        found = note(HERE, "r", {PHONE: ONLINE})
        assert found.covered == () and list(found.seen) == [PHONE], damage
    assert json.loads(timeline._file().read_text())["router"] == "r"
    assert note(HERE - 9000, "r", {TV: ONLINE}).seen == {TV: [(HERE - 9000, HERE - 9000, ONLINE)]}, "nothing from later"


def test_a_report_ends_every_day_at_midnight():
    found = note(HERE, "r", {}, log((-15 * 60, PHONE, True), (-60, PHONE, False)))
    today, before = days(found, PHONE)
    assert [(b.strftime("%d %H:%M"), e.strftime("%d %H:%M"), on) for b, e, on in today.times] == [
        ("02 11:00", "02 12:00", False), ("02 00:00", "02 11:00", True)]  # fmt: skip
    assert today.joined == 11 * 3600 and today.unknown == 0
    assert [on for _, _, on in before.times] == [True, None] and before.joined == 3 * 3600 and before.unknown == 21 * 3600


# --- with a router ------------------------------------------------------------------------------


def test_the_list_reads_the_log_once_and_only_reads(control, fake):  # noqa: F811
    fake.join(PHONE, name="phone", at=fake.now() - timedelta(minutes=90))
    home = control.look()
    assert home.glance(home.row(PHONE)) == (("over", 5400),) and home.glance(home.row(TV)) == (("over", 5400),)
    control.cut([PHONE], None)
    paths = [(method, path) for method, path, _ in fake.log]
    assert paths.count(("GET", "/api/system/loginfo")) == 2 and ("POST", "/api/system/loginfo") not in paths


def test_when_a_device_left(control, fake, pace):  # noqa: F811
    fake.join(PHONE, at=fake.now() - timedelta(hours=3))
    control.look()
    fake.join(PHONE, on=False)
    left = fake.now()
    fake.hosts[1]["Active46"] = fake.hosts[2]["Active46"] = False
    pace.time += 7200
    home = control.look()
    assert home.glance(home.row(PHONE)) == (("left", 7200),), "from the router, to the second"
    assert home.glance(home.row(MADE_UP)) == ()
    today = days(home.presence, PHONE)[0]
    assert today.times[0][0] == left and [on for _, _, on in today.times] == [False, True, None]


def test_the_list_is_slower_than_the_log(control, fake, pace):  # noqa: F811
    fake.join(PHONE, at=fake.now() - timedelta(hours=1))
    fake.join(PHONE, on=False)
    pace.time += 20
    control.look()  # it still counts as online there
    fake.hosts[1]["Active46"] = False
    pace.time += 280
    home = control.look()
    assert home.glance(home.row(PHONE)) == (("left", 300),)


def test_one_that_left_the_wifi_and_was_there_by_cable_later(control, fake, pace):  # noqa: F811
    fake.join(PHONE, at=fake.now() - timedelta(hours=1))
    fake.join(PHONE, on=False)
    pace.time += 3600
    control.look()  # online, whatever the log says
    fake.hosts[1]["Active46"] = False
    pace.time += 600
    home = control.look()
    assert home.glance(home.row(PHONE)) == (("last", 600),)


def test_a_device_on_a_cable_is_only_known_from_the_looks(control, fake, pace):  # noqa: F811
    fake.hosts[2]["Layer2Interface"] = "LAN4"
    fake.join(PHONE)
    home = control.look()
    assert home.glance(home.row(TV)) == (("here", 0),)
    fake.hosts[2]["Active46"] = False
    pace.time += 7200
    home = control.look()
    assert home.glance(home.row(TV)) == (("last", 7200),)
    [day] = days(home.presence, TV)
    assert day.times == () and [state for _, _, state in day.seen] == [ONLINE, AWAY]


def test_busy_and_idle(control, fake, pace):  # noqa: F811
    fake.hosts[2]["Layer2Interface"] = "LAN4"
    home = control.look()
    later(control, fake, pace, LAN4=3 * MB)
    home = control.measure(home)
    assert home.glance(home.row(TV)) == (("busy", 300_000),) and home.presence.seen[TV][-1][2] == BUSY
    pace.time += 300
    home = control.look()
    assert home.glance(home.row(TV)) == (("idle", 300),)


@pytest.mark.parametrize("problem", ["missing", "filtered", "clock"])
def test_the_list_works_without_the_log(control, fake, problem):  # noqa: F811
    fake.join(PHONE, at=fake.now() - timedelta(hours=1))
    if problem == "missing":
        fake.journal = None
    elif problem == "filtered":
        fake.journal_shows["DisplayLevel"] = "Error"
    else:
        fake.clock_status = "Unsynchronized"
    home = control.look()
    assert len(home.rows) == 4 and home.presence.covered == () and home.presence.met(PHONE)
    logins = [path for method, path, _ in fake.log if (method, path) == ("POST", "/api/system/user_login")]
    assert len(logins) == 1 and fake.session is None, "it is not worth another login"


# --- the same person? -------------------------------------------------------------------------------


def test_two_phones_of_one_model_are_not_mixed_up(control, fake):  # noqa: F811
    """Both have the same name on the router, but the user has said who they are."""
    from fake_router import host

    fake.hosts[1] = host(PHONE, "Phone-X", "192.168.1.8")
    fake.hosts.append(host(GUEST, "Phone-X", "192.168.1.20", active=False))
    household.rename([PHONE], "Sam")
    assert control.look().row(PHONE).looks_like == "Phone-X", "the other one is still nobody's"
    household.rename([GUEST], "Kim")
    home = control.look()
    assert home.row(PHONE).looks_like is None and home.row(GUEST).looks_like is None
    household.rename([GUEST], "")
    household.protect([GUEST], True)
    assert control.look().row(PHONE).looks_like is None


def test_a_name_that_the_user_gave_is_no_likeness(control, fake):  # noqa: F811
    from fake_router import host

    fake.hosts.append(host(GUEST, "Sam", "192.168.1.20", active=False))
    household.rename([PHONE], "Sam 2")
    household.rename([TV], "Sam")
    home = control.look()
    assert home.row(TV).looks_like is None and home.row(GUEST).looks_like is None


# --- in the window ------------------------------------------------------------------------------------


@pytest.fixture
def known(devices, window, fake, pace):  # noqa: F811
    """The phone joined, left and came back, and the television hangs on a cable."""
    fake.hosts[2]["Layer2Interface"] = "LAN4"
    now = fake.now()
    for hours, on in (5, True), (3, False), (2, True):
        fake.join(PHONE, on, at=now - timedelta(hours=hours))
    devices.refresh()
    window.settle()
    return devices


def test_the_line_shows_how_long_ago(known):
    names = {str(image): name for name, image in known.pictures.items()}
    assert plain(known.table.set(PHONE, "last")) == plain(text("glance_on", age=text("span_hour_2")))
    assert names[str(known.table.item(PHONE, "image")[0])][2] == "h"
    assert plain(known.table.set(TV, "last")) == text("glance_here") and names[str(known.table.item(TV, "image")[0])][2] == "s"
    known._filter("all")
    assert known.table.set(MADE_UP, "last") == "—" and names[str(known.table.item(MADE_UP, "image")[0])][2] == ""


def test_a_person_was_here_when_any_device_was(known, window, fake):  # noqa: F811
    household.rename([PHONE, MADE_UP], "Sam")
    known.refresh()
    window.settle()
    first = known.table.set(gui_devices.CARD + PHONE, "last")
    assert first == known.table.set(PHONE, "last") != known.table.set(MADE_UP, "last")
    household.rename([PHONE], "")
    household.rename([PHONE, TV], "Sam")
    fake.hosts[1]["Active46"] = False
    fake.join(PHONE, on=False)
    known.refresh()
    window.settle()
    assert plain(known.table.set(gui_devices.CARD + TV, "last")) == text("glance_here"), "one of them is there"


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_report(known, window, language):  # noqa: F811
    i18n.set_language(language)
    home = known.home
    said = [plain(words) for words, _ in gui_home.timeline_lines(home, home.row(PHONE))]
    whole = "\n".join(said)
    for key, times, age in (("on", "18:00 → 20:00", "2h"), ("off", "17:00 → 18:00", "1h"), ("on", "15:00 → 17:00", "2h"),
                            ("unknown", "00:00 → 15:00", "15h")):  # fmt: skip
        assert plain(text("timeline_" + key, times=times, age=age)) in whole
    assert plain(text("timeline_day", day=text("day_today"), age="4h")) in whole
    assert plain(text("timeline_note")) == said[-1]
    cable = [plain(words) for words, _ in gui_home.timeline_lines(home, home.row(TV))]
    assert plain(text("timeline_note_cable")) == cable[-1] and not any("→" in words for words in cable)
    never = [plain(words) for words, _ in gui_home.timeline_lines(home, home.row(MADE_UP))]
    assert text("timeline_nothing") in never


def test_the_report_says_whose_traffic_it_is(known, window, fake, pace):  # noqa: F811
    fake.move("LAN4", 50 * MB, 2 * MB)
    fake.move("WIFI", 70 * MB, 3 * MB)
    pace.time += 4 * 3600
    known.refresh()
    window.settle()
    home = known.home
    alone, shared = ("\n".join(plain(words) for words, _ in gui_home.timeline_lines(home, home.row(key))) for key in (TV, PHONE))
    assert "50 MB" in alone and text("timeline_alone") in alone
    assert "70 MB" in shared and text("timeline_shared", count=1) in shared


def test_the_button_and_a_double_click_open_the_report(known, window, monkeypatch):  # noqa: F811
    shown = []

    def look(dialog, box):
        texts = [c for frame in box.winfo_children() for c in frame.winfo_children() if c.winfo_class() == "Text"]
        shown.append(texts[0].get("1.0", "end"))
        box.destroy()

    monkeypatch.setattr(gui_home, "_wait", look)
    assert known.buttons["ui_timeline"]["state"] == "disabled"
    household.rename([PHONE, TV], "Sam")
    known.refresh()
    window.settle()
    known.table.selection_set(gui_devices.CARD + PHONE)
    window.root.update()
    known.click("ui_timeline")
    assert PHONE in shown[0] and TV in shown[0] and window.errors == []
    assert known.table.bind("<Double-1>")


def test_the_own_computer_is_in_the_report_too(known):
    home = known.home
    assert any(PC in words for words, _ in gui_home.timeline_lines(home, home.row(PC)))
