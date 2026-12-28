"""The dialogs for cuts around the prayers, on a pretend router."""

import json
import tkinter as tk
from dataclasses import replace
from datetime import date, timedelta

import pytest
from conftest import FakePace
from fake_router import GUEST, PC, PHONE, TV
from test_gui import dialog, paragraphs, press, walk, window  # noqa: F401
from test_gui_devices import devices, inner  # noqa: F401
from test_gui_plans import key, started  # noqa: F401

from we_ip_changer import gui, gui_prayer, household, i18n, prayer_plans, prayers, wording
from we_ip_changer.control import ALL, OTHERS
from we_ip_changer.i18n import text
from we_ip_changer.prayer_plans import CLOCK, Plan, Slot
from we_ip_changer.prayers import Place

MONDAY = date(2026, 3, 2)


@pytest.fixture
def moment(monkeypatch):
    """Ten minutes before dhuhr, or whatever a test says."""
    now = [prayers.at(MONDAY, 11 * 60 + 40, Place())]
    monkeypatch.setattr(prayer_plans, "clock", lambda: now[0])
    monkeypatch.setattr(FakePace, "clock", lambda self: now[0])
    monkeypatch.setattr(gui_prayer, "_seen", {})
    return now


@pytest.fixture
def prayer(devices, window, moment, monkeypatch, fake, started):  # noqa: F811
    """The open dialog. Every question is answered with yes, unless `devices.answers` has another."""
    waits = gui_prayer._wait
    monkeypatch.setattr(gui_prayer, "_wait", lambda dialog, box: window._place(box) if dialog is devices else waits(dialog, box))
    fake.now = lambda: prayers.wall(moment[0], Place())
    opened = gui_prayer.PrayerDialog(devices)
    window.root.update()

    def click(*name):
        opened.buttons[name if len(name) > 1 else name[0]].invoke()
        window.settle()

    opened.click = click
    yield opened
    if not window.closed and opened.box.winfo_exists():
        opened.box.destroy()


def words(box):
    return " ".join(paragraphs(box))


def plan(*slots, **more):
    return prayer_plans.keep(Plan(slots or gui_prayer._all(), **({"keys": (PHONE,)} | more)))


def redraw(prayer, window):  # noqa: F811
    prayer._draw()
    window.root.update()


# --- what it shows ----------------------------------------------------------------------------------


def test_the_times_of_today_and_nothing_planned(prayer):
    shown = [c["text"] for c in walk(prayer.box) if isinstance(c, tk.Label)]
    assert {"04:54", "06:20", "12:07", "15:26", "17:55", "19:12"} <= {*shown}
    assert text("prayer_none") in words(prayer.box) and ("ui_prayer_new" in prayer.buttons)


def test_a_plan_says_what_it_does_and_when_it_is_next(prayer, window):  # noqa: F811
    made = plan()
    redraw(prayer, window)
    said = words(prayer.box)
    assert text("prayer_next", names=text("prayer_dhuhr"), start=i18n.text("time_today", time="11:57", date=""), time="12:42") in said
    assert ("ui_prayer_stop", made.id) in prayer.buttons and ("ui_prayer_release", made.id) not in prayer.buttons


def test_places_with_another_clock_and_without_a_night(prayer, window, monkeypatch, moment):  # noqa: F811
    monkeypatch.setattr(prayers, "egypt_summer", lambda at: True)
    redraw(prayer, window)
    here = f"{gui_prayer.datetime.fromtimestamp(moment[0]):%H:%M}"
    there = f"{prayers.wall(moment[0], Place()):%H:%M}"
    assert (here != there) == (text("prayer_clock", place=text("city_cairo"), here=here, there=there) in words(prayer.box))
    moment[0] = prayers.at(date(2026, 6, 21), 12 * 60, Place())
    prayer_plans.set_place(Place("", 59.9, 10.75, "mwl"), 2)
    redraw(prayer, window)
    assert text("prayer_guessed", names=i18n.listed([text("prayer_fajr"), text("prayer_isha")])) in words(prayer.box)
    prayer_plans.set_place(Place("", 78.0, 15.0), 2)
    redraw(prayer, window)
    assert text("prayer_sunrise") in words(prayer.box)


# --- a new one ---------------------------------------------------------------------------------------------


