"""The dialogs for cuts that begin later, and the colour themes."""

import sys
import time
import tkinter as tk
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from conftest import MONDAY_EVENING
from fake_router import PC, PHONE, TV
from test_gui import dialog, paragraphs, press, walk, window  # noqa: F401
from test_gui_devices import REAL_LENGTH, devices, inner  # noqa: F401
from test_gui_home import contrast, lines_are_easy_to_read

from we_ip_changer import autostart, config, gui, gui_devices, gui_home, gui_plans, household, i18n, plans, themes, watcher
from we_ip_changer.control import Control
from we_ip_changer.i18n import text

HOUR = timedelta(hours=1)


@pytest.fixture
def started(monkeypatch):
    calls = []
    monkeypatch.setattr(autostart, "start_now", lambda: calls.append(1) or True)
    return calls


# --- now or later --------------------------------------------------------------------------------------


def ask(devices, window, *acts):  # noqa: F811
    return inner(window, lambda: REAL_LENGTH(devices, "phone", starts=True), lambda box: [act(box) for act in acts])


def key(name):
    """Its whole text: "5 minutes" is a part of "In 5 minutes"."""
    def act(box):
        shown = [c for c in walk(box) if isinstance(c, tk.Button) and c["text"].strip(gui.RTL_START + gui.RTL_END) == text(name)]
        shown[0].invoke()
    return act


def fill(*values):
    def act(box):
        fields = [c for c in walk(box) if isinstance(c, tk.Entry)]
        for field, value in zip(fields, values, strict=False):
            field.delete(0, "end")
            field.insert(0, value)
    return act


@pytest.mark.parametrize("start, expected", [("later_0", None), ("later_5", 5), ("later_15", 15), ("later_60", 60)])
def test_when_it_begins(devices, window, start, expected):  # noqa: F811
    answer = ask(devices, window, key(start), key("length_hours_1"))
    assert answer == (expected and timedelta(minutes=expected), HOUR)


def test_now_unless_something_else_is_chosen(devices, window):  # noqa: F811
    assert ask(devices, window, key("length_days_30")) == (None, timedelta(days=30))
    assert ask(devices, window, key("ui_until_restored")) == (None, None)
    assert ask(devices, window, key("ui_cancel")) is gui_devices.GIVEN_UP


def test_any_time(devices, window):  # noqa: F811
    assert ask(devices, window, key("later_other"), fill("2", "40"), key("length_minutes_5")) == (
        timedelta(hours=2, minutes=40), timedelta(minutes=5))  # fmt: skip


@pytest.mark.parametrize("typed", [("0", "0"), ("x", "0"), ("", ""), ("145", "0"), ("-1", "0"), ("9" * 20, "0")])
def test_a_wrong_time(devices, window, typed):  # noqa: F811
    seen = []
    assert ask(devices, window, key("later_other"), fill(*typed), key("length_minutes_5"),
               lambda box: seen.extend(paragraphs(box))) is gui_devices.GIVEN_UP  # fmt: skip
    assert text("later_wrong", days=6) in seen


@pytest.mark.parametrize("length", ["ui_until_restored", "length_days_7", "length_days_30"])
def test_what_begins_later_needs_an_end_that_the_router_can_count(devices, window, length):  # noqa: F811
    seen = []
    assert ask(devices, window, key("later_5"), key(length), lambda box: seen.extend(paragraphs(box))) is gui_devices.GIVEN_UP
    assert text("later_length", days=6) in seen


def test_it_says_what_needs_this_computer(devices, window):  # noqa: F811
    seen = []

    def look(box):
        seen.append(paragraphs(box))

    ask(devices, window, look, key("later_5"), look, key("later_0"), look)
    assert [text("later_note") in s for s in seen] == [False, True, False]
    assert [text("later_now_note") in s for s in seen] == [True, False, True]


def test_a_guest_and_the_whole_home_begin_now(devices, window):  # noqa: F811
    def look(box):
        assert not any(isinstance(c, tk.Button) and text("later_5") in c["text"] for c in walk(box))
        assert not any(isinstance(c, tk.Button) and text("length_days_30") in c["text"] for c in walk(box))

    inner(window, lambda: REAL_LENGTH(devices, "phone", guest=True), look)
    inner(window, lambda: REAL_LENGTH(devices, "phone"), look)


