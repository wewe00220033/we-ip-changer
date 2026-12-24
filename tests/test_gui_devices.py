import tkinter as tk
import tkinter.font as tkfont
from datetime import timedelta

import pytest
from fake_router import MADE_UP, PC, PC_IP, PHONE, TV, host
from test_gui import colors_of, one_line, press, walk, window  # noqa: F401

from we_ip_changer import autostart, config, gui, gui_devices, household, i18n, network, watcher
from we_ip_changer.control import Control
from we_ip_changer.service import Service

HOUR = timedelta(hours=1)
GREEN, RED, GREY = (gui.COLORS[c] for c in ("main", "stop", "plain"))


@pytest.fixture
def devices(fake, linked, window, monkeypatch):  # noqa: F811
    """The open dialog. `asked` has every question, and `lengths` answers how long."""
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    monkeypatch.setattr(watcher, "is_running", lambda: True)
    asked, answers = [], []

    def ask(self, key, yes, color="main", **params):
        i18n.text(key, **params)
        asked.append((key, color))
        return answers.pop(0) if answers else True

    monkeypatch.setattr(gui.Window, "_ask", ask)
    monkeypatch.setattr(gui_devices.DevicesDialog, "_ask_length", lambda self, title: self.length)
    window._show_idle()
    window.settle()
    dialog = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    dialog.asked, dialog.answers, dialog.length = asked, answers, HOUR

    def choose(key):
        dialog.table.selection_set(key)
        window.root.update()

    def click(name):
        dialog.buttons[name].invoke()
        window.settle()

    dialog.choose, dialog.click = choose, click
    yield dialog
    if dialog.box.winfo_exists():
        dialog.box.destroy()


def test_nothing_can_be_cut_before_a_device_is_chosen(devices, fake):
    assert devices.buttons["ui_cut"]["state"] == "disabled"
    assert len(devices.table.get_children()) == 4 and fake.session is None
    assert not any(a == "create" for _, _, a in fake.log)


def test_cut_and_restore(devices, fake):
    devices.choose(PHONE)
    devices.click("ui_cut")
    assert devices.asked == [("ask_cut_until", "main")]
    assert fake.offline() == {PHONE}
    assert devices.buttons["ui_cut"]["bg"] == GREEN
    assert i18n.text("ui_restore") in devices.buttons["ui_cut"]["text"]
    devices.click("ui_cut")
    assert fake.rules == [] and len(devices.asked) == 1


def test_an_open_cut_says_so(devices, fake):
    devices.length = None
    devices.choose(PHONE)
    devices.click("ui_cut")
    assert devices.asked == [("ask_cut_open", "main")] and fake.offline() == {PHONE}


@pytest.mark.parametrize("key", [PC, TV])
@pytest.mark.parametrize("no_at", [0, 1, 2, None])
def test_own_and_protected_devices_have_two_red_questions_first(devices, fake, key, no_at):
    household.protect([TV], True)
    devices.refresh()
    devices.window.settle()
    devices.choose(key)
    if no_at is not None:
        devices.answers[:] = [True] * no_at + [False]
    devices.click("ui_cut")
    questions = [("ask_cut_guarded", "stop"), ("ask_cut_guarded_again", "stop"), ("ask_cut_until", "main")]
    assert devices.asked == questions[: 3 if no_at is None else no_at + 1]
    assert fake.offline() == ({key} if no_at is None else set())


def test_giving_up_the_length_cuts_nothing(devices, fake):
    devices.length = gui_devices.GIVEN_UP
    devices.choose(PHONE)
    for name in ("ui_cut", "ui_cut_others", "ui_cut_line"):
        devices.click(name)
    assert devices.asked == [] and fake.rules == [] and fake.triggers == []


def test_everyone_else(devices, fake):
    devices.click("ui_cut_others")
    assert devices.asked == [("ask_cut_others_until", "stop")]
    assert fake.offline() == {PHONE, TV, MADE_UP}
    devices.click("ui_cut_others")
    assert fake.rules == []


def test_the_whole_line_and_back_after_reopening(devices, fake, window):  # noqa: F811
    devices.click("ui_cut_line")
    assert devices.asked == [("ask_cut_line_until", "stop")] and fake.stay_down
    devices.box.destroy()
    window._show_idle()
    assert window.buttons["ui_devices"]["bg"] == GREEN, "the way back is the coloured button"
    again = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    again.buttons["ui_cut_line"].invoke()
    window.settle()
    assert not fake.stay_down and household.cuts().line is None


def test_a_timed_line_cut_starts_the_watcher(devices, monkeypatch):
    started = []
    monkeypatch.setattr(watcher, "is_running", lambda: False)
    monkeypatch.setattr(autostart, "start_now", lambda: started.append(True))
    devices.click("ui_cut_line")
    assert started == [True]