def edit(prayer, window, *acts, start=None):  # noqa: F811
    """What `ask_plan` gives after these steps and a click on Save."""
    seen = []

    def act(box):
        for one in acts:
            one(box.editor)
        window.root.update()
        seen.append(words(box.editor.preview))
        seen.append(box.act["state"])
        if box.act["state"] == "normal":
            box.act.invoke()

    found = inner(window, lambda: seen.append(gui_prayer.ask_plan(prayer, start or Plan(gui_prayer._all(), keys=(PHONE,)))), act)
    assert found is None
    return seen[-1], seen[0]


def test_three_touches_are_enough(devices, prayer, window, started):  # noqa: F811
    """New, save, and the device that was chosen in the list."""
    devices.choose(PHONE)
    inner(window, lambda: prayer.click("ui_prayer_new"), lambda box: box.act.invoke())
    [made] = prayer_plans.load().plans
    assert made.name == devices.home.row(PHONE).name
    assert made.keys == (PHONE,) and [slot.id for slot in made.slots if slot.on] == list(prayers.PRAYERS) and not made.sure
    assert prayer_plans.load().own == (PC,), "so that the app never cuts this computer with everyone else"


def test_a_device_without_a_name_of_the_user_keeps_the_one_it_had():
    plan, long = Plan((Slot("dhuhr"),), keys=(TV, PC)), "x" * 80
    named = wording.with_name(plan, {TV: "tv", PC: "pc"})
    assert named.name == wording.prayer_who(plan, {TV: "tv", PC: "pc"})
    assert wording.prayer_who(named, {TV: "Salon"}) == named.name  # the router was not asked
    assert wording.prayer_who(named, {TV: "Salon", PC: "pc"}).startswith("Salon")
    changed = replace(named, slots=(Slot("asr"),))
    assert wording.with_name(changed, {}, named).name == named.name
    assert wording.with_name(replace(named, keys=(TV,)), {}, named).name == ""
    assert wording.with_name(replace(named, who=OTHERS, keys=()), {}, named).name == ""
    assert len(wording.with_name(plan, {TV: long, PC: long}).name) == 60  # or it could not be read again


def test_the_usual_ways(prayer, window):  # noqa: F811
    def used(name):
        made, said = edit(prayer, window, lambda e: e.ways[name].invoke())
        return [(s.id, s.before, s.end, s.minutes) for s in made.slots if s.on], said

    assert used("long")[0] == [(name, 10, "length", 45) for name in prayers.PRAYERS]
    assert used("short")[0] == [(name, 5, "after", 25) for name in prayers.PRAYERS]
    assert used("friday")[0] == [("friday", 30, "after", 60)]
    found, said = used("ramadan")
    assert found[0] == ("maghrib", 5, "after", 30) and found[1][1:] == (-15, "length", 90)
    assert f"{date.today() + timedelta(days=30):%d/%m/%Y}" in said


def test_each_prayer_by_itself(prayer, window):  # noqa: F811
    def change(editor):
        editor.expand()
        fajr, dhuhr, asr = editor.rows[:3]
        fajr.on.set(False)
        dhuhr.before.set("0")
        dhuhr.minutes.set("20")
        asr.side.set(editor.sides[False])
        asr.end.set(editor.ends["after"])
        asr.minutes.set("50")

    made, said = edit(prayer, window, change)
    assert [(s.on, s.before, s.end, s.minutes) for s in made.slots[:3]] == [
        (False, 10, "length", 45), (True, 0, "length", 20), (True, -10, "after", 50)]  # fmt: skip
    assert "12:07–12:27" in said and "15:36–16:16" in said


@pytest.mark.parametrize("change, wrong", [
    (lambda e: e.rows[0].minutes.set("x"), "plan_number"), (lambda e: e.rows[0].minutes.set("0"), "prayer_length"),
    (lambda e: e.rows[0].minutes.set("99999"), "prayer_length"), (lambda e: [row.on.set(False) for row in e.rows], "prayer_nothing"),
    (lambda e: [on.set(False) for on in e.chosen.values()], "prayer_nobody"),
])  # fmt: skip
def test_what_cannot_be_saved_says_why(prayer, window, change, wrong):  # noqa: F811
    made, said = edit(prayer, window, change)
    assert made is None and said == text(wrong, hours=12)