def test_a_cut_for_later_is_planned(devices, window, fake, started, monkeypatch):  # noqa: F811
    devices.later = timedelta(minutes=15)
    devices.choose(PHONE)
    devices.click("ui_cut")
    [plan] = plans.load()
    assert devices.asked == [("ask_cut_later", "main")] and fake.rules == []
    assert (plan.kind, plan.keys, plan.length, plan.sure) == (plans.ONCE, (PHONE,), 60, False)
    assert 14 * 60 < plan.at - time.time() <= 16 * 60 and plan.at % 60 == 0
    start = i18n.when(datetime.fromtimestamp(plan.at))
    assert text("device_planned", time=start) in devices.table.set(PHONE, "state")
    assert started == [], "the watcher runs already"
    monkeypatch.setattr(watcher, "is_running", lambda: False)
    devices.choose(TV)
    devices.click("ui_cut")
    assert started == [1] and len(plans.load()) == 2


def test_refused(devices, started):
    devices.later = timedelta(minutes=15)
    devices.answers[:] = [False]
    devices.choose(PHONE)
    devices.click("ui_cut")
    assert plans.load() == () and started == []


def test_the_question_for_a_long_cut(devices, fake):
    devices.length = timedelta(days=20)
    devices.choose(PHONE)
    devices.click("ui_cut")
    assert devices.asked == [("ask_cut_long", "main")] and fake.offline() == {PHONE}


# --- periods -------------------------------------------------------------------------------------------


def about(*keys):
    return {"keys": keys, "person": False, "sure": False}


def periods(devices, window, *lines, act=key("ui_start_plan"), days=()):  # noqa: F811
    def write(box):
        while len(box.fields) < len(lines):
            box.more.invoke()
        for pair, values in zip(box.fields, lines, strict=False):
            for field, value in zip(pair, values, strict=True):
                field.set(value)
        for day in days:
            box.days[day].set(False)
        act(box)

    return inner(window, lambda: gui_plans.ask_periods(devices, "phone", about(PHONE)), write)


def test_periods(devices, window):  # noqa: F811
    lines = ("10:00", "12:00"), ("1800", "19:30"), ("", ""), ("4", "5:30")
    plan = periods(devices, window, *lines, days=(4,))
    assert plan.periods == ((600, 720), (1080, 1170), (240, 330)) and plan.days == (True,) * 4 + (False, True, True)
    plans.check(plan)


@pytest.mark.parametrize("lines, problem", [
    ([("", "")], "periods_none"), ([("10", "")], "daily_time"), ([("x", "11")], "daily_time"), ([("10", "10")], "periods_empty"),
    ([("10", "12"), ("11", "13")], "periods_overlap"),
])  # fmt: skip
def test_wrong_periods(devices, window, lines, problem):  # noqa: F811
    def look(box):
        assert text(problem) in paragraphs(box) and box.act["state"] == "disabled"
        box.act.invoke()
        assert box.winfo_exists()

    assert periods(devices, window, *lines, act=look) is None


def test_one_night_is_better_done_by_the_router(devices, window):  # noqa: F811
    def look(box):
        assert any(text("periods_use_daily") in p for p in paragraphs(box))

    periods(devices, window, ("22", "6"), act=look)


def test_not_more_periods_than_possible(devices, window):  # noqa: F811
    def look(box):
        assert len(box.fields) == plans.MOST_PERIODS and not box.more.winfo_manager()

    periods(devices, window, *[(str(2 * n), str(2 * n + 1)) for n in range(plans.MOST_PERIODS)], act=look)


# --- again and again --------------------------------------------------------------------------------------


def repeat(devices, window, act=key("ui_start_plan"), **values):  # noqa: F811
    def write(box):
        for name, value in values.items():
            if name in box.parts:
                box.parts[name].set(value)
            else:
                names, variable = box.menus[name]
                variable.set(next(shown for shown, option in names.items() if option == value))
        act(box)

    return inner(window, lambda: gui_plans.ask_repeat(devices, "phone", about(PHONE)), write)


