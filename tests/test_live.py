"""The open list follows the router by itself, and stays out of the user's way."""

import threading
from dataclasses import replace
from datetime import timedelta

import fake_router
import pytest
from fake_router import GUEST, PC, PHONE, TV, host
from test_devices import control  # noqa: F401
from test_gui import pump, window  # noqa: F401
from test_gui_devices import devices  # noqa: F401
from test_usage import plain, states

from we_ip_changer import config, gui_home, household, i18n, locks
from we_ip_changer.control import Control
from we_ip_changer.errors import AppError, Cancelled
from we_ip_changer.i18n import text

MB = 1_000_000


def gets(fake, since=0):
    return [path.split("?")[0] for method, path, _ in fake.log[since:] if method == "GET" and "/api/" in path]


def tick(devices, window):  # noqa: F811
    """What the timer does, at once."""
    assert devices.timer
    window.root.after_cancel(devices.timer)
    devices._measure()
    window.settle()


# --- what is asked ---------------------------------------------------------------------------


def test_it_reads_little_changes_nothing_and_logs_out(control, fake, pace):  # noqa: F811
    home = control.look()
    asked = len(fake.log)
    pace.time += 15
    fake.move("WIFI", 3 * MB)
    now = control.follow(home)
    assert gets(fake, asked) == ["/api/ntwk/sntp", "/api/ntwk/macfilter", "/api/system/HostInfo",
                                 "/api/ntwk/lan_info", "/api/ntwk/wifi_info"]  # fmt: skip
    assert fake.session is None and states(now.usage.devices) == {PC: None, PHONE: None, TV: None}
    posts = [path for method, path, _ in fake.log[asked:] if method == "POST"]
    assert posts == ["/api/system/user_login", "/api/system/user_logout"]


def test_somebody_who_comes_or_goes_shows_with_the_time(control, fake, pace):  # noqa: F811
    home = control.look()
    pace.time += 15
    fake.hosts.append(host(GUEST, "visitor", "192.168.1.30"))
    fake.hosts[1]["Active46"] = False
    asked = len(fake.log)
    now = control.follow(home)
    assert now.row(GUEST).new and now.strangers == ("visitor",) and not now.row(PHONE).device.active
    assert "/api/system/loginfo" in gets(fake, asked), "the log says when that was"
    asked, pace.time = len(fake.log), pace.time + 15
    control.follow(now)
    assert "/api/system/loginfo" not in gets(fake, asked), "nobody moved"


def test_the_log_is_read_again_before_it_is_out_of_date(control, fake, pace):  # noqa: F811
    fake.join(PHONE, at=fake.now() - timedelta(hours=1))
    home = control.look()
    for _ in range(20):
        pace.time += 15
        home = control.follow(home)
        assert home.presence.fresh and home.presence.since(PHONE)
    assert gets(fake).count("/api/system/loginfo") <= 7


def test_a_cut_from_the_phone_shows_and_an_ended_one_goes(control, fake, pace):  # noqa: F811
    home = control.look()
    Control(control.service).cut([PHONE], timedelta(minutes=5))
    pace.time += 15
    home = control.follow(home)
    assert home.row(PHONE).cut
    pace.time += 400
    assert not control.follow(home).row(PHONE).cut and fake.rules == []


def test_a_message_about_the_last_cut_stays(control, fake):  # noqa: F811
    assert control.follow(replace(control.look(), left_out=("TV",))).left_out == ("TV",)


def test_it_never_waits_and_stops_between_two_questions(control, fake, pace):  # noqa: F811
    home = control.look()
    fake.other_admin, asked, before = True, len(fake.log), pace.time
    with pytest.raises(AppError) as caught:
        control.follow(home)
    assert caught.value.code == "login_duplicate" and pace.time == before
    assert sum(method == "POST" and "login" in path for method, path, _ in fake.log[asked:]) == 1
    fake.other_admin = False
    with locks.hold(locks.ROUTER), pytest.raises(AppError) as caught:
        control.follow(home)
    assert caught.value.code == "router_busy" and pace.time == before
    pace.cancel.set()
    with pytest.raises(Cancelled):
        control.follow(home)
    assert fake.session is None


# --- whoever wants something from the router waits for it ----------------------------------------


def test_an_action_waits_for_somebody_who_reads(control, fake, pace):  # noqa: F811
    """A phone with an open list has the router for about three seconds at a time."""
    fake.other_admin = True
    pace.at(pace.time + 4, lambda: setattr(fake, "other_admin", False))
    assert control.look().rows
    fake.other_admin = True
    with pytest.raises(AppError) as caught:
        control.look()
    assert caught.value.code == "login_duplicate"
    fake.other_admin = False