def test_whom(prayer, window, devices):  # noqa: F811
    household.rename([TV, GUEST], "Kid")
    devices.refresh()
    window.settle()
    made, _ = edit(prayer, window, lambda e: [on.set(kind == "people") for (kind, _), on in e.chosen.items()])
    assert made.keys == () and made.people == (TV,)
    made, said = edit(prayer, window, lambda e: e.kinds[OTHERS].invoke())
    assert (made.who, made.keys, made.sure) == (OTHERS, (), False) and text("prayer_others_note") in said
    made, said = edit(prayer, window, lambda e: e.kinds[ALL].invoke())
    assert made.who == ALL and made.sure and text("prayer_all_note") in said
    gone = "00:00:5E:00:53:77"
    made, _ = edit(prayer, window, start=Plan(gui_prayer._all(), keys=(gone,)))
    assert made.keys == (gone,), "a device that is not here now is not forgotten"


def test_days_a_last_day_and_an_own_time(prayer, window):  # noqa: F811
    def days(box):
        for day in box.days[1:]:
            day.set(False)
        box.fields["last"].set("tomorrow")
        box.act()
        assert text("prayer_date_wrong") in words(box)
        box.fields["last"].set("2026-03-19")
        box.act()

    results = []
    inner(window, lambda: results.append(gui_prayer.ask_days(prayer, Slot("asr", anchor="asr"))), days)
    slot = results[-1]
    assert slot.days == (True,) + (False,) * 6 and slot.last == "2026-03-19"

    def own(box):
        box.fields["name"].set("Study")
        box.fields["tied"].set(gui.directed(text("prayer_clock_name")))
        box.act()

    inner(window, lambda: results.append(gui_prayer.ask_days(prayer, Slot("x1", anchor="isha"))), own)
    assert (results[-1].name, results[-1].anchor) == ("Study", CLOCK)
    inner(window, lambda: results.append(gui_prayer.ask_days(prayer, Slot("x1", anchor="isha"))), key("prayer_stop_delete"))
    assert results[-1] is False


def test_another_time_is_added_and_taken_away(prayer, window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui_prayer, "choose", lambda dialog, title, note, choices, heading="": choices[-1][2])

    def add(editor):
        editor.add()
        editor.rows[-1].before.set("21:30")

    made, said = edit(prayer, window, add)
    assert made.slots[-1].anchor == CLOCK and made.slots[-1].clock == 21 * 60 + 30 and "21:30–22:15" in said
    monkeypatch.setattr(gui_prayer, "ask_days", lambda dialog, slot: False)
    again, _ = edit(prayer, window, lambda e: e.days(e.rows[-1]), start=made)
    assert again.slots == made.slots[:-1]


def test_protected_devices_need_two_answers(prayer, window, devices, monkeypatch):  # noqa: F811
    household.protect([PHONE], True)
    devices.refresh()
    window.settle()
    devices.choose(PHONE)
    asked, answers = [], [True, False]
    monkeypatch.setattr(prayer, "_ask", lambda key, *a, **k: asked.append(key) or answers.pop(0))
    inner(window, lambda: prayer.click("ui_prayer_new"), lambda box: box.act.invoke())
    assert asked == ["prayer_sure_guarded", "prayer_sure_guarded_again"] and prayer_plans.load().plans == ()
    answers[:] = [True, True]
    inner(window, lambda: prayer.click("ui_prayer_new"), lambda box: box.act.invoke())
    assert prayer_plans.load().plans[0].sure


# --- like an alarm ----------------------------------------------------------------------------------------------


def stop(prayer, window, made, name):  # noqa: F811
    def act(box):
        [c for c in walk(box) if isinstance(c, tk.Button) and name in c["text"]][0].invoke()

    inner(window, lambda: prayer.click("ui_prayer_stop", made.id), act)


def test_only_the_next_one_and_back_again(prayer, window):  # noqa: F811
    made = plan()
    redraw(prayer, window)
    stop(prayer, window, made, text("prayer_dhuhr"))
    assert prayer_plans.load().marks[f"{made.id}/2026-03-02/dhuhr"].skip
    assert text("prayer_dhuhr") + " (" in words(prayer.box)
    stop(prayer, window, made, text("prayer_back", name=text("prayer_dhuhr"), time="")[:18])
    assert not prayer_plans.load().marks[f"{made.id}/2026-03-02/dhuhr"].skip


