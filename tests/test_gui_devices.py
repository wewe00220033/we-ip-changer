import sys
import tkinter as tk
import tkinter.font as tkfont
from datetime import timedelta

import pytest
from fake_router import GUEST, MADE_UP, PC, PC_IP, PHONE, TV, host
from test_gui import REAL_ASK, colors_of, one_line, press, pump, walk, window  # noqa: F401

from we_ip_changer import config, gui, gui_devices, gui_home, household, i18n, measures, network, watcher
from we_ip_changer.control import Control
from we_ip_changer.daily import Daily
from we_ip_changer.service import Service

HOUR = timedelta(hours=1)
REAL_LENGTH = gui_devices.DevicesDialog._ask_length
GREEN, RED, GREY = (gui.COLORS[c] for c in ("main", "stop", "plain"))


@pytest.fixture
def devices(fake, linked, window, monkeypatch):  # noqa: F811
    """The open dialog. `asked` has every question, and `lengths` answers how long."""
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    monkeypatch.setattr(watcher, "is_running", lambda: True)
    asked, answers = [], []

    def length(self, title, guest=False, wifi=False, starts=False):
        return (self.later, self.length) if starts and self.length is not gui_home.GIVEN_UP else self.length

    def ask(self, key, yes, color="main", **params):
        i18n.text(key, **params)
        asked.append((key, color))
        dialog.held.append(params.get("hold", False))
        return answers.pop(0) if answers else True

    monkeypatch.setattr(gui.Window, "_ask", ask)
    monkeypatch.setattr(gui_devices.DevicesDialog, "_ask_length", length)
    window._show_idle()
    window.settle()
    dialog = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    dialog.asked, dialog.answers, dialog.length, dialog.held = asked, answers, HOUR, []
    dialog.later = None

    def choose(key):
        dialog.table.selection_set(key)
        window.root.update()

    def click(name):
        dialog.buttons[name].invoke()
        window.settle()

    dialog.choose, dialog.click = choose, click
    yield dialog
    if not window.closed and dialog.box.winfo_exists():
        dialog.box.destroy()


def test_it_can_be_closed_before_it_looked(devices, window):  # noqa: F811
    window.worker = object()
    devices._refresh_later()
    devices.box.destroy()
    window.worker = None  # finished: now it would look
    pump(window)
    assert window.errors == []


@pytest.mark.parametrize("name", ["ui_cut", "ui_guest", "ui_rename", "ui_link", "ui_add", "ui_forget", "ui_wifi",
                                  "ui_cut_others", "ui_cut_line", "ui_wifi_open", "ui_daily"])  # fmt: skip
def test_the_program_can_be_closed_while_it_asks(devices, window, monkeypatch, fake, name):  # noqa: F811
    monkeypatch.setattr(gui.Window, "_ask", REAL_ASK)
    monkeypatch.setattr(gui_devices.DevicesDialog, "_ask_length", REAL_LENGTH)
    devices.choose(PHONE)
    before = len(fake.log)
    window.root.after(200, window.close)
    window.root.after(1, devices.buttons[name].invoke)
    pump(window, 3)
    assert window.closed and window.errors == [] and len(fake.log) == before


def test_nothing_can_be_cut_before_a_device_is_chosen(devices, fake):
    assert devices.buttons["ui_cut"]["state"] == "disabled"
    assert len(devices.home.rows) == 4 and fake.session is None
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
    assert devices.asked == [("ask_cut_these_until", "stop")]
    assert fake.offline() == {PHONE, TV, MADE_UP}
    devices.click("ui_cut_others")
    assert fake.rules == []


def test_only_the_whole_home_needs_a_long_press(devices, fake):
    devices.choose(PHONE)
    devices.click("ui_cut")
    devices.click("ui_cut")
    assert devices.held == [False]
    for name in ("ui_cut_others", "ui_cut_line"):
        devices.held.clear()
        devices.click(name)
        assert devices.held == [True], name