def test_twice_in_this_hour(devices, window):  # noqa: F811
    plan = repeat(devices, window, times="2", length="5", gap="20", until="round")
    assert (plan.times, plan.length, plan.gap, plan.per, plan.random, plan.again) == (2, 5, 20, "hour", True, False)
    plans.check(plan)
    assert 0 <= plan.at - time.time() <= 60


def test_regular_every_day(devices, window):  # noqa: F811
    plan = repeat(devices, window, per="day", times="6", length="120", gap="60", order="regular")
    assert (plan.per, plan.times, plan.random, plan.again) == ("day", 6, False, True)


@pytest.mark.parametrize("values, problem, params", [
    ({"gap": "4"}, "repeat_gap_short", {"least": 5}), ({"times": "5"}, "repeat_full", {"most": 4}),
    ({"length": "120"}, "repeat_full", {"most": 0}), ({"times": "x"}, "plan_number", {}), ({"times": "0"}, "repeat_full", {"most": 4}),
])  # fmt: skip
def test_what_does_not_fit(devices, window, values, problem, params):  # noqa: F811
    def look(box):
        assert text(problem, **params) in paragraphs(box) and box.act["state"] == "disabled"

    assert repeat(devices, window, act=look, **values) is None


# --- what there is ------------------------------------------------------------------------------------------


@pytest.fixture
def family(devices, window):  # noqa: F811
    household.rename([PHONE, TV], "Sam")
    devices.refresh()
    window.settle()
    devices.choose(gui_devices.CARD + PHONE)
    return devices


def test_a_plan_for_a_whole_person(family, window, started, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui_plans, "ask_repeat", lambda dialog, name, who: plans.Plan(plans.REPEAT, length=5, times=2, gap=20, **who))
    monkeypatch.setattr(family, "_which", lambda back: family._mates(family.row))
    inner(window, lambda: family.click("ui_plans"), key("ui_repeat"))
    [plan] = plans.load()
    assert set(plan.keys) == {PHONE, TV} and plan.person and not plan.sure and family.asked == []


@pytest.mark.parametrize("mac", [PC, PHONE])
def test_no_repeated_cuts_for_protected_devices(devices, window, mac):  # noqa: F811
    household.protect([PHONE], True)
    devices.refresh()
    window.settle()
    devices.choose(mac)

    def look(box):
        assert [b["state"] for b in box.more] == ["normal", "disabled"] and text("repeat_guarded") in paragraphs(box)

    inner(window, lambda: devices.click("ui_plans"), look)


@pytest.mark.parametrize("answers, made", [([False], 0), ([True, False], 0), ([True, True], 1)])
def test_periods_for_a_protected_device_ask_twice(devices, window, started, monkeypatch, answers, made):  # noqa: F811
    monkeypatch.setattr(gui_plans, "ask_periods", lambda dialog, name, who: plans.Plan(plans.HOURS, periods=((600, 660),), **who))
    devices.answers[:] = answers
    devices.choose(PC)
    inner(window, lambda: devices.click("ui_plans"), key("ui_periods"))
    assert len(plans.load()) == made and all(p.sure for p in plans.load())
    assert [k for k, _ in devices.asked] == ["ask_cut_guarded", "ask_cut_guarded_again"][: len(answers)]


def test_a_guest_has_no_plans(devices, window, fake):  # noqa: F811
    devices.choose(PHONE)
    devices.click("ui_guest")
    devices.choose(PHONE)

    def look(box):
        assert [b["state"] for b in box.more] == ["disabled", "disabled"]
        assert text("daily_guest", name="phone") in paragraphs(box)

    inner(window, lambda: devices.click("ui_plans"), look)


