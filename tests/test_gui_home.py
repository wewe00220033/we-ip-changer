"""The colours and badges of the list, and the dialogs for daily hours, the guest Wi-Fi and the DNS."""

import tkinter as tk

import pytest
from fake_router import GUEST, MADE_UP, PC, PHONE, TV, host
from test_gui import press, pump, walk, window  # noqa: F401
from test_gui_devices import devices, inner  # noqa: F401

from we_ip_changer import gui, gui_devices, gui_home, homenet, household, i18n, plans
from we_ip_changer.daily import Daily

NIGHT = Daily(22 * 60, 6 * 60)


# --- colours --------------------------------------------------------------------------------


def light(color):
    """The relative luminance of WCAG 2."""
    parts = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    r, g, b = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one, two):
    high, low = sorted((light(one), light(two)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_the_contrast_formula():
    assert round(contrast("#ffffff", "#000000"), 2) == 21 and round(contrast("#777777", "#ffffff"), 2) == 4.48


def test_every_line_is_easy_to_read(devices):  # noqa: F811
    lines_are_easy_to_read(devices)


def lines_are_easy_to_read(devices):
    seen = set()
    for name in gui_devices.LOOKS:
        for place in ("", "_inside", "_card"):
            tag = devices.table.tag_configure(name + place)
            assert contrast(str(tag["foreground"]), str(tag["background"])) >= 4.5, name + place
            seen.add((str(tag["foreground"]), str(tag["background"])))
    assert len(seen) == 19  # a card and what is in it stand out unless the state matters more
    assert contrast("#ffffff", gui.COLORS["line"]) >= 4.5  # the chosen line


def look(dialog, line):
    return dialog.table.item(line)["tags"][0]


def badge(dialog, line, key, **params):
    """One of them, not a part of one: the word for "away" can contain the word for "online"."""
    return i18n.text(key, **params) in dialog.table.set(line, "state").strip("\u202b\u202c").split(" · ")


def test_each_state_has_a_colour_and_a_word(devices, window, fake):  # noqa: F811
    fake.hosts += [host(GUEST, "visitor", "192.168.1.20"), host("02:00:5E:00:53:06", "moving", "192.168.1.21")]
    household.protect([TV], True)
    devices.refresh()
    window.settle()
    assert (look(devices, PC), look(devices, TV)) == ("own", "safe")
    assert badge(devices, PC, "device_mine") and badge(devices, TV, "device_protected")
    assert look(devices, PHONE) == "on" and badge(devices, PHONE, "device_online")
    assert look(devices, GUEST) == "notice" and badge(devices, GUEST, "device_new")
    assert look(devices, "02:00:5E:00:53:06") == "notice" and badge(devices, "02:00:5E:00:53:06", "device_made_up")
    devices.click("filter_all")
    assert look(devices, MADE_UP) == "away" and badge(devices, MADE_UP, "device_away")
    devices.choose(PHONE)
    devices.click("ui_cut")
    assert look(devices, PHONE) == "cut" and not badge(devices, PHONE, "device_online")
    household.rename([PHONE, TV], "Sam")
    devices.refresh()
    window.settle()
    card = gui_devices.CARD + PHONE
    assert look(devices, card).endswith("_card") and look(devices, PHONE) == "cut_inside"


# --- daily hours -------------------------------------------------------------------------------


def ask(devices, window, act, now=None, made_up=False):  # noqa: F811
    return inner(window, lambda: gui_home.ask_hours(devices, "phone", now, made_up), act)


@pytest.mark.parametrize("start, end, expected", [
    ("22:00", "06:00", NIGHT), ("2230", "7", Daily(1350, 420)), ("٢٢:٠٠", " 6:00 ", NIGHT), ("0", "6", Daily(0, 360)),
])  # fmt: skip
def test_typed_hours(devices, window, start, end, expected):  # noqa: F811
    def fill(box):
        for field, value in zip(box.fields, (start, end), strict=True):
            field.set(value)
        press(box, "ui_save")

    assert ask(devices, window, fill) == expected


@pytest.mark.parametrize("start, end, why", [
    ("25:00", "6", "daily_time"), ("", "6", "daily_time"), ("22:0", "6", "daily_time"), ("22", "22", "periods_empty"),
])  # fmt: skip
def test_hours_that_cannot_be(devices, window, start, end, why):  # noqa: F811
    def fill(box):
        for field, value in zip(box.fields, (start, end), strict=True):
            field.set(value)
        assert box.act["state"] == "disabled"
        shown = " ".join(c["text"] for c in walk(box) if isinstance(c, tk.Label))
        assert " ".join(i18n.text(why).split()[:4]) in " ".join(shown.split())

    assert ask(devices, window, fill) is gui_home.GIVEN_UP


def test_hours_in_the_daytime_are_offered_as_a_period(devices, window):  # noqa: F811
    seen = []

    def fill(box):
        box.fields[0].set("10:00")
        box.fields[1].set("11:00")
        seen.extend(" ".join(c["text"].split()) for c in walk(box) if isinstance(c, tk.Label))
        assert box.act["state"] == "normal" and not any(c["fg"] == gui.COLORS["bad"] for c in walk(box) if isinstance(c, tk.Label) and c["text"].strip())
        box.days[4].set(False)
        press(box, "ui_save_period")

    found = ask(devices, window, fill)
    assert (found.start, found.end, found.days[4]) == (600, 660, False) and found.daytime and not found.possible
    said = i18n.text("daily_daytime", start="10:00", end="11:00")
    assert any(" ".join(said.split()[:6]) in " ".join(line.strip("\u202b\u202c\u200f").split()) for line in seen)


@pytest.mark.parametrize("before", [None, NIGHT])
def test_daytime_hours_become_a_plan(devices, window, fake, monkeypatch, before):  # noqa: F811
    devices.choose(PHONE)
    if before:
        monkeypatch.setattr(gui_home, "ask_hours", lambda *_: before)
        devices.click("ui_daily")
        window.settle()
        assert len(fake.rules) == 1
    monkeypatch.setattr(gui_home, "ask_hours", lambda *_: Daily(600, 660, (True,) * 6 + (False,)))
    devices.click("ui_daily")
    window.settle()
    [plan] = plans.load()
    assert (plan.kind, plan.keys, plan.periods, plan.days[6]) == (plans.HOURS, (PHONE,), ((600, 660),), False)
    assert fake.rules == [], "the hours from before are replaced"
    devices.click("ui_daily")
    assert devices.asked == [] and len(plans.load()) == 2


def test_daytime_hours_of_a_protected_device_ask_twice(devices, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui_home, "ask_hours", lambda *_: Daily(600, 660))
    devices.choose(PC)
    devices.answers[:] = [True, False]
    devices.click("ui_daily")
    assert plans.load() == () and [name for name, _ in devices.asked] == ["ask_cut_guarded", "ask_cut_guarded_again"]


def test_chosen_days(devices, window):  # noqa: F811
    def fill(box):
        for day in box.days:
            day.set(False)
        assert box.act["state"] == "disabled"
        box.days[3].set(True)
        press(box, "ui_save")

    assert ask(devices, window, fill).days == (False, False, False, True, False, False, False)


def test_taking_hours_away_is_only_offered_when_there_are_some(devices, window):  # noqa: F811
    def labels(box):
        return [b["text"] for b in walk(box) if b.winfo_class() == "Button"]

    ask(devices, window, lambda box: labels(box).index(gui.directed(i18n.text("ui_save"))))
    assert ask(devices, window, lambda box: press(box, "ui_daily_off"), NIGHT) is None
    with pytest.raises(AssertionError):
        ask(devices, window, lambda box: press(box, "ui_daily_off"))


def test_hours_for_all_devices_of_a_person(devices, window, fake, monkeypatch):  # noqa: F811
    household.rename([PHONE, TV], "Sam")
    devices.refresh()
    window.settle()
    asked = []
    monkeypatch.setattr(gui_home, "ask_hours", lambda dialog, *rest: asked.append(rest) or NIGHT)
    monkeypatch.setattr(devices, "_which", lambda back: devices._mates(devices.row))
    devices.choose(gui_devices.CARD + PHONE)
    devices.click("ui_daily")
    assert [r["RuleName"] for r in fake.rules] == ["weip-daily-2200-0600-1111111"]
    assert {d["MACAddress"] for d in fake.rules[0]["Devices"]} == {PHONE, TV}
    assert badge(devices, PHONE, "device_daily", start="22:00", end="06:00")
    assert i18n.text("daily_every", start="22:00", end="06:00") in devices.details["text"].replace("\n", " ")
    devices.click("ui_daily")
    assert asked[1][1] == NIGHT and devices.asked == []


def test_own_hours_ask_first(devices, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui_home, "ask_hours", lambda *_: NIGHT)
    devices.choose(PC)
    devices.answers[:] = [False]
    devices.click("ui_daily")
    assert devices.asked == [("ask_cut_guarded", "stop")] and fake.rules == []
    devices.click("ui_daily")
    assert len(fake.rules) == 1


def test_a_device_in_its_hours(devices, window, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui_home, "ask_hours", lambda *_: NIGHT)
    devices.choose(PHONE)
    devices.click("ui_daily")
    now = fake.now()
    fake.now = lambda: now.replace(hour=23)
    devices.refresh()
    window.settle()
    assert devices.home.row(PHONE).resting and fake.offline() == {PHONE}
    assert look(devices, PHONE) == "rest" and devices.buttons["ui_restore_all"]["state"] == "disabled"


# --- the guest network and the DNS ------------------------------------------------------------------


def answer_boxes(window, press_):  # noqa: F811
    """Press one button in the first dialog that opens, and close those that follow."""
    seen = []

    def look_again():
        if window.closed:
            return
        for box in [c for c in window.root.winfo_children() if isinstance(c, tk.Toplevel)]:
            if box.title() in (gui.text("ui_guest_wifi"), gui.text("ui_dns")) and box.grab_status():
                seen.append("\n".join(c["text"] for c in walk(box) if isinstance(c, tk.Label | tk.Button)))
                press(box, press_ if len(seen) == 1 else "ui_close")
                break
        if len(seen) < 2:
            window.root.after(50, look_again)

    window.root.after(50, look_again)
    return seen


def run(devices, window, button, press_):  # noqa: F811
    seen = answer_boxes(window, press_)
    devices.buttons[button].invoke()
    window.settle()
    pump(window, 0.3)
    window.settle()
    return seen


def words(key):
    """The first words, which are on one line in every font."""
    return " ".join(i18n.text(key).split()[:4])


def test_the_guest_switch(devices, window, fake):  # noqa: F811
    seen = run(devices, window, "ui_guest_wifi", "ui_guest_wifi_on")
    assert fake.guest["Enable"] and devices.asked == [("ask_guest_wifi_on", "main")]
    assert words("guest_wifi_off") in seen[0] and words("guest_wifi_together") in seen[0]
    assert words("guest_wifi_on") in seen[1] and "guest-key-1" not in "".join(seen)


def test_a_weak_guest_network_cannot_be_turned_on(devices, window, fake):  # noqa: F811
    fake.guest["SecMode"] = "Basic"
    seen = run(devices, window, "ui_guest_wifi", "ui_guest_wifi_on")  # the button does nothing
    assert words("guest_wifi_weak") in seen[0] and not fake.guest["Enable"] and devices.asked == []


def test_the_dns(devices, window, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(homenet, "answers", lambda server: True)
    before = dict(fake.lan)
    seen = run(devices, window, "ui_dns", "dns_cloudflare")
    assert fake.lan["DNSServerone"] == "1.1.1.3" and devices.asked == [("ask_dns", "main")]
    assert "192.168.1.1" in seen[0] and "Cloudflare" in seen[1]
    run(devices, window, "ui_dns", "dns_before")
    assert fake.lan == before


def test_a_silent_dns_says_so(devices, window, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(homenet, "answers", lambda server: False)
    before = dict(fake.lan)
    run(devices, window, "ui_dns", "dns_adguard")
    assert fake.lan == before and words("dns_silent") in devices.problem["text"].replace("\n", " ")


def tall_hours(devices, fake):  # noqa: F811
    gui_home.ask_hours(devices, "phone", Daily(1320, 360, (True,) * 6 + (False,)), True)


def refused_hours(devices, fake):  # noqa: F811
    gui_home.ask_hours(devices, "phone", Daily(840, 1020), True)


def weak_guests(devices, fake):  # noqa: F811
    gui_home.guest_network(devices, homenet.GuestWifi(fake.guest | {"SecMode": "Basic"}))


def dns(devices, fake):  # noqa: F811
    gui_home.home_dns(devices, homenet.HomeDns(fake.lan))


@pytest.mark.parametrize("language", i18n.languages())
@pytest.mark.parametrize("size", [100, 150])
@pytest.mark.parametrize("show", [tall_hours, refused_hours, weak_guests, dns])
def test_the_dialogs_fit_on_a_small_screen(window, linked, fake, monkeypatch, language, size, show):  # noqa: F811
    window.speak(language)
    window.text_size = size
    window._show_idle()
    window.settle()
    devices = gui_devices.DevicesDialog(window, gui.directed, gui.COLORS)
    window.settle()
    monkeypatch.setattr(window, "space", (window.px(1024 - 40), window.px(768 - 100)))

    def measure(box):
        box.update_idletasks()
        needed = box.winfo_reqwidth() / window.scale, box.winfo_reqheight() / window.scale
        assert needed[0] <= 984 and needed[1] <= 668

    inner(window, lambda: show(devices, fake), measure)


def test_my_own_things_and_protected_ones_look_different(devices, window):  # noqa: F811
    household.rename([PC, PHONE], "Me")  # the phone is mine because it belongs to the same person
    household.protect([TV], True)
    devices.refresh()
    window.settle()
    assert look(devices, gui_devices.CARD + PC) == "own_card" and look(devices, PHONE) == "own_inside"
    assert look(devices, TV) == "safe"
    green = [name for name, (fore, _) in gui_devices.LOOKS.items() if fore and int(fore[3:5], 16) > int(fore[1:3], 16) + 60]
    assert [n for n in green if int(gui_devices.LOOKS[n][0][5:], 16) < 200] == ["safe"]  # nothing else is green