def test_a_new_device_is_announced_until_the_user_knows_it(devices, window, fake):  # noqa: F811
    assert not devices.known.winfo_manager()
    fake.hosts.append(host(GUEST, "Visitor-Phone", "192.168.1.20"))
    devices.refresh()
    window.settle()
    assert "Visitor-Phone" in devices.status["text"] and devices.known.winfo_manager()
    assert window.buttons["ui_devices"]["text"] == gui.text("ui_devices_new", count=1)
    assert fake.rules == []
    devices.known.invoke()
    window.settle()
    assert "Visitor-Phone" not in devices.status["text"] and not devices.known.winfo_manager()
    assert window.buttons["ui_devices"]["text"] == gui.text("ui_devices")


def test_everyone_and_back_after_reopening(devices, fake, window):  # noqa: F811
    devices.click("ui_cut_line")
    assert devices.asked == [("ask_cut_line_until", "stop")]
    assert fake.offline() == {PC, PHONE, TV, MADE_UP}
    assert devices.buttons["ui_cut_others"]["text"] == gui.directed(i18n.text("ui_cut_others"))
    devices.box.destroy()
    window._show_idle()
    assert window.buttons["ui_devices"]["bg"] == GREEN, "the way back is the coloured button"
    again = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    again.buttons["ui_cut_line"].invoke()
    window.settle()
    assert fake.rules == [] and household.cuts().own_since is None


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


def test_rename(devices, window, fake):  # noqa: F811
    def fill(box):
        entry = next(c for c in walk(box) if isinstance(c, tk.Entry))
        entry.delete(0, "end")
        entry.insert(0, "Kids")
        press(box, "ui_save")

    devices.choose(PHONE)
    inner(window, devices.rename, fill)
    assert "Kids" in devices.table.item(PHONE)["values"][0]
    window.settle()  # the router gets it without another click
    assert next(h["ActualName"] for h in fake.hosts if h["MACAddress"] == PHONE) == "Kids-weip1"
    devices.choose(PHONE)
    assert i18n.text("name_shared") in one_line(devices.details)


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
    # Enough only for short names, and no more than the screen really has.
    window.space = min(sum(widths.values()) - widths["mac"] + window.px(40), window.root.winfo_screenwidth()), 5000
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


def test_empty_room_goes_before_a_whole_column(devices, window):
    window.space = 9000, 5000
    devices.fitted = None
    devices.refresh()
    window.settle()
    enough = sum(devices.wanted.values()) + devices.bar.winfo_reqwidth() + window.px(48) + devices.signs
    devices.widths["state"] += 400  # room for words that nothing says now
    window.space = enough, 5000
    devices.fitted = None
    devices.refresh()
    window.settle()
    assert "mac" in devices.table["displaycolumns"]
    assert sum(devices.wanted.values()) <= enough


def test_empty_room_goes_before_a_part_of_a_name(devices, window, fake):  # noqa: F811
    fake.hosts.append(host("00:00:5E:00:53:20", "Somebodys-Very-Long-Phone-Name-Wireless", "192.168.1.20"))
    font, widths = tkfont.Font(window.root, window.font(12)), devices.widths
    name = font.measure(devices.directed("Somebodys-Very-Long-Phone-Name-Wireless"))
    # The state may not have all the room for its longest words, so some columns are gone.
    window.space = name + widths["state"] + widths["last"] + devices.signs + window.px(40), 5000
    devices.refresh()
    window.settle()
    table = devices.table
    shown = set(map(str, table["displaycolumns"]))
    assert shown >= {"name", "state", "last"} and "mac" not in shown
    for key in table.get_children():
        for column in shown:
            assert font.measure(table.set(key, column)) < devices.wanted[column], column


def test_a_long_explanation_keeps_the_buttons_on_the_screen(devices, window, fake):  # noqa: F811
    kid = "02:00:5E:00:53:20"
    fake.hosts += [host(kid, "Kid-Ethernet", "192.168.1.20", port="LAN4"),
                   host("00:00:5E:00:53:21", "Kid-Wireless", "192.168.1.21")]  # fmt: skip
    # Room for the sentence about new devices, but not for two more rows as well. A screen of 768 has 668.
    window.space = window.space[0], max(devices.box.winfo_reqheight() + window.px(45), window.px(660))
    devices.refresh()
    window.settle()
    Control(Service(lambda *a, **k: None)).cut([kid], HOUR)
    devices.refresh()
    window.settle()
    devices.table.selection_set(kid)
    window.settle()
    assert i18n.text("device_cut_note") in one_line(devices.details)
    assert devices.box.winfo_reqheight() <= window.space[1]