def test_the_rest_of_today_comes_back_at_once(prayer, window):  # noqa: F811
    made = plan()
    redraw(prayer, window)
    stop(prayer, window, made, text("prayer_stop_today"))
    document = prayer_plans.load()
    assert "2026-03-03/fajr" == prayer_plans.coming(document, made, prayer_plans.clock()).parts[0].key
    stop(prayer, window, made, text("prayer_back_today"))
    assert "2026-03-02/dhuhr" == prayer_plans.coming(prayer_plans.load(), made, prayer_plans.clock()).parts[0].key


@pytest.mark.parametrize("name, check", [
    ("prayer_stop_today", lambda d, p: d.marks[f"{p.id}/2026-03-02/*"].skip),
    ("prayer_stop_always", lambda d, p: not d.plan(p.id).enabled),
    ("prayer_stop_delete", lambda d, p: d.plans == () and p.id in d.gone),
])
def test_the_other_answers(prayer, window, name, check):  # noqa: F811
    made = plan()
    redraw(prayer, window)
    stop(prayer, window, made, text(name))
    assert check(prayer_plans.load(), made)
    if ("ui_prayer_on", made.id) in prayer.buttons:
        prayer.click("ui_prayer_on", made.id)
        assert prayer_plans.load().plan(made.id).enabled


def test_a_holiday_from_one_and_from_all(prayer, window, monkeypatch):  # noqa: F811
    made = plan()
    redraw(prayer, window)
    monkeypatch.setattr(gui_prayer, "choose", lambda dialog, title, *a: 3 if title == "ui_prayer_pause" else "days")
    prayer.click("ui_prayer_stop", made.id)
    until = prayers.at(MONDAY + timedelta(days=3), 0, Place())
    assert prayer_plans.load().plan(made.id).paused == until
    prayer.click("ui_prayer_on", made.id)
    prayer.click("ui_prayer_pause")
    assert prayer_plans.load().paused == until and text("prayer_holiday", time="")[:20] in words(prayer.box)
    prayer.click("ui_prayer_resume")
    assert prayer_plans.load().paused == 0


# --- right now ----------------------------------------------------------------------------------------------------


def test_the_internet_back_and_ten_minutes_more(prayer, window, moment, fake, devices):  # noqa: F811
    made = plan()
    moment[0] = prayers.at(MONDAY, 12 * 60, Place())
    prayer._do(lambda: None)
    window.settle()
    assert fake.offline() == {PHONE} and text("ui_working") not in words(prayer.box)
    prayer.click("ui_prayer_more", made.id)
    assert prayer_plans.running(prayer_plans.load(), made, moment[0]).end == prayers.at(MONDAY, 12 * 60 + 52, Place())
    assert fake.offline() == {PHONE}
    prayer.click("ui_prayer_release", made.id)
    assert fake.offline() == set() and "device_cut" not in devices.table.set(PHONE, "state")
    assert ("ui_prayer_release", made.id) not in prayer.buttons


def test_a_cut_by_hand(prayer, window, monkeypatch, fake):  # noqa: F811
    made = plan(enabled=False)
    redraw(prayer, window)
    monkeypatch.setattr(gui_prayer, "choose", lambda *a: 15)
    prayer.click("ui_prayer_cut_now", made.id)
    assert fake.offline() == {PHONE}


def test_a_problem_is_shown(prayer, window, moment, fake):  # noqa: F811
    plan()
    moment[0] = prayers.at(MONDAY, 12 * 60, Place())
    fake.other_admin = True
    prayer._do(lambda: None)
    window.settle()
    assert text("login_duplicate") in prayer.problem["text"].replace("\n", " ") and text("ui_working") not in words(prayer.box)


def test_who_is_still_offline_because_of_the_hours(prayer, window, moment, fake, devices, monkeypatch):  # noqa: F811
    from we_ip_changer.daily import EVERY_DAY, Daily

    made = plan()
    moment[0] = prayers.at(MONDAY, 12 * 60, Place())
    prayer._do(lambda: None)
    window.settle()
    devices._run(lambda control: control.set_daily([PHONE], Daily(11 * 60, 8 * 60, EVERY_DAY)))
    window.settle()
    prayer.click("ui_prayer_release", made.id)
    assert text("prayer_still_hours", names="phone") in words(prayer.box) or fake.offline() == set()