def test_an_action_waits_for_the_same_computer_too(control, pace):  # noqa: F811
    held = locks.hold(locks.ROUTER)
    held.__enter__()
    pace.at(pace.time + 4, lambda: held.__exit__(None, None, None))
    assert control.look().rows
    with locks.hold(locks.ROUTER), pytest.raises(AppError) as caught:
        control.look()
    assert caught.value.code == "router_busy"


def test_a_wrong_password_is_sent_only_once(control, fake):  # noqa: F811
    old, fake_router.PASSWORD = fake_router.PASSWORD, "changed"
    try:
        with pytest.raises(AppError) as caught:
            control.look()
    finally:
        fake_router.PASSWORD = old
    assert caught.value.code == "saved_password_wrong" and fake.failures == 1


def test_names_from_two_threads_are_all_kept():
    keys = [f"00:00:5E:00:53:{n:02X}" for n in range(16, 48)]
    household.rename(keys[:1], "first")
    both = [threading.Thread(target=lambda part=part: [household.rename([key], key) for key in part])
            for part in (keys[1:16], keys[16:])]  # fmt: skip
    for one in both:
        one.start()
    for one in both:
        one.join()
    assert set(household.book().names) == set(keys)


# --- in the window -------------------------------------------------------------------------------


def test_the_list_refreshes_alone_and_says_when(devices, window, fake, pace):  # noqa: F811
    assert devices.live.get() and plain(devices.fresh["text"]).startswith(plain(text("live_at", time="")))
    devices.choose(TV)
    fake.hosts.append(host(GUEST, "visitor", "192.168.1.30"))
    pace.time += 15
    tick(devices, window)
    assert devices.table.exists(GUEST) and devices.table.selection() == (TV,) and devices.timer
    assert all(devices.buttons[name]["state"] == "normal" for name in ("ui_cut", "ui_refresh", "ui_rename"))


def test_no_button_is_blocked_meanwhile(devices, window, fake, monkeypatch):  # noqa: F811
    """And what the user does counts: the older answer comes later and is thrown away."""
    go, real, began = threading.Event(), Control.follow, threading.Event()

    def slow(self, home):
        found = real(self, home)
        began.set()
        go.wait(10)
        return found

    monkeypatch.setattr(Control, "follow", slow)
    devices.choose(PHONE)
    window.root.after_cancel(devices.timer)
    devices._measure()
    assert began.wait(10) and devices.buttons["ui_cut"]["state"] == "normal"
    assert not window.worker, "the window is not busy either"
    devices.buttons["ui_cut"].invoke()
    while window.worker:
        window.root.update()
    assert devices.home.row(PHONE).cut
    go.set()
    window.settle()
    assert devices.home.row(PHONE).cut, "not as it was before the cut"
    assert devices.timer and window.errors == []


@pytest.fixture
def slow(monkeypatch):
    """A look whose answer is ready but arrives only after `go`."""
    go, began, real = threading.Event(), threading.Event(), Control.follow

    def follow(self, home):
        found = real(self, home)
        began.set()
        go.wait(10)
        return found

    monkeypatch.setattr(Control, "follow", follow)
    yield go, began
    go.set()


def test_nothing_changes_under_a_question(devices, window, fake, slow):  # noqa: F811
    """The list was read before the question opened, and the answer arrives while it is open."""
    go, began = slow
    fake.hosts = [h for h in fake.hosts if h["MACAddress"] != TV]
    window.root.after_cancel(devices.timer)
    devices._measure()
    assert began.wait(10)
    box, _ = window._dialog("ui_rename")
    window._place(box)
    window.root.update()
    before = devices.home
    go.set()
    window.settle()
    assert devices.home is before and devices.home.row(TV).device.active and devices.timer
    box.destroy()
    devices.box.grab_set()  # as after every question
    tick(devices, window)
    assert not (devices.home.row(TV) and devices.home.row(TV).device.active)


def test_an_answer_for_a_closed_list(devices, window, fake, slow):  # noqa: F811
    go, began = slow
    window.root.after_cancel(devices.timer)
    devices._measure()
    assert began.wait(10)
    devices.box.destroy()
    before = devices.home
    go.set()
    window.settle()
    assert window.errors == [] and devices.timer is None and devices.home is before and fake.session is None


def test_it_waits_while_the_user_answers_a_question(devices, window, fake):  # noqa: F811
    box, _ = window._dialog("ui_rename")
    window._place(box)
    asked = len(fake.log)
    tick(devices, window)
    assert len(fake.log) == asked and devices.timer
    box.destroy()
    devices._take_over()