def shown(dialog):
    return set(dialog.table.get_children())


def test_the_filter(devices, window, fake):  # noqa: F811
    fake.hosts.append(host(GUEST, "old", "192.168.1.20", active=False))
    devices.refresh()
    window.settle()
    assert shown(devices) == {PC, PHONE, TV}, "old devices are hidden at first"
    assert "(3)" in devices.buttons["filter_online"]["text"] and "(5)" in devices.buttons["filter_all"]["text"]
    devices.click("filter_cut")
    assert not shown(devices) and "(0)" in devices.buttons["filter_cut"]["text"]
    assert one_line(devices.details) == i18n.text("devices_filtered")
    devices.click("filter_all")
    assert shown(devices) == {PC, PHONE, TV, MADE_UP, GUEST}
    devices.choose(GUEST)
    devices.click("ui_cut")
    devices.click("filter_online")
    assert GUEST in shown(devices), "nobody may forget a cut"
    devices.click("filter_cut")
    assert shown(devices) == {GUEST} and config.load().devices_shown == "cut"
    again = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS, devices.home)
    assert shown(again) == {GUEST}, "the choice is remembered"
    again.box.destroy()


def test_everyone_else_counts_hidden_devices(devices, window, fake, monkeypatch):  # noqa: F811
    fake.hosts.append(host(GUEST, "old", "192.168.1.20", active=False))
    devices.refresh()
    window.settle()
    seen = {}
    monkeypatch.setattr(gui.Window, "_ask", lambda self, *a, **params: seen.update(params))
    devices.click("ui_cut_others")
    assert (seen["count"], seen["away"]) == (4, 2) and fake.rules == []


def test_linking_and_unlinking(devices, window, fake):  # noqa: F811
    fake.hosts.append(host(GUEST, "phone-Ethernet", "192.168.1.20", active=False, port="LAN4"))
    devices.refresh()
    window.settle()
    devices.choose(PHONE)
    seen = []

    def link(box):
        table = next(w for w in walk(box) if w.winfo_class() == "Treeview")
        act = next(w for w in walk(box) if w.winfo_class() == "Button")
        seen.append((table.get_children()[0], str(act["state"])))
        table.selection_set(GUEST)
        window.root.update()
        act.invoke()

    inner(window, lambda: devices.click("ui_link"), link)
    assert seen == [(GUEST, "disabled")], "the likely one comes first, and nothing is chosen yet"
    assert set(devices.home.row(PHONE).mates) == {PHONE, GUEST} and fake.rules == []
    assert i18n.text("ui_part") in devices.buttons["ui_link"]["text"]
    devices.click("ui_link")
    assert devices.home.row(PHONE).mates == (PHONE,)


def test_the_link_column(devices, window, fake):  # noqa: F811
    def via(*ports):
        fake.hosts[1:] = [host(k, "x", "192.168.1.8", port=p) for k, p in zip((PHONE, TV, GUEST), ports)]
        devices.refresh()
        window.settle()
        return [devices.table.set(k, "via").strip("\u202a\u202b\u202c") for k in (PHONE, TV, GUEST)]

    wifi = i18n.text("via_wifi")
    assert via("SSID1", "LAN2", "USB1") == [wifi, i18n.text("via_cable", port="LAN2"), "USB1"]
    assert via("SSID1", "SSID2", "") == [f"{wifi} 1", f"{wifi} 2", "—"]


def test_the_dialog_fills_the_screen_only_when_wanted(devices, window, fake):  # noqa: F811
    if sys.platform != "win32":
        pytest.skip("other systems place windows as they like")
    window.root.deiconify()
    window.root.update()
    gui.fill_screen(window.root)
    window.root.update()
    window.settings = config.update({"full_window": False})
    small = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS, devices.home)
    window.root.update()
    size = small.box.winfo_width()
    small.box.destroy()
    window.settings = config.update({"full_window": True})
    big = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS, devices.home)
    window.root.update()
    def area(w):
        return w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()

    assert area(big.box) == area(window.root) and big.box.winfo_width() > size, "and not over the taskbar"
    fake.hosts.append(host(GUEST, "one-more", "192.168.1.20"))
    big.refresh()
    window.settle()
    assert area(big.box) == area(window.root), "one more device leaves the size alone"
    big.box.destroy()
    window.root.withdraw()