def test_the_list_says_when_the_next_one_is(prayer, devices, window):  # noqa: F811
    plan()
    devices._again()
    assert text("device_prayer", time=i18n.text("time_today", time="11:57", date="")) in devices.table.set(PHONE, "state")
    assert "11:57" not in devices.table.set(TV, "state")


# --- the place ---------------------------------------------------------------------------------------------------------


def test_the_place(prayer, window):  # noqa: F811
    def act(box):
        def pick(key, value):
            names, chosen = box.menus[key]
            chosen.set(next(name for name, one in names.items() if one == value))

        pick("city", "")
        box.fields["lat"].set("95")
        assert box.act["state"] == "disabled" and text("prayer_place_wrong") in words(box)
        box.fields["lat"].set("21.42")
        box.fields["lon"].set("39.83")
        pick("method", "makkah")
        pick("school", 2)
        pick("summer", "off")
        pick("notice", 10)
        box.fields["ramadan"].set(True)
        box.fields["adjust"][0].set("-3")
        box.act.invoke()

    inner(window, lambda: prayer.click("ui_prayer_place"), act)
    document = prayer_plans.load()
    assert document.place == Place("", 21.42, 39.83, "makkah", 2, True, "off", (-3, 0, 0, 0, 0)) and document.notice == 10


def test_a_file_out_and_in(prayer, window, home, monkeypatch, tmp_path):  # noqa: F811
    made, file = plan(name="Kids"), str(tmp_path / "plans.json")
    monkeypatch.setattr(gui_prayer.filedialog, "asksaveasfilename", lambda **k: file)
    monkeypatch.setattr(gui_prayer.filedialog, "askopenfilename", lambda **k: file)
    inner(window, lambda: prayer.click("ui_prayer_place"), key("ui_prayer_export"))
    assert "made" not in json.loads((tmp_path / "plans.json").read_text(encoding="utf-8"))
    (home / "prayer_plans.json").unlink()
    inner(window, lambda: prayer.click("ui_prayer_place"), key("ui_prayer_import"))
    assert prayer_plans.load().plans == (made,) and text("prayer_imported") in words(prayer.box)
    (tmp_path / "plans.json").write_text("nonsense", encoding="utf-8")
    inner(window, lambda: prayer.click("ui_prayer_place"), key("ui_prayer_import"))
    assert text("plans_damaged") in prayer.problem["text"].replace("\n", " ")


# --- the announcement ------------------------------------------------------------------------------------------------------


def test_the_small_window(window, moment, home, monkeypatch):  # noqa: F811
    made = plan()
    moment[0] = prayers.at(MONDAY, 11 * 60 + 55, Place())
    top = tk.Toplevel(window.root)
    notice = gui_prayer.Notice(top, [f"{made.id}/2026-03-02/dhuhr", "gone/2026-03-02/asr"], gui.COLORS)
    said = " ".join(c["text"] for c in walk(top) if isinstance(c, tk.Label))
    assert "11:57" in said and text("prayer_dhuhr") in said
    notice.buttons["ui_prayer_skip"].invoke()
    assert not top.winfo_exists() and prayer_plans.load().marks[f"{made.id}/2026-03-02/dhuhr"].skip
    top = tk.Toplevel(window.root)
    gui_prayer.Notice(top, [f"{made.id}/2026-03-02/dhuhr"], gui.COLORS)
    assert not top.winfo_exists(), "it was skipped meanwhile"


# --- every language and size ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("language", i18n.languages())
def test_the_sentences(language):
    i18n.set_language(language)
    slots = (
        Slot("asr", anchor="asr"), Slot("isha", anchor="isha", before=0, end="after", minutes=30), Slot("x1", anchor="sunrise", before=-20, minutes=90, last="2026-03-19"),
        Slot("x2", anchor=CLOCK, clock=1230, before=0, minutes=100, days=(True,) + (False,) * 6), Slot("friday", before=30, end="after", minutes=-5),
    )  # fmt: skip
    said = " ".join(wording.prayer_rules(Plan(slots, keys=(PHONE,))))
    assert "20:30" in said and "19/03/2026" in said and "{" not in said
    assert said.count(".") >= 7
