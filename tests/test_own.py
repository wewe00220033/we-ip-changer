"""This computer in the list of devices: the strip above it, its place, its colour and its sign."""

import gc
import sys
import threading
import weakref

import pytest
from fake_router import MADE_UP, PC, PC_IP, PHONE, TV, host
from test_gui import one_line, pump, walk, window  # noqa: F401
from test_gui_devices import HOUR, devices  # noqa: F401
from test_gui_home import badge, contrast, look

from we_ip_changer import gui, gui_devices, household, i18n, icons, network
from we_ip_changer.control import Control
from we_ip_changer.daily import Daily
from we_ip_changer.service import Service

CARD = gui_devices.CARD


def plain(value):
    return value.replace("\u202b", "").replace("\u202c", "")


def shown(dialog):
    return {name: label["text"] for name, label in dialog.own_values.items()}


def sign(dialog, line):
    names = {str(image): name for name, image in dialog.pictures.items()}
    return names[str(dialog.table.item(line, "image")[0])][0]


def again(dialog):
    dialog.refresh()
    dialog.window.settle()


@pytest.fixture
def grouped(devices, fake):  # noqa: F811
    """This computer on the Wi-Fi, and a second address of the same person on a cable."""
    fake.hosts[2]["Layer2Interface"] = "LAN4"
    household.rename([PC, TV], "Zed")  # the last one by its name
    again(devices)
    return devices


def test_the_strip_shows_this_computer_without_a_choice(devices, window):  # noqa: F811
    assert devices.table.selection() == () and shown(devices) == {"ip": PC_IP, "mac": PC}
    assert plain(one_line(devices.own_name)) == f"{devices.home.own.name} · {i18n.text('via_wifi')}"
    devices.click("own_ip")
    assert window.root.clipboard_get() == PC_IP and devices.buttons["own_ip"]["text"] == gui.text("ui_copied")
    pump(window, 2.7)
    assert devices.buttons["own_ip"]["text"] == gui.text("ui_copy_ip"), "only for a moment"
    devices.choose(PHONE)
    devices.click("own_mac")
    assert window.root.clipboard_get() == PC, "not that of the chosen device"


def test_the_strip_names_the_person_and_the_cable(grouped, monkeypatch):
    assert plain(one_line(grouped.own_name)) == f"Zed · {i18n.text('via_wifi')}"
    monkeypatch.setattr(network, "own_address", lambda: "192.168.1.9")  # the same person, now at the other device
    again(grouped)
    assert shown(grouped) == {"ip": "192.168.1.9", "mac": TV}
    assert i18n.text("via_cable", port="LAN4") in one_line(grouped.own_name)


def test_an_address_that_the_router_does_not_list(devices, monkeypatch):  # noqa: F811
    monkeypatch.setattr(network, "own_macs", lambda: [PC])  # a card of this computer, but not the one in use
    monkeypatch.setattr(network, "own_address", lambda: "192.168.1.200")
    again(devices)
    assert shown(devices) == {"ip": "192.168.1.200", "mac": "—"}, "no address is made up"
    assert i18n.text("here_unlisted") == plain(one_line(devices.own_name))
    assert (devices.buttons["own_ip"]["state"], devices.buttons["own_mac"]["state"]) == ("normal", "disabled")
    devices.click("own_ip")
    assert devices.window.root.clipboard_get() == "192.168.1.200"


def test_a_computer_that_has_just_left_the_list(devices, fake):  # noqa: F811
    fake.hosts[0]["Active46"] = False  # still there with its old address, which may be another's now
    again(devices)
    assert shown(devices) == {"ip": PC_IP, "mac": "—"}


def test_without_any_address(devices, monkeypatch):  # noqa: F811
    monkeypatch.setattr(network, "own_address", lambda: None)
    again(devices)
    assert shown(devices) == {"ip": "—", "mac": "—"}
    assert i18n.text("here_unknown") == plain(one_line(devices.own_name))
    monkeypatch.setattr(network, "own_macs", lambda: [PC])  # the cards still tell
    again(devices)
    assert shown(devices) == {"ip": PC_IP, "mac": PC}


def test_the_address_is_there_before_the_router_answers(window, linked, monkeypatch):  # noqa: F811
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    monkeypatch.setattr(gui_devices.DevicesDialog, "refresh", lambda self: None)
    window._show_idle()
    window.settle()
    dialog = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    assert shown(dialog) == {"ip": PC_IP, "mac": "—"} and one_line(dialog.own_name) == ""
    dialog.box.destroy()


def test_it_is_always_the_first(grouped, fake):
    fake.hosts.append(host("00:00:5E:00:53:0B", "aaa", "192.168.1.50"))
    for shown_ones in "all", "online":
        grouped.click("filter_" + shown_ones)
        again(grouped)
        assert grouped.table.get_children()[:3] == (CARD + PC, PC, TV)


def test_a_person_with_this_computer_does_not_look_like_the_others(grouped):
    household.rename([PHONE, MADE_UP], "Sam")
    again(grouped)
    table = grouped.table
    assert (look(grouped, CARD + PC), look(grouped, PC), look(grouped, TV)) == ("own_card", "own_inside", "own_inside")
    assert badge(grouped, CARD + PC, "device_mine") and badge(grouped, PC, "device_mine") and not badge(grouped, TV, "device_mine")
    assert not badge(grouped, CARD + PHONE, "device_mine")
    assert (sign(grouped, CARD + PC), sign(grouped, PC), sign(grouped, TV)) == ("me", "me", "cable")
    assert (sign(grouped, CARD + PHONE), sign(grouped, PHONE)) == ("people", "wifi")
    tags = [name + place for name in gui_devices.LOOKS for place in ("", "_inside", "_card")]
    backs = {tag: str(table.tag_configure(tag)["background"]) for tag in tags}
    own = {back for tag, back in backs.items() if tag.startswith("own")}
    others = {back for tag, back in backs.items() if not tag.startswith("own")}
    assert own == {gui_devices.OWN_BACK, gui_devices.OWN_INSIDE} and not own & others