def test_an_unknown_lease_is_not_shown_as_zero(devices, window, fake):  # noqa: F811
    left = host("00:00:5E:00:53:20", "left", "192.168.1.20", active=False)
    fake.hosts += [left | {"LeaseTime": "0"}, host("00:00:5E:00:53:21", "here", "192.168.1.21")]
    devices.refresh()
    window.settle()
    facts = [" ".join(devices._facts(devices.home.row(f"00:00:5E:00:53:{n}"))) for n in (20, 21)]
    assert i18n.text("device_dhcp") in facts[0]
    assert i18n.text("device_lease", age=measures.lasting(2 * 3600 + 60)) in facts[1]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_hours_that_the_router_could_not_move(devices, window, fake, monkeypatch, language):  # noqa: F811
    i18n.set_language(language)
    for end, wrong in ((6 * 60, False), (30, True)):
        fake.clock_error = timedelta()
        devices._run(lambda control, end=end: control.set_daily([PHONE], Daily(22 * 60, end)))
        window.settle()
        fake.clock_error = timedelta(hours=-1)  # summer time here
        devices.refresh()
        window.settle()
        assert (i18n.text("daily_drifted") in devices._facts(devices.home.row(PHONE))) == wrong


def test_the_window_opens_at_full_size_unless_told_otherwise(monkeypatch):
    calls = []

    class Root:
        def mainloop(self):
            calls.append("loop")

        def after(self, wait, action, *values):
            calls.append("later")
            action(*values)

    class Stub:
        worker = aside = None

        def __init__(self, root):
            self.settings = config.load()

    monkeypatch.setattr(gui, "_sharp_text", lambda: None)
    monkeypatch.setattr(gui, "new_root", Root)
    monkeypatch.setattr(gui, "Window", Stub)
    monkeypatch.setattr(gui, "fill_screen", lambda root: calls.append("full"))
    gui.main()
    config.update({"full_window": False})
    gui.main()
    assert calls == ["full", "later", "full", "loop", "loop"]


def test_a_small_screen_gets_fewer_rows(devices, window):  # noqa: F811
    window.space = window.space[0], devices.box.winfo_reqheight() - window.px(20)  # less than one row
    small = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS, devices.home)
    assert int(small.table["height"]) < gui_devices.USUAL_ROWS
    assert small.box.winfo_reqheight() <= window.space[1]
    small.box.destroy()


def test_the_question_colours(devices, window, monkeypatch):  # noqa: F811

    monkeypatch.setattr(gui.Window, "_ask", REAL_ASK)
    seen = []
    inner(window, lambda: devices._sure("ask_cut", HOUR, "main", name="phone"),
          lambda box: seen.append(set(colors_of(box).values())))  # fmt: skip
    inner(window, lambda: devices._sure("ask_cut_line", HOUR, "stop"),
          lambda box: seen.append(set(colors_of(box).values())))  # fmt: skip
    assert seen == [{GREEN, GREY}, {RED, GREY}]


# --- persons, guests and the list ----------------------------------------------------------


@pytest.fixture
def family(devices, window, fake):  # noqa: F811
    """One person with a phone on two access points, of which one is in use."""
    fake.hosts.append(host(GUEST, "kid-phone", "192.168.1.20", active=False, port="LAN4"))
    household.rename([PHONE, GUEST], "Kid")
    devices.refresh()
    window.settle()
    return devices


CARD = gui_devices.CARD + PHONE


def test_a_person_has_a_card_with_everything_below_it(family):
    shown = family.table.get_children()
    at = shown.index(CARD)
    assert shown[at : at + 3] == (CARD, PHONE, GUEST), "also the one that is away"
    assert "Kid" in family.table.set(CARD, "name") and "kid-phone" in family.table.set(GUEST, "name")
    assert i18n.text("via_wifi") in family.table.set(CARD, "via")
    family.choose(CARD)
    assert family.buttons["ui_copy_mac"]["state"] == "disabled", "a person has several"