def test_the_list_of_plans_and_its_stop_button(devices, window, fake, pace, started):  # noqa: F811
    pace.time = time.time() - MONDAY_EVENING.timestamp()  # the router lives now, like the window
    devices.refresh()
    window.settle()
    now = pace.clock()
    going = plans.add(plans.Plan(plans.REPEAT, at=now - 60, times=1, length=30, gap=20, **about(PHONE)))
    soon = (datetime.now().hour + 3) % 24 * 60  # never now, whatever time it is
    other = plans.add(plans.Plan(plans.HOURS, periods=((soon, soon + 30),), **about(PHONE)))
    plans.add(plans.Plan(plans.ONCE, at=now + 7200, length=60, **about(TV)))
    watcher.Watcher(Control(window_service(window, pace)).service, lambda *a, **k: None)._follow_plans()
    devices.refresh()
    window.settle()
    assert fake.offline() == {PHONE}
    devices.choose(PHONE)

    def stop(box):
        assert len(box.stops) == 2 and text("plans_note") in paragraphs(box)
        box.stops[0].invoke()

    inner(window, lambda: devices.click("ui_plans"), stop)
    window.settle()
    assert fake.offline() == set() and fake.rules == []
    assert going.id not in [p.id for p in plans.load()] and other in plans.load()
    before = len(fake.log)
    devices.choose(PHONE)
    inner(window, lambda: devices.click("ui_plans"), lambda box: box.stops[0].invoke())
    assert [p.kind for p in plans.load()] == [plans.ONCE]
    assert not any(method == "POST" and "Rule" in path for method, path, _ in fake.log[before:]), "nothing was cut"


def window_service(window, pace):  # noqa: F811
    from we_ip_changer.service import Service

    return Service(lambda *a, **k: None, pace)


def test_it_says_when_the_watcher_does_not_run(devices, window, monkeypatch):  # noqa: F811
    plans.add(plans.Plan(plans.ONCE, at=time.time() + 600, length=60, **about(PHONE)))
    devices._fill()
    assert text("plans_asleep") not in one(devices)
    monkeypatch.setattr(watcher, "is_running", lambda: False)
    devices._fill()
    assert text("plans_asleep") in one(devices)


def one(devices):  # noqa: F811
    return " ".join(c["text"].replace("\n", " ") for c in walk(devices.box) if isinstance(c, tk.Label))


@pytest.mark.parametrize("state, told", [(autostart.ON, False), (autostart.UNSUPPORTED, False), (autostart.OFF, True), (autostart.STALE, True)])
def test_it_says_when_the_watcher_does_not_start_with_windows(devices, window, monkeypatch, state, told):  # noqa: F811
    monkeypatch.setattr(autostart, "state", lambda: state)
    devices.choose(PHONE)
    inner(window, lambda: devices.click("ui_plans"), lambda box: seen.extend(paragraphs(box)) if (seen := out) is not None else 0)
    assert (text("plans_autostart") in out) == told
    out.clear()


out = []


def test_a_device_with_plans_is_not_forgotten(devices, window, fake):  # noqa: F811
    from fake_router import MADE_UP

    household.rename([MADE_UP], "old")
    plans.add(plans.Plan(plans.HOURS, periods=((600, 660),), **about(MADE_UP)))
    devices.filter("all") if hasattr(devices, "filter") else None
    assert plans.of([MADE_UP])


@pytest.mark.parametrize("language", i18n.languages())
def test_every_plan_has_its_sentence(language):
    i18n.set_language(language)
    said = set()
    for per in plans.ROUNDS:
        for again in (True, False):
            for chance in (True, False):
                for length in (1, 5, 90, 120):
                    said.add(gui_plans.describe(plans.Plan(plans.REPEAT, (PHONE,), times=2, length=length, gap=20, per=per, again=again, random=chance), 0))
    assert len(said) == 32
    some = plans.Plan(plans.HOURS, (PHONE,), periods=((1080, 1170), (600, 720)))
    assert "10:00" in gui_plans.describe(some, 0) and "19:30" in gui_plans.describe(some, 0)
    only = replace(some, days=(False,) * 4 + (True, False, False))
    assert text("day_4") in gui_plans.describe(only, 0) and text("day_3") not in gui_plans.describe(only, 0)
    assert gui_plans.describe(plans.Plan(plans.ONCE, (PHONE,), at=time.time(), length=5), 0)


# --- on a small screen ---------------------------------------------------------------------------------------


def lengths(devices):  # noqa: F811
    REAL_LENGTH(devices, "phone", starts=True)


def six_periods(devices):  # noqa: F811
    gui_plans.ask_periods(devices, "phone", about(PHONE))


def repeats(devices):  # noqa: F811
    gui_plans.ask_repeat(devices, "phone", about(PHONE))