def test_it_keeps_its_colour_when_it_is_cut(grouped, fake, pace):
    Control(Service(pace=pace)).cut_all(HOUR)
    again(grouped)
    assert (look(grouped, CARD + PC), look(grouped, TV), look(grouped, PHONE)) == ("own_cut_card", "own_cut_inside", "cut")


def test_the_strip_and_the_signs_are_easy_to_see(devices):  # noqa: F811
    for part in walk(devices.strip):
        if isinstance(part, gui.tk.Label) and part["text"]:
            assert contrast(str(part["fg"]), str(part["bg"])) >= 4.5, part["text"]
    for _, color in icons.SHAPES.values():
        for back in gui_devices.OWN_BACK, gui_devices.OWN_INSIDE:
            assert contrast(color, back) >= 3


@pytest.mark.parametrize("language", ["ar", "en"])
@pytest.mark.parametrize("size", [100, 150])
@pytest.mark.parametrize("address", [PC_IP, "192.168.100.200"])
def test_nothing_in_the_strip_is_cut_off(window, linked, fake, monkeypatch, language, size, address):  # noqa: F811
    monkeypatch.setattr(network, "own_address", lambda: address)
    monkeypatch.setattr(window, "space", (window.px(1024 - 40), window.px(768 - 100)))
    monkeypatch.setattr(window, "_cover", lambda box: False)
    window.speak(language)
    window.text_size = size
    household.rename([PC, TV], "M" * 30)
    window._show_idle()
    window.root.deiconify()  # the dialogs of a hidden window are not shown
    window.settle()
    dialog = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    wide = dialog.where.winfo_width()
    dialog.buttons["own_ip"].invoke()
    window.root.update()
    assert dialog.where.winfo_width() == wide, "nothing moves"
    dialog.strip.update_idletasks()
    assert dialog.strip.winfo_reqwidth() + 2 * window.px(20) <= window.space[0], "no wider than the screen"
    seen = dialog.box.winfo_viewable()
    assert seen or sys.platform != "win32"  # without a window manager it takes a moment
    for part in walk(dialog.strip) if seen else ():
        if isinstance(part, (gui.tk.Label, gui.tk.Button)):
            assert part.winfo_ismapped() and part.winfo_reqwidth() <= part.winfo_width() + 1, part["text"]
            assert part.winfo_reqheight() <= part.winfo_height() + 1, part["text"]
    if address == PC_IP:
        wide = dialog.measure_title(dialog.table.set(CARD + PC, "state"))
        assert wide <= dialog.table.column("state", "width") or dialog.wanted["name"] <= dialog.widths["name"]
    dialog.box.destroy()


def test_a_window_closed_during_work_leaves_nothing_to_the_worker(window, linked):
    """Its pictures are freed by the window, because each takes a second in another thread."""
    dialog = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    go, left = threading.Event(), [weakref.ref(p) for p in dialog.pictures.values()]
    window.run(lambda service: go.wait(20), lambda result: None, quiet=True)
    gc.disable()  # not by chance
    try:
        dialog.box.destroy()
        del dialog
        window.root.update()
        assert window.worker and not any(p() for p in left)
    finally:
        gc.enable()
        go.set()
        window.settle()


def test_a_name_wider_than_a_line_is_divided(window):
    label = window._paragraph(window.root, 100)
    label.say("a " + "M" * 40 + " b")
    lines = [plain(line) for line in label["text"].split("\n")]
    assert "".join(lines).replace(" ", "") == "a" + "M" * 40 + "b"
    assert len(lines) > 2 and max(map(label.measure, lines)) <= label.width
    label.width = 1  # there is always an end
    label.say("MMM")
    assert plain(label["text"]).split() == ["M"] * 3


def hours_around(now):
    return Daily(22 * 60, 13 * 60) if now.hour < 12 else Daily(11 * 60, 6 * 60)


def test_it_keeps_its_colour_during_its_daily_hours(grouped, fake, pace):
    Control(Service(pace=pace)).set_daily([PC, TV], hours_around(fake.now()), sure=True)
    again(grouped)
    assert (look(grouped, CARD + PC), look(grouped, PC)) == ("own_rest_card", "own_rest_inside")


def test_no_other_sign_has_the_same_shape():
    spots = [(x + 0.5, y + 0.5) for x in range(icons.GRID) for y in range(icons.GRID)]
    drawn = {name: tuple(shape(x, y) for x, y in spots) for name, (shape, _) in icons.SHAPES.items()}
    assert len(set(drawn.values())) == len(icons.SHAPES)


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_whole_state_of_a_person_is_shown(grouped, window, fake, pace, monkeypatch, language):  # noqa: F811
    """It says more than the line of any device, and in bold."""
    household.protect([TV], True)
    Control(Service(pace=pace)).set_daily([TV], hours_around(fake.now()), sure=True)
    again(grouped)
    window.speak(language)
    window.text_size = 130
    monkeypatch.setattr(window, "_cover", lambda box: False)
    for width in range(1700, 900, -100):  # columns go one after another, and then the others get narrower
        monkeypatch.setattr(window, "space", (window.px(width), window.px(900)))
        dialog = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS, grouped.home)
        state = dialog.table.set(CARD + PC, "state")
        # What is asked for, because a real screen that is narrower than this gives less.
        assert dialog.measure_title(state) + window.px(8) <= dialog.wanted["state"], width
        dialog.box.destroy()