def test_the_window_ends_what_came_due_while_the_computer_was_off(fake, linked, window, pace, monkeypatch):  # noqa: F811
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    Control(Service(pace=pace)).cut([PHONE], HOUR)
    window._end_cuts()
    window.settle()
    assert len(fake.rules) == 1
    pace.time += 24 * 3600
    window._end_cuts()
    window.settle()
    assert fake.rules == []


def test_protect_and_copy(devices, window):  # noqa: F811
    devices.choose(PHONE)
    devices.click("ui_protect")
    assert household.book().protected == (PHONE,)
    devices.click("ui_copy_mac")
    assert window.root.clipboard_get() == PHONE
    devices.click("ui_copy_ip")
    assert window.root.clipboard_get() == "192.168.1.8"
    devices.click("ui_protect")
    assert household.book().protected == ()


def test_a_problem_is_shown_and_the_list_stays(devices, fake):
    fake.max_rules = 0
    devices.choose(PHONE)
    devices.click("ui_cut")
    assert one_line(devices.problem) == i18n.text("rules_full")
    assert devices.buttons["ui_cut"]["state"] == "normal"


def inner(window, open_it, act):  # noqa: F811
    """Do something in the dialog that `open_it` opens and waits for."""
    problems = []

    def boxes():
        return [c for c in window.root.winfo_children() if isinstance(c, tk.Toplevel)]

    before = boxes()

    def later():
        new = [box for box in boxes() if box not in before]
        if not new:
            return window.root.after(50, later)
        box = new[-1]
        try:
            act(box)
        except Exception as e:
            problems.append(e)
        if box.winfo_exists():
            box.destroy()
        return None

    window.root.after(50, later)
    result = open_it()
    assert problems == []
    return result


REAL_LENGTH = gui_devices.DevicesDialog._ask_length


@pytest.mark.parametrize("typed, expected", [
    (("1", "12", "0"), timedelta(days=1.5)), (("0", "0", "5"), timedelta(minutes=5)),
    (("0", "0", "0"), gui_devices.GIVEN_UP), (("7", "0", "0"), gui_devices.GIVEN_UP),
    (("x", "0", "0"), gui_devices.GIVEN_UP), (("", "2", ""), 2 * HOUR),
])  # fmt: skip
def test_a_typed_length(devices, window, typed, expected):  # noqa: F811
    def fill(box):
        fields = [c for c in walk(box) if isinstance(c, tk.Entry)]
        for field, value in zip(fields, typed, strict=True):
            field.delete(0, "end")
            field.insert(0, value)
        press(box, "ui_use_length")

    assert inner(window, lambda: REAL_LENGTH(devices, "phone"), fill) == expected


def test_length_buttons(devices, window):  # noqa: F811
    def length(key):
        return inner(window, lambda: REAL_LENGTH(devices, "phone"), lambda box: press(box, key))

    assert length("length_minutes_5") == timedelta(minutes=5)
    assert length("length_days_1") == timedelta(days=1)
    assert length("ui_until_restored") is None
    assert length("ui_cancel") is gui_devices.GIVEN_UP


def test_rename(devices, window):  # noqa: F811
    def fill(box):
        entry = next(c for c in walk(box) if isinstance(c, tk.Entry))
        entry.delete(0, "end")
        entry.insert(0, "Kids")
        press(box, "ui_save")

    devices.choose(PHONE)
    inner(window, devices.rename, fill)
    assert "Kids" in devices.table.item(PHONE)["values"][0]


def test_the_report(devices, window, fake):  # noqa: F811
    seen = []

    def read(box):
        press(box, "ui_copy_report")
        seen.append(window.root.clipboard_get())

    def open_it():
        devices.report()
        window.settle()

    inner(window, open_it, read)
    assert i18n.text("report_ready") in seen[0] and PHONE not in seen[0]
    assert fake.rules == [] and fake.triggers == []


@pytest.mark.parametrize("language", i18n.languages())
def test_everything_fits(devices, window, fake, language):  # noqa: F811
    window.speak(language)
    window.settle()
    household.protect([MADE_UP], True)
    Control(Service(pace=window_pace(window))).cut([MADE_UP], timedelta(days=3), sure=True)
    dialog = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    dialog.table.selection_set(MADE_UP)
    window.root.update()
    font = tkfont.Font(window.root, window.font(12))
    for name, value in zip(gui_devices.COLUMNS, dialog.table.item(MADE_UP)["values"], strict=True):
        assert font.measure(value) < dialog.table.column(name)["width"], value
    for c in walk(dialog.box):
        if isinstance(c, tk.Label | tk.Button) and c["text"]:
            wanted = tkfont.Font(window.root, c["font"]).measure(max(c["text"].split("\n"), key=len))
            assert wanted <= c.winfo_reqwidth(), c["text"]
    dialog.box.destroy()