def all_plans(devices):  # noqa: F811
    for _ in range(9):
        plans.add(plans.Plan(plans.REPEAT, at=time.time(), times=2, length=5, gap=20, random=True, **about(PHONE)))
    plans.up_to_date(time.time())
    gui_plans.show(devices, [devices.home.row(PHONE)], "phone")


@pytest.mark.parametrize("language", i18n.languages())
@pytest.mark.parametrize("size", [100, 150])
@pytest.mark.parametrize("show", [lengths, six_periods, repeats, all_plans])
def test_the_dialogs_fit_on_a_small_screen(window, linked, fake, monkeypatch, language, size, show):  # noqa: F811
    if sys.platform != "win32" and size > 100:
        pytest.skip("GitHub's Linux has no Arabic font like that of Windows, and draws it much wider")
    window.speak(language)
    window.text_size = size
    window._show_idle()
    window.settle()
    devices = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    monkeypatch.setattr(window, "space", (window.px(1024 - 40), window.px(768 - 100)))

    def measure(box):
        for act in (lambda: None, *((lambda: press(box, "later_other"),) if show is lengths else ()),
                    *((box.more.invoke,) * 2 if show is six_periods else ())):  # fmt: skip
            act()
            box.update_idletasks()
            needed = box.winfo_reqwidth(), box.winfo_reqheight()
            assert needed[0] <= window.space[0] and needed[1] <= window.space[1]

    inner(window, lambda: show(devices), measure)


# --- the themes ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", themes.THEMES)
def test_a_theme_is_easy_to_read(name):
    colors = themes.colors(name)
    assert colors.keys() == themes.colors("navy").keys()
    for back in ("back", "card"):
        for fore in ("text", "dim", "title", "good", "warn", "bad"):
            assert contrast(colors[fore], colors[back]) >= 4.5, (fore, back)
    for button in ("main", "stop", "plain", "line"):
        assert contrast("#ffffff", colors[button]) >= 4.5, button
    assert contrast(colors["text"], colors["plain"]) >= 4.5 and contrast(colors["title"], colors["line"]) >= 4.5
    assert contrast(colors["off_text"], colors["off"]) >= 4
    assert contrast(colors["main"], colors["plain"]) >= 1.5, "the chosen button"
    assert contrast(colors["plain"], colors["card"]) >= 1.3, "a button on its card"


@pytest.mark.parametrize("name", themes.THEMES)
def test_the_chosen_line_does_not_look_protected(name):
    chosen, safe = themes.colors(name)["line"], gui_devices.LOOKS["safe"][1]
    assert sum((int(chosen[i : i + 2], 16) - int(safe[i : i + 2], 16)) ** 2 for i in (1, 3, 5)) ** 0.5 >= 40


@pytest.mark.parametrize("name", themes.THEMES)
def test_the_list_keeps_its_meaning(devices, window, name):  # noqa: F811
    usual = {look: colors for look, colors in gui_devices.LOOKS.items()}
    devices.box.destroy()
    window.settings = config.update({"theme": name})
    window._rebuild()
    window.settle()
    again = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    lines_are_easy_to_read(again)
    back = themes.colors(name)["back"]
    assert gui.COLORS["back"] == back == window.root["bg"] and again.table.tag_configure("on")["background"] == back
    for look, (fore, behind) in usual.items():
        if behind:
            assert again.table.tag_configure(look)["background"] == behind and contrast(fore, behind) >= 4.5
            assert behind != back
    again.box.destroy()


def test_a_theme_is_chosen_in_the_settings(window):  # noqa: F811
    window.open_settings()
    box = dialog(window)
    press(box, "group_interface")
    menu = next(c for c in walk(box) if isinstance(c, tk.OptionMenu) and text("choice_navy") in c["text"])
    menu["menu"].invoke(1)
    press(box, "ui_save")
    window.settle()
    assert config.load().theme == "charcoal" and gui.COLORS["back"] == themes.THEMES["charcoal"]["back"]
    assert {str(c["bg"]) for c in walk(window.root) if isinstance(c, tk.Frame)} <= set(themes.colors("charcoal").values())
    assert gui_home.WIDTH  # the module is in use