@pytest.mark.parametrize("line, press_, expected", [
    (CARD, 0, {PHONE, GUEST}), (CARD, 1, {PHONE}), (CARD, 2, {GUEST}), (CARD, 3, set()),
    (PHONE, 0, {PHONE, GUEST}), (PHONE, 1, {PHONE}), (PHONE, 2, set()),
])  # fmt: skip
def test_a_cut_asks_which_links(family, window, fake, line, press_, expected):  # noqa: F811
    family.choose(line)

    def pick(box):
        [w for w in walk(box) if w.winfo_class() == "Button"][press_].invoke()

    inner(window, lambda: family.click("ui_cut"), pick)
    window.settle()
    assert fake.offline() == expected
    if len(expected) == 1:
        assert i18n.text("person_partly_cut", cut=1, count=2) in family.table.set(CARD, "state")


def test_restoring_asks_only_when_both_are_cut(family, window, fake):  # noqa: F811
    Control(Service(lambda *a, **k: None)).cut([PHONE, GUEST], HOUR)
    family.refresh()
    window.settle()
    family.choose(PHONE)
    inner(window, lambda: family.click("ui_cut"),
          lambda box: [w for w in walk(box) if w.winfo_class() == "Button"][1].invoke())  # fmt: skip
    window.settle()
    assert fake.offline() == {GUEST}
    family.choose(GUEST)
    family.click("ui_cut")
    assert fake.rules == [] and family.asked == []


def test_a_guest(family, window, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui_devices.DevicesDialog, "_ask_length", lambda self, title, guest=False, starts=False: HOUR)
    family.choose(PHONE)
    family.click("ui_guest")
    assert family.asked == [("ask_guest", "main")]
    assert {d["MACAddress"] for d in fake.rules[0]["Devices"]} == {PHONE, GUEST}
    assert fake.offline() == set() and "guest" in fake.rules[0]["RuleName"]
    assert i18n.text("ui_guest_end") in family.buttons["ui_guest"]["text"]
    family.click("ui_guest")
    assert fake.rules == [] and family.asked[-1][0] == "ask_guest_end"
    family.choose(PC)
    family.click("ui_guest")
    assert fake.rules == [] and one_line(family.problem)


def test_a_guest_has_no_endless_length(devices, window):  # noqa: F811
    def look(box):
        labels = [w["text"] for w in walk(box) if w.winfo_class() == "Button"]
        assert not any(i18n.text("ui_until_restored") in label for label in labels)

    inner(window, lambda: REAL_LENGTH(devices, "x", guest=True), look)


@pytest.mark.parametrize("button", ["ui_cut_others", "ui_cut_line"])
def test_cutting_everyone_warns_about_guests(devices, window, fake, button):  # noqa: F811
    Control(Service(lambda *a, **k: None)).welcome([PHONE], HOUR)
    devices.refresh()
    window.settle()
    devices.answers[:] = [True, False]
    devices.click(button)
    assert devices.asked[-1] == ("ask_cut_guests", "stop") and len(fake.rules) == 1


def fill_in(box, *values):
    for field, value in zip([w for w in walk(box) if w.winfo_class() == "Entry"], values, strict=True):
        field.delete(0, "end")
        field.insert(0, value)


def test_adding_a_device(devices, window, fake):  # noqa: F811
    fake.allow_only(PC)
    devices.refresh()
    window.settle()

    def add(box):
        fill_in(box, "Cousin", "nonsense")
        press(box, "ui_add")
        assert box.winfo_exists(), "a mistake keeps the dialog open"
        fill_in(box, "Cousin", GUEST)
        next(w for w in walk(box) if w.winfo_class() == "Checkbutton").invoke()
        press(box, "ui_add")

    inner(window, lambda: devices.buttons["ui_add"].invoke(), add)
    window.settle()
    assert devices.home.row(GUEST).name == "Cousin" and fake.allowed() == [PC, GUEST]