def window_pace(window):  # noqa: F811
    from conftest import FakePace

    return FakePace()


def test_long_names_and_many_devices_are_visible(devices, window, fake):  # noqa: F811
    long = "Somebodys-Very-Long-Phone-Name-Wireless"
    fake.hosts += [host(f"00:00:5E:00:53:{n:02}", f"{long}{n}", f"192.168.1.{n}") for n in range(20, 31)]
    window.space = window.root.winfo_screenwidth(), 5000
    devices.refresh()
    window.settle()
    assert int(devices.table["height"]) == 15
    font = tkfont.Font(window.root, window.font(12))
    shown = devices.table.item("00:00:5E:00:53:20")["values"][0]
    assert font.measure(shown) < devices.table.column("name")["width"]
    assert devices.box.resizable() == (True, True)


def test_a_narrow_screen_loses_other_columns_before_names(devices, window, fake):  # noqa: F811
    fake.hosts.append(host("00:00:5E:00:53:20", "Somebodys-Very-Long-Phone-Name-Wireless", "192.168.1.20"))
    widths = devices.widths
    window.space = sum(widths.values()) + window.px(60), 5000  # enough only for short names
    devices.refresh()
    window.settle()
    font = tkfont.Font(window.root, window.font(12))
    shown = devices.table.item("00:00:5E:00:53:20")["values"][0]
    assert font.measure(shown) < devices.table.column("name")["width"]
    assert "mac" not in devices.table["displaycolumns"] and "state" in devices.table["displaycolumns"]
    devices.table.selection_set("00:00:5E:00:53:20")
    window.settle()
    assert "00:00:5E:00:53:20" in devices.details["text"]
    assert devices.box.winfo_reqwidth() <= window.space[0]


def test_a_long_explanation_keeps_the_buttons_on_the_screen(devices, window, fake):  # noqa: F811
    kid = "02:00:5E:00:53:20"
    fake.hosts += [host(kid, "Kid-Ethernet", "192.168.1.20", port="LAN4"),
                   host("00:00:5E:00:53:21", "Kid-Wireless", "192.168.1.21")]  # fmt: skip
    window.space = window.space[0], devices.box.winfo_reqheight() + window.px(20)
    devices.refresh()
    window.settle()
    Control(Service(lambda *a, **k: None)).cut([kid], HOUR)
    devices.refresh()
    window.settle()
    devices.table.selection_set(kid)
    window.settle()
    assert i18n.text("device_cut_note")[:20] in devices.details["text"].replace("\n", " ")
    assert devices.box.winfo_reqheight() <= window.space[1]


def test_an_unknown_lease_is_not_shown_as_zero(devices, window, fake):  # noqa: F811
    left = host("00:00:5E:00:53:20", "left", "192.168.1.20", active=False)
    fake.hosts += [left | {"LeaseTime": "0"}, host("00:00:5E:00:53:21", "here", "192.168.1.21")]
    devices.refresh()
    window.settle()
    facts = [" ".join(devices._facts(devices.home.row(f"00:00:5E:00:53:{n}"))) for n in (20, 21)]
    assert i18n.text("device_dhcp") in facts[0]
    assert i18n.text("device_lease", hours=2, minutes=1) in facts[1]


def test_the_window_opens_at_full_size_unless_told_otherwise(monkeypatch):
    calls = []

    class Root:
        def mainloop(self):
            calls.append("loop")

    class Stub:
        worker = None

        def __init__(self, root):
            self.settings = config.load()

    monkeypatch.setattr(gui, "_sharp_text", lambda: None)
    monkeypatch.setattr(gui, "new_root", Root)
    monkeypatch.setattr(gui, "Window", Stub)
    monkeypatch.setattr(gui, "fill_screen", lambda root: calls.append("full"))
    gui.main()
    config.update({"full_window": False})
    gui.main()
    assert calls == ["full", "loop", "loop"]


def test_a_small_screen_gets_fewer_rows(devices, window):  # noqa: F811
    window.space = window.space[0], devices.box.winfo_reqheight() - 40
    small = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS, devices.home)
    assert int(small.table["height"]) < gui_devices.USUAL_ROWS
    assert small.box.winfo_reqheight() <= window.space[1]
    small.box.destroy()


def test_the_question_colours(devices, window, monkeypatch):  # noqa: F811
    from test_gui import REAL_ASK

    monkeypatch.setattr(gui.Window, "_ask", REAL_ASK)
    seen = []
    inner(window, lambda: devices._sure("ask_cut", HOUR, "main", name="phone"),
          lambda box: seen.append(set(colors_of(box).values())))  # fmt: skip
    inner(window, lambda: devices._sure("ask_cut_line", HOUR, "stop"),
          lambda box: seen.append(set(colors_of(box).values())))  # fmt: skip
    assert seen == [{GREEN, GREY}, {RED, GREY}]