def test_closing_ends_it_at_once(devices, window, fake):  # noqa: F811
    devices.box.destroy()
    assert devices.timer is None and window.stop_aside.is_set()
    asked = len(fake.log)
    devices._measure()
    window.settle()
    assert len(fake.log) == asked and window.errors == []


def test_the_program_can_be_closed_while_it_reads(devices, window, fake):  # noqa: F811
    window.root.after_cancel(devices.timer)
    devices._measure()
    reading = window.aside
    window.close()
    reading.join(10)
    assert not reading.is_alive() and fake.session is None and window.errors == []


def test_the_switch(devices, window, fake):  # noqa: F811
    devices.switch.invoke()
    assert not config.load().live and devices.timer is None
    devices.click("ui_refresh")
    asked = len(fake.log)
    tick(devices, window)
    assert len(gets(fake, asked)) == 2, "only the second count, as ever"
    assert devices.timer is None
    devices.switch.invoke()
    pump(window, 0.3)
    window.settle()
    assert config.load().live and devices.timer


@pytest.mark.parametrize("seconds", ["10", "15", "30"])
def test_how_often(devices, window, monkeypatch, seconds):  # noqa: F811
    window.settings = config.update({"live_seconds": seconds})
    asked = []
    monkeypatch.setattr(devices, "_measure_later", lambda pause: asked.append(pause))
    window.root.after_cancel(devices.timer)
    devices.timer = None
    devices._measure()
    window.settle()
    assert asked == [int(seconds)]


def test_a_router_that_is_taken_is_asked_again_later(devices, window, fake):  # noqa: F811
    fake.other_admin = True
    tick(devices, window)
    assert devices.timer and plain(devices.fresh["text"]) == plain(text("live_waits")) and plain(devices.problem["text"]) == ""
    fake.other_admin = False
    tick(devices, window)
    assert plain(devices.fresh["text"]).startswith(plain(text("live_at", time="")))


def test_a_refused_login_is_never_tried_again(devices, window, fake):  # noqa: F811
    """Three of them lock the router."""
    fake.failures = 3
    tick(devices, window)
    assert devices.timer is None and not devices.live.get() and config.load().live
    assert plain(devices.problem["text"]) == plain(text("login_locked"))


def test_nothing_moves_while_all_fits(devices, window, fake, pace, monkeypatch):  # noqa: F811
    moved, devices.fitted, window.space = [], None, (3000, 2000)  # on a small screen it may not fit
    devices.box.maxsize(3000, 2000)
    devices.refresh()
    window.settle()
    monkeypatch.setattr(type(window), "_place", lambda self, box: moved.append(box))
    monkeypatch.setattr(devices, "_place_own", lambda: moved.append("own"))
    lines = devices.table.get_children()
    for _ in range(3):
        pace.time += 15
        fake.move("WIFI", 3 * MB)
        tick(devices, window)
    assert moved == [] and devices.table.get_children() == lines


# --- how long ago, in words ------------------------------------------------------------------------


@pytest.mark.parametrize("seconds, arabic, english", [
    (12, "ثواني", "seconds"), (60, "دقيقة", "1 minute"), (150, "دقيقتين", "2 minutes"), (300, "5 دقايق", "5 minutes"),
    (900, "ربع ساعة", "15 minutes"), (1020, "17 دقيقة", "17 minutes"), (1800, "نص ساعة", "half an hour"),
    (3600, "ساعة", "1 hour"), (3600 * 1.8, "ساعة ونص", "1 hour and a half"), (7200, "ساعتين", "2 hours"),
    (3600 * 5, "5 ساعات", "5 hours"), (3600 * 13, "13 ساعة", "13 hours"), (86400, "يوم", "1 day"),
    (86400 * 2, "يومين", "2 days"), (86400 * 12, "12 يوم", "12 days"), (86400 * 65, "شهرين", "2 months"), (-3, "ثواني", "seconds"),
])  # fmt: skip
def test_how_long_in_words(seconds, arabic, english):
    for language, said in ("ar", arabic), ("en", english):
        i18n.set_language(language)
        assert gui_home.span(seconds) == said


def test_the_last_activity_is_a_sentence(devices, window, fake, pace, control):  # noqa: F811
    fake.hosts[2]["Layer2Interface"] = "LAN4"
    home = control.look()
    pace.time += 15
    fake.move("LAN4", 3 * MB)
    home = control.follow(home)
    assert home.busy(home.row(TV))
    pace.time += 300
    home = control.follow(home)
    i18n.set_language("ar")
    assert next(gui_home.glance(home, home.row(TV)))[0] == "آخر نشاط من 5 دقايق"