def test_linking_a_typed_address(devices, window):  # noqa: F811
    devices.choose(PHONE)

    def link(box):
        fill_in(box, "00005E005304")
        next(w for w in walk(box) if w.winfo_class() == "Button").invoke()

    inner(window, lambda: devices.click("ui_link"), link)
    assert set(devices.home.row(PHONE).mates) == {PHONE, GUEST}


def test_removing_a_device(devices, window, fake):  # noqa: F811
    fake.allow_only(PC, MADE_UP)
    devices.click("filter_all")
    devices.refresh()
    window.settle()
    devices.choose(PHONE)
    devices.click("ui_forget")
    assert devices.asked == [] and one_line(devices.problem), "it is online"
    devices.choose(MADE_UP)
    devices.click("ui_forget")
    assert [key for key, _ in devices.asked] == ["ask_forget", "ask_forget_wifi"]
    assert MADE_UP not in shown(devices) and fake.allowed() == [PC]


def test_the_wifi_button(devices, window, fake):  # noqa: F811
    devices.choose(PHONE)
    assert devices.buttons["ui_wifi"]["state"] == "disabled", "everybody may join"
    fake.allow_only(PC, TV)
    devices.refresh()
    window.settle()
    devices.choose(PHONE)
    devices.click("ui_wifi")
    assert fake.allowed() == [PC, TV, PHONE] and devices.asked == [("ask_wifi_on", "main")]
    devices.click("ui_wifi")
    assert fake.allowed() == [PC, TV] and devices.asked[-1] == ("ask_wifi_off", "stop")
    devices.choose(PC)
    devices.click("ui_wifi")
    assert fake.allowed() == [PC, TV] and one_line(devices.problem)


def test_the_wifi_is_opened_and_closed(devices, window, fake):  # noqa: F811
    assert devices.buttons["ui_wifi_open"]["state"] == "disabled", "there is no list"
    fake.allow_only(PC, TV)
    devices.refresh()
    window.settle()
    devices.length = gui_devices.GIVEN_UP
    devices.click("ui_wifi_open")
    assert devices.asked == [] and not household.wifi_open()
    devices.length = HOUR
    devices.answers[:] = [False]
    devices.click("ui_wifi_open")
    assert not household.wifi_open()
    devices.click("ui_wifi_open")
    assert devices.asked == [("ask_wifi_open_until", "stop")] * 2 and household.wifi_open().until
    assert not fake.wifi_lists[0]["MACAddressControlEnabled"]
    assert i18n.text("device_not_listed") in devices.table.set(PHONE, "state")
    assert i18n.text("device_not_listed") not in devices.table.set(TV, "state")
    assert devices.buttons["ui_wifi_open"]["bg"] == GREEN
    assert i18n.text("ui_wifi_only") in devices.buttons["ui_wifi_open"]["text"]
    assert i18n.text("ui_wifi_is_open") in window.result["text"], "also in the main window"
    assert devices.status["fg"] == gui.COLORS["warn"]
    devices.click("ui_wifi_open")
    assert devices.asked[-1] == ("ask_wifi_only_out", "main") and fake.allowed() == [PC, TV]
    assert fake.wifi_lists[0]["MACAddressControlEnabled"] and not household.wifi_open()
    devices.length = None
    devices.click("ui_wifi_open")
    devices.choose(PHONE)
    devices.click("ui_wifi")
    devices.click("ui_wifi_open")
    assert [key for key, _ in devices.asked[-3:]] == ["ask_wifi_open_open", "ask_wifi_on", "ask_wifi_only"]
    assert fake.allowed() == [PC, TV, PHONE] and fake.wifi_lists[0]["MACAddressControlEnabled"]


def test_the_wifi_stays_open_rather_than_locking_out(devices, window, fake):  # noqa: F811
    fake.allow_only(TV)
    devices.refresh()
    window.settle()
    devices.click("ui_wifi_open")
    devices.click("ui_wifi_open")
    assert len(devices.asked) == 1 and one_line(devices.problem)
    assert not fake.wifi_lists[0]["MACAddressControlEnabled"]


def test_devices_without_a_name(family):
    family.click("filter_new")
    assert shown(family) == {TV, MADE_UP}
    household.rename([TV, MADE_UP], "x")
    family.refresh()
    family.window.settle()
    assert not shown(family)
