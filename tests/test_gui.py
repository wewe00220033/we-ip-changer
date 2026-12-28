import contextlib
import csv
import io
import json
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import urllib.parse

import pytest
from fake_router import PASSWORD, USER

from we_ip_changer import (
    __version__, autostart, config, credentials, editing, gui, history, household, i18n, network, phone,
    routers, shortcuts, updates, watcher,
)  # fmt: skip
from we_ip_changer.service import Service

NEW = "9.8.7.6"
REAL_ASK = gui.Window._ask
REAL_ICON = gui._icon
RESET = "/api/ntwk/wan", "pppreset"


@pytest.fixture
def window(monkeypatch, pace):
    monkeypatch.setattr(gui, "Service", lambda emit, real: setattr(pace, "cancel", real.cancel)
                        or Service(emit, pace))  # fmt: skip
    monkeypatch.setattr(gui.Window, "_ask", lambda *a, **k: True)
    monkeypatch.setattr(autostart, "state", lambda: autostart.OFF)
    monkeypatch.setattr(shortcuts, "supported", lambda: True)
    monkeypatch.setattr(shortcuts, "exist", lambda: False)
    root = gui.new_root()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda kind, e, trace: errors.append(e)
    root.tk.createcommand("bgerror", errors.append)  # what Tk itself reports, such as a timer of something closed
    w = gui.Window(root)
    w.settle = lambda: settle(w)
    w.errors = errors
    w.settle()
    yield w
    assert errors == []
    if w.worker:
        w.worker.join(10)
    w.close()


def settle(w):
    deadline = time.time() + 15
    while w.worker or w.aside or not w.inbox.empty():
        assert time.time() < deadline, "the window is stuck"
        w.root.update()
        time.sleep(0.01)
    w.root.update()


def pump(w, seconds=0.5):
    """Everything that happens in this time, also when the window is closed meanwhile."""
    end = time.time() + seconds
    while time.time() < end and not w.closed:
        with contextlib.suppress(tk.TclError):  # closed by this very step
            w.root.update()
        time.sleep(0.01)


def state(w, key):
    return w.buttons[key]["state"]


def test_start_survives_a_passing_tk_failure(monkeypatch):
    results = [tk.TclError("Can't find a usable tk.tcl"), "root"]

    def flaky():
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(gui.tk, "Tk", flaky)
    assert gui.new_root() == "root"


def test_first_run_only_offers_what_works(window):
    assert state(window, "ui_change") == "disabled"
    assert state(window, "ui_setup") == "normal"
    assert state(window, "ui_stop") == "disabled"


def test_change(fake, linked, window):
    fake.next_ips = [NEW]
    window.change()
    assert state(window, "ui_change") == "disabled" and state(window, "ui_stop") == "normal"
    window.settle()
    assert window.new_ip["text"] == window.ip["text"] == NEW
    assert window.old_ip["text"] == "5.6.7.8"
    assert state(window, "ui_change") == "normal"
    assert fake.session is None


def test_an_update_is_offered_and_installed_after_a_yes(window, monkeypatch):
    release = updates.Release("99.0.0", "", 1, "")
    done = []
    monkeypatch.setattr(updates, "find", lambda: None)
    window.update()
    window.settle()
    assert __version__ in window.log_lines[-1][0]
    monkeypatch.setattr(updates, "find", lambda: release)
    monkeypatch.setattr(updates, "install", lambda *a: done.append(a[0]))
    monkeypatch.setattr(gui.paths, "launch", lambda *a: done.append(a))
    monkeypatch.setattr(window, "_ask", lambda *a, **k: False)
    window.update()
    window.settle()
    assert done == [] and "99.0.0" in window.updater["text"]
    monkeypatch.setattr(window, "_ask", lambda *a, **k: True)
    window.update()
    pump(window, 15)
    assert done == [release, ("gui",)] and window.closed and window.errors == []


def test_nothing_more_is_drawn_after_a_step_closed_the_window(window):
    """Seen after a real update: the rest of the same round used the closed window."""
    later = []
    window.worker = threading.Thread()  # or the clock would not be drawn
    window.inbox.put((window.close,))
    window.inbox.put((later.append, "later"))
    pump(window)
    window.worker = None
    assert window.closed and later == [] and window.errors == []
    window.close()  # a second time does no harm


@pytest.mark.parametrize("from_a_button", [True, False])
def test_the_window_can_be_closed_while_a_question_is_open(window, monkeypatch, from_a_button):
    monkeypatch.setattr(gui.Window, "_ask", REAL_ASK)
    answers = []
    window.root.after(200, window.close)
    ask = lambda: answers.append(window._ask("ask_reboot", "x"))  # noqa: E731
    ask() if from_a_button else window.inbox.put((ask,))
    pump(window)
    assert window.closed and answers == [False] and window.errors == []


def test_no_timer_outlives_the_window(window):
    window.toggle_autostart()  # looks again after a moment
    window.zoom(1)
    window.close()
    assert window.root.tk.call("after", "info") in ("", ())


def test_a_timer_survives_that_everything_is_drawn_again(window):
    window.root.after(50, window._show_idle)
    window._rebuild()
    pump(window, 0.2)
    assert window.errors == []


def test_a_question_can_be_closed_while_its_button_is_held(window):
    box, _ = window._dialog("app_title")
    button = window._button(box, "x", "stop", lambda: None)
    button.pack()
    window._must_hold(button, lambda: window.errors.append("ran"))
    window.root.update()
    button.event_generate("<ButtonPress-1>")
    box.destroy()
    pump(window, gui.HOLD_MS / 1000 + 0.3)
    assert window.errors == []


def test_the_daily_look_marks_the_button(window, monkeypatch):
    monkeypatch.setattr(updates, "daily", lambda: "99.0.0")
    window._look_for_update()
    window.settle()
    assert "99.0.0" in window.updater["text"]
    assert window.updater["bg"] == gui.COLORS["main"]


def test_same_ip_and_errors_are_shown(fake, linked, window):
    window.change()
    window.settle()
    assert window.new_ip["text"] == "—"
    fake.other_admin = True
    window.check()
    window.settle()
    assert window.log_lines[-1][1] == "bad"
    assert state(window, "ui_check") == "normal"


def test_stop(fake, linked, window):
    window.change()
    window.stop()
    window.settle()
    assert fake.session is None
    assert state(window, "ui_change") == "normal"
    assert i18n.text("cancelled") in window.log_lines[-1][0]


def test_a_bug_in_one_step_does_not_freeze_the_window(window):
    def bug(_):
        raise RuntimeError("bug")

    window.root.report_callback_exception = lambda *a: None
    window.inbox.put((bug, None))
    window.settle()
    window.run(lambda service: bug(None), lambda _: None)
    window.settle()
    assert "bug" in window.log_lines[-1][0]
    assert state(window, "ui_doctor") == "normal"


def test_setup_then_check(fake, linked, window):
    window.run(lambda s: s.setup(fake.host, USER, PASSWORD), lambda _: window.check())
    window.settle()
    assert window.online["fg"] == gui.COLORS["good"]


def test_every_button_dialog_and_language(window):
    for language in ("en", "ar"):
        window.speak(language)
        window.settle()
        window.open_setup()
        window.open_settings()
        window.show_history()
        window.self_check()
        window.settle()
        for child in window.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.destroy()
    assert config.load().window_language == "ar"


def test_damaged_settings_do_not_stop_the_window(home, window):
    (home / "settings.json").write_text("{")
    window.open_settings()
    window.refresh_ip()
    window.settle()
    assert any(line[1] == "bad" for line in window.log_lines)


# --- how it looks ---


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def dialog(window):
    return next(c for c in window.root.winfo_children() if isinstance(c, tk.Toplevel))


def press(parent, key):
    button = next(c for c in walk(parent) if isinstance(c, tk.Button) and i18n.text(key) in c["text"])
    button.invoke()


@pytest.mark.parametrize("size", [100, 150])
@pytest.mark.parametrize("language", i18n.languages())
def test_nothing_is_cut_off_in_the_smallest_window(window, language, size):
    config.update({"text_size": size})
    window.speak(language)
    window.settle()
    window.root.deiconify()
    window.root.geometry("%dx%d" % window.root.minsize())
    for card in (window.ip, window.new_ip, window.old_ip):
        card.configure(text="255.255.255.255")
    for status in ("ui_failed", "ui_not_linked", "ui_working", "ui_not_changed"):
        window.result.configure(text=gui.text(status))
        window.root.update()
        for w in walk(window.root):
            if isinstance(w, tk.Label | tk.Button | tk.Checkbutton):
                assert w.winfo_width() >= w.winfo_reqwidth(), w["text"]
                assert w.winfo_height() >= w.winfo_reqheight(), w["text"]


def test_only_usable_buttons_look_usable(window):
    colors = {key: b["bg"] for key, b in window.buttons.items()}
    for key, button in window.buttons.items():
        assert (colors[key] == gui.COLORS["off"]) == (button["state"] == "disabled"), key
    assert [k for k, c in colors.items() if c == gui.COLORS["main"]] == ["ui_setup"]


def test_newest_line_stays_visible_when_the_window_shrinks(window):
    window.root.deiconify()
    window.root.update()  # drawn at its full size first
    for i in range(60):
        window.write(f"line {i}")
    window.root.update()
    window.root.geometry("%dx%d" % window.root.minsize())
    window.root.update()
    assert window.log.yview()[1] == 1.0


def test_settings_dialog_saves_every_page_and_points_at_mistakes(window):
    config.update({"reconnect_timeout": 123})  # a value that no other setting has
    window.open_settings()
    box = dialog(window)
    timeout = next(c for c in walk(box) if isinstance(c, tk.Entry) and c.get() == "123")
    timeout.insert("end", "999")
    press(box, "ui_save")
    shown = " ".join(c["text"] for c in walk(box) if isinstance(c, tk.Label))
    assert i18n.text("setting_reconnect_timeout") in shown and "30-900" in shown
    chosen = [c["text"] for c in walk(box) if isinstance(c, tk.Button) and c["fg"] == gui.COLORS["title"]]
    assert chosen == [gui.text("group_limits")]
    timeout.delete(0, "end")
    timeout.insert(0, "200")
    press(box, "ui_save")
    window.settle()
    assert config.load() == config.replace(config.Settings(), reconnect_timeout=200)


def test_password_is_hidden_until_asked(window):
    window.open_setup()
    box = dialog(window)
    password = [c for c in walk(box) if isinstance(c, tk.Entry)][-1]
    assert password["show"] == "•"
    next(c for c in walk(box) if isinstance(c, tk.Checkbutton)).invoke()
    assert password["show"] == ""


# --- questions, the history and the link to the code ---


def answer(window, monkeypatch, action, reply):
    """Run something that asks, and `reply(box)` once the question is open."""
    monkeypatch.setattr(gui.Window, "_ask", REAL_ASK)
    problems = []

    def later():
        box = dialog(window)
        try:
            reply(box)
        except Exception as e:  # it must not leave the test waiting for an answer
            problems.append(e)
        if box.winfo_exists():
            box.destroy()

    window.root.after(50, later)
    action()
    assert problems == []
    window.settle()


def colors_of(box):
    return {c["text"]: c["bg"] for c in walk(box) if isinstance(c, tk.Button)}


@pytest.mark.parametrize("language", i18n.languages())
def test_a_question_has_coloured_buttons_and_waits(fake, linked, window, monkeypatch, language):
    fake.next_ips = [NEW]
    window.speak(language)
    window.settle()
    seen = []
    for action in (window.change, window.reboot):
        answer(window, monkeypatch, action, lambda box: seen.append((colors_of(box), paragraphs(box))))
    cancel = gui.text("ui_cancel"), gui.COLORS["plain"]
    assert seen == [
        (dict([(gui.text("ui_change"), gui.COLORS["main"]), cancel]), [i18n.text("ask_change")]),
        (dict([(gui.text("ui_reboot"), gui.COLORS["stop"]), cancel]), [i18n.text("ask_reboot"), i18n.text("ui_hold_note")]),
    ]
    assert fake.count(*RESET) == 0 and fake.count("/api/service/reboot.cgi") == 0
    answer(window, monkeypatch, window.change, lambda box: press(box, "ui_cancel"))
    assert fake.count(*RESET) == 0
    answer(window, monkeypatch, window.change, lambda box: press(box, "ui_change"))
    assert fake.count(*RESET) == 1


def hold(box, key, milliseconds=gui.HOLD_MS + 700):
    """Keep the mouse button down on it, as a person does."""
    box.master.deiconify()  # Linux gives no events to a question whose window is hidden
    box.update()
    button = next(c for c in walk(box) if isinstance(c, tk.Button) and c["text"] == gui.text(key))
    button.event_generate("<ButtonPress-1>")
    end = time.time() + milliseconds / 1000
    while time.time() < end and box.winfo_exists():
        box.update()
        time.sleep(0.01)
    if box.winfo_exists():
        button.event_generate("<ButtonRelease-1>")
        box.update()


def test_a_dangerous_button_must_be_held(fake, linked, window, monkeypatch):
    restarts = "/api/service/reboot.cgi"
    answer(window, monkeypatch, window.reboot, lambda box: press(box, "ui_reboot"))
    answer(window, monkeypatch, window.reboot, lambda box: hold(box, "ui_reboot", gui.HOLD_MS // 2))

    def twice(box):  # two short ones do not add up
        for _ in range(2):
            hold(box, "ui_reboot", gui.HOLD_MS * 2 // 3)

    def slips(box):
        button = next(c for c in walk(box) if isinstance(c, tk.Button) and c["text"] == gui.text("ui_reboot"))
        window.root.after(gui.HOLD_MS // 2, lambda: button.event_generate("<B1-Motion>", x=-5, y=5))
        hold(box, "ui_reboot")

    answer(window, monkeypatch, window.reboot, twice)
    answer(window, monkeypatch, window.reboot, slips)
    assert fake.count(restarts) == 0
    answer(window, monkeypatch, window.reboot, lambda box: hold(box, "ui_reboot"))
    assert fake.count(restarts) == 1
    assert i18n.text("reboot_done") in window.log_lines[-1][0]


def test_enter_alone_never_agrees(window, monkeypatch):
    focused = []
    monkeypatch.setattr(tk.Button, "focus_set", lambda button: focused.append(button["text"]))
    answer(window, monkeypatch, window.change, lambda box: None)
    assert focused == [gui.text("ui_cancel")]


def test_question_before_a_change_can_be_turned_off(fake, linked, window, monkeypatch):
    monkeypatch.setattr(window, "_ask", lambda *a, **k: pytest.fail("asked"))
    fake.next_ips = [NEW]
    config.update({"ask_change": False})
    window.change()
    window.settle()
    assert fake.count(*RESET) == 1


@pytest.mark.parametrize("language", i18n.languages())
def test_history_is_shown_copied_and_cleared(window, monkeypatch, language):
    window.speak(language)
    window.settle()
    for number in range(30):
        history.add(history.CHANGED, f"5.6.7.{number}", NEW, 1000)
    history.add(history.HEALED, None, None, 1000)
    window.show_history()
    box = dialog(window)
    lines = next(c for c in walk(box) if isinstance(c, tk.Text))
    assert lines.get("1.0", "end").count(NEW) == 30 and lines["state"] == "disabled"
    press(box, "ui_copy_history")
    kept = window.root.clipboard_get().split("\n")
    assert len(kept) == 31 and "[IP-1]" in kept[0] and "[IP-2]" in kept[0] and "[IP-3]" in kept[1]
    assert NEW not in "".join(kept) and "5.6.7" not in "".join(kept)
    assert not any(mark in "".join(kept) for mark in (gui.RTL_START, gui.RTL_END))
    window.write("the last step", "bad")
    press(box, "ui_copy_steps")
    steps = window.root.clipboard_get()
    assert __version__ in steps and "the last step" in steps and gui.RTL_START not in steps
    answer(window, monkeypatch, lambda: press(box, "ui_clear_history"), lambda b: press(b, "ui_cancel"))
    assert len(history.read()) == 31
    window.show_history()
    box = dialog(window)
    answer(window, monkeypatch, lambda: press(box, "ui_clear_history"), lambda b: press(b, "ui_clear_history"))
    assert len(history.read()) == 31, "a short press is not enough"
    window.show_history()
    box = dialog(window)
    answer(window, monkeypatch, lambda: press(box, "ui_clear_history"), lambda b: hold(b, "ui_clear_history"))
    assert history.read() == []
    window.show_history()
    box = dialog(window)
    assert i18n.text("history_empty") in next(c for c in walk(box) if isinstance(c, tk.Text)).get("1.0", "end")
    states = {c["text"]: c["state"] for c in walk(box) if isinstance(c, tk.Button)}
    assert states[gui.text("ui_copy_history")] == states[gui.text("ui_clear_history")] == "disabled"


def test_no_timer_is_left_behind_by_a_closed_dialog(window):
    """Its name in Tk may be given to something else, which the timer would then start."""
    window.show_history()
    box = dialog(window)
    press(box, "ui_copy_steps")
    box.destroy()
    call, split = window.root.tk.call, window.root.tk.splitlist
    timers = [split(call("after", "info", timer))[0] for timer in split(call("after", "info"))]
    names = [split(timer)[0] for timer in timers]
    assert names and all(call("info", "commands", name) for name in names)


def test_settings_show_the_version_and_the_link(window, monkeypatch):
    opened = []
    monkeypatch.setattr(gui.webbrowser, "open", opened.append)
    window.open_settings()
    box = dialog(window)
    assert any(__version__ in c["text"] for c in walk(box) if isinstance(c, tk.Label))
    press(box, "ui_open_github")
    press(box, "ui_copy_link")
    assert opened == [window.root.clipboard_get()] == ["https://github.com/wewe00220033/we-ip-changer"]


# --- other routers, and the phone ---


def test_another_router_model_can_be_chosen(window, monkeypatch):
    class Other(routers.available()[routers.DEFAULT]):
        model, title, default_user = "other", "Other Router", "root"

    models = {**routers.available(), "other": Other}
    monkeypatch.setattr(routers, "available", lambda: models)
    seen = []
    monkeypatch.setattr(Service, "setup", lambda self, *a: seen.append(a))
    monkeypatch.setattr(window, "check", lambda: None)
    window.open_setup()
    box = dialog(window)
    menu = next(c for c in walk(box) if isinstance(c, tk.Menubutton))
    menu.nametowidget(menu["menu"]).invoke(1)
    user, password = [c for c in walk(box) if isinstance(c, tk.Entry)][-2:]
    assert user.get() == "root"
    password.insert(0, "x")
    press(box, "ui_setup")
    window.settle()
    assert seen[0][3] == "other"


def test_phone_dialog(window, monkeypatch):
    started = []
    monkeypatch.setattr(autostart, "start_now", lambda: started.append(1) or True)
    monkeypatch.setattr(network, "own_address", lambda: "192.168.1.7")
    window.open_phone()
    box = dialog(window)

    def placed(widget):  # not "mapped": Linux hides dialogs of the hidden test window
        return widget is box or (widget.winfo_manager() and placed(widget.master))

    def shown():
        window.root.update()
        found = [c for c in walk(box) if placed(c)]
        labels = [c["text"] for c in found if isinstance(c, tk.Label)]
        return " ".join(labels + [c.get() for c in found if isinstance(c, tk.Entry)])

    assert "192.168.1.7" not in shown()
    switch = next(c for c in walk(box) if isinstance(c, tk.Checkbutton))
    switch.invoke()
    window.settle()
    code = phone.access().code
    assert "http://192.168.1.7:8765" in shown() and f"{code[:4]} {code[4:]}" in shown()
    assert started and config.load().phone
    press(box, "phone_new_code")
    assert phone.access().code != code and f"{code[:4]} {code[4:]}" not in shown()
    switch.invoke()
    window.settle()
    assert not config.load().phone and "192.168.1.7" not in shown()


def test_link_and_code_can_be_copied(window, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: "192.168.1.7")
    config.update({"phone": True})
    window.open_phone()
    box = dialog(window)
    link, code = (c for c in walk(box) if isinstance(c, tk.Entry))
    press(box, "ui_copy_link")
    assert window.root.clipboard_get() == link.get() == "http://192.168.1.7:8765"
    assert any(c["text"] == gui.text("ui_copied") for c in walk(box) if isinstance(c, tk.Label))
    press(box, "ui_copy_code")
    assert window.root.clipboard_get() == phone.access().code == code.get().replace(" ", "")
    press(box, "phone_new_code")
    press(box, "ui_copy_code")
    assert window.root.clipboard_get() == phone.access().code

    # They can be selected and copied by hand, but not changed.
    link.select_range(0, "end")
    link.event_generate("<<Copy>>")
    assert window.root.clipboard_get() == link.get()
    menu = editing.menu_for(link, i18n.text, {})
    assert labels(menu, "normal") == [i18n.text("edit_copy"), i18n.text("edit_all")]
    assert labels(menu, "disabled") == []
    copied(window, "other")
    link.event_generate("<<Paste>>")
    assert link.get() == "http://192.168.1.7:8765"


def test_no_link_to_copy_without_a_home_network(window, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: None)
    config.update({"phone": True})
    window.open_phone()
    box = dialog(window)
    button = next(c for c in walk(box) if isinstance(c, tk.Button) and c["text"] == gui.text("ui_copy_link"))
    assert button["state"] == "disabled"


def one_line(label):
    lines = label["text"].split("\n")
    if label["text"] and i18n.is_rtl():
        assert all(line.startswith(gui.RTL_START) and line.endswith(gui.RTL_END) for line in lines)
    return " ".join(line.strip(gui.RTL_START + gui.RTL_END) for line in lines)


def paragraphs(box):
    return [one_line(c) for c in walk(box) if isinstance(c, gui.Paragraph)]


@pytest.mark.parametrize("language", i18n.languages())
def test_every_line_of_a_long_text_has_its_direction(window, language):
    window.speak(language)
    window.open_phone()
    box = dialog(window)
    assert i18n.text("phone_note") in paragraphs(box)
    notes = [c for c in walk(box) if isinstance(c, gui.Paragraph)]
    assert any("\n" in c["text"] for c in notes)
    assert all(c.measure(line) <= c.width for c in notes for line in c["text"].split("\n"))


# --- size of the text ---


def size_of(widget):
    return tkfont.Font(widget.master, widget["font"]).actual("size")


def test_text_is_readable_and_can_grow(window):
    assert size_of(window.log) >= 13 and size_of(window.buttons["ui_change"]) >= 12
    before = size_of(window.log)
    window.space = 9999, 9999  # whatever screen the tests run on
    window.root.geometry("%dx%d" % window.root.minsize())
    window.write("kept")
    bigger = next(b for b in walk(window.root) if isinstance(b, tk.Button) and b["text"] == "A+")
    bigger.invoke()
    window.settle()
    assert size_of(window.log) > before
    assert config.load().text_size == window.text_size == 110
    assert "kept" in window.log.get("1.0", "end")


def test_text_never_grows_beyond_the_screen(window):
    window.space = tuple(length + 5 for length in window.root.minsize())
    window.resize_text(50)
    window.settle()
    assert window.root.minsize()[0] <= window.space[0] and window.root.minsize()[1] <= window.space[1]
    assert config.load().text_size == window.text_size < 150
    assert i18n.text("ui_text_biggest") in window.log_lines[-1][0]
    window.resize_text(-1000)
    window.settle()
    assert config.load().text_size == config.FIELDS["text_size"].metadata["low"]


def test_text_size_from_the_settings_dialog(window):
    window.space = 9999, 9999
    window.open_settings()
    box = dialog(window)
    entry = next(c for c in walk(box) if isinstance(c, tk.Entry) and c.get() == "100")
    entry.delete(0, "end")
    entry.insert(0, "120")
    press(box, "ui_save")
    window.settle()
    assert window.text_size == 120


def test_window_stays_on_the_screen_when_it_grows(window):
    window.root.geometry("+%d+%d" % (window.space[0] - 300, window.space[1] - 300))
    window.root.deiconify()
    window.root.update()
    window.resize_text(20)
    window.settle()
    window.root.update()
    root = window.root
    assert root.winfo_x() + root.winfo_width() <= root.winfo_screenwidth()
    assert root.winfo_y() + root.winfo_height() <= root.winfo_screenheight()


def turn(window, *directions):
    for direction in directions:
        window.zoom(direction)
    deadline = time.time() + 15
    while window.zooming:
        assert time.time() < deadline, "the new size was never drawn"
        window.root.update()
        time.sleep(0.01)
    window.settle()


def test_zoom_keys_and_wheel(window):
    """Windows' numbers of the keys, so the keyboard language does not matter."""
    window.space = 9999, 9999
    seen = []
    bound = {}

    class Root:
        bind_all = staticmethod(lambda event, action: bound.setdefault(event, action))

    editing.on_zoom(Root, seen.append)

    def event(**values):
        return type("Event", (), {"state": 0x4, "keysym": "??", "keycode": 0, **values})

    if sys.platform == "win32":
        keys = [{"keycode": code} for code in (187, 107, 189, 109, 48, 96)]
    else:
        names = "equal", "KP_Add", "minus", "KP_Subtract", "0", "KP_0"
        keys = [{"keysym": name} for name in names]
    for key in keys:
        bound["<Control-KeyPress>"](event(**key))
    assert seen == [1, 1, -1, -1, 0, 0]
    bound["<Control-KeyPress>"](event(keycode=ord("V"), keysym="v"))
    bound["<Control-KeyPress>"](event(**keys[0], state=0x4 | editing.ALT))
    assert len(seen) == 6
    seen.clear()
    for delta in (120, -240, 60, 60, -40, -40):
        bound["<Control-MouseWheel>"](event(delta=delta))
    assert seen == [1, -1, -1, 1]  # small parts add up to whole steps


def test_zoom_goes_both_ways_and_back(window):
    window.space = 9999, 9999
    turn(window, 1, 1, 1)
    assert window.text_size == config.load().text_size == 130
    turn(window, -1)
    assert window.text_size == 120
    turn(window, 0)
    assert window.text_size == config.load().text_size == 100
    turn(window, *[-1] * 20)
    assert window.text_size == config.FIELDS["text_size"].metadata["low"]


def test_zoom_never_closes_a_dialog_with_something_typed_in_it(window, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: "192.168.1.7")
    config.update({"phone": True})
    window.space = 9999, 9999
    window.open_setup()
    box = dialog(window)
    turn(window, 1)
    assert box.winfo_exists() and window.text_size == 100
    box.destroy()
    window.open_phone()
    turn(window, 1)
    assert window.text_size == 110
    assert any(isinstance(c, tk.Entry) for c in walk(dialog(window)))  # open again, bigger


# --- the pointer must not scramble the log ---


def split_lines(log):
    """Marks inside a line: what is on their two sides is drawn separately."""
    edges = ("linestart", "lineend")
    return [m for m in log.mark_names() if all(log.compare(m, "!=", f"{m} {e}") for e in edges)]


def test_pointer_does_not_split_a_line(window):
    window.speak("ar")
    window.root.deiconify()
    for _ in range(4):
        window.write("الاتصال INTERNET_TR069_R_PTM2، عنوان الراوتر 5.6.7.8")
    window.root.update()
    log = window.log
    line = log.index("end-3l").split(".")[0]
    left, top, _, height = log.bbox(f"{line}.end-3c")
    where = {"x": left + 1, "y": top + height // 2}
    log.event_generate("<Enter>", **where)
    log.event_generate("<Motion>", **where)
    window.write("another line, drawn while the pointer rests")
    window.root.update()
    assert split_lines(log) == []
    line = log.index(f"@{left + 60},{where['y']}").split(".")[0]  # the new line has moved the others
    log.event_generate("<ButtonPress-1>", **where)
    log.event_generate("<Motion>", x=left + 60, y=where["y"], state=0x100)
    log.event_generate("<ButtonRelease-1>", x=left + 60, y=where["y"], state=0x100)
    window.root.update()
    assert split_lines(log) == []
    chosen = log.get("sel.first", "sel.last")
    assert chosen == log.get(f"{line}.0", f"{line}.end")  # whole, so it can be copied


def test_a_split_line_heals_by_itself(window):
    """Seen once in a picture, with the pointer resting while a dialog was open."""
    window.speak("ar")
    window.write("العنوان ما اتغيّرش")
    window.log.mark_set("current", "end-2l linestart+20c")
    assert split_lines(window.log) == ["current"]
    window._poll()
    assert split_lines(window.log) == []


# --- copy and paste ---


def copied(window, value):
    window.root.clipboard_clear()
    window.root.clipboard_append(value)


def labels(menu, state):
    places = range(menu.index("end") + 1)
    return [menu.entrycget(i, "label") for i in places if menu.entrycget(i, "state") == state]


@pytest.mark.parametrize("value", ["  abc-1  ", "\u202babc-1\u202c", "\r\nabc-1\r\nmore", "abc-1\u200f"])
def test_pasted_password_has_nothing_invisible_in_it(window, value):
    copied(window, value)
    window.open_setup()
    box = dialog(window)
    password = [c for c in walk(box) if isinstance(c, tk.Entry)][-1]
    password.insert(0, "old")
    press(box, "edit_paste")
    assert password.get() == "abc-1"


def test_paste_button_without_anything_copied(window, monkeypatch):
    monkeypatch.setattr(editing, "clipboard", lambda widget: "")
    window.open_setup()
    box = dialog(window)
    press(box, "edit_paste")
    assert i18n.text("ui_nothing_to_paste") in paragraphs(box)


def test_right_click_menu(window):
    copied(window, "12")
    entry = tk.Entry(window.root)
    entry.insert(0, "ab")
    entry.pack()
    window.root.deiconify()
    window.root.update()
    menu = editing.menu_for(entry, i18n.text, {})
    assert labels(menu, "disabled") == [i18n.text("edit_cut"), i18n.text("edit_copy")]
    menu.invoke(0)
    assert entry.get() == "ab12"
    entry.select_range(0, "end")
    entry.configure(show="•")
    assert i18n.text("edit_copy") in labels(editing.menu_for(entry, i18n.text, {}), "disabled")
    entry.configure(show="")
    editing.menu_for(entry, i18n.text, {}).invoke(1)
    assert entry.get() == "" and window.root.clipboard_get() == "ab12"
    assert len(labels(editing.menu_for(window.log, i18n.text, {}), "normal")) == 1


def test_only_the_known_keys_do_something(window, monkeypatch):
    monkeypatch.setattr(editing.sys, "platform", "win32")
    bound = {}
    monkeypatch.setattr(window.root, "bind_class", lambda kind, *rest: bound.setdefault(*rest))
    editing.install(window.root, i18n.text, dict)

    class Field:
        events = []
        event_generate = events.append

    def press_key(code, state=0x4):
        event = type("Event", (), {"keycode": code, "state": state, "widget": Field})
        bound["<Control-KeyPress>"](event)

    for key in "VCXA":
        press_key(ord(key))
    assert Field.events == ["<<Paste>>", "<<Copy>>", "<<Cut>>", "<<SelectAll>>"]
    press_key(ord("B"))
    press_key(ord("V"), 0x4 | editing.ALT)  # AltGr types a character
    assert len(Field.events) == 4


@pytest.mark.skipif(sys.platform != "win32", reason="the numbers of the keys are Windows' own")
def test_keys_work_with_an_arabic_keyboard(window):
    import ctypes

    user = ctypes.windll.user32
    user.ActivateKeyboardLayout.restype = ctypes.c_void_p
    user.ActivateKeyboardLayout.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    installed = (ctypes.c_void_p * user.GetKeyboardLayoutList(0, None))()
    user.GetKeyboardLayoutList(len(installed), installed)
    # Only one that is there already: loading another would add it to the user's own list.
    arabic = next((k for k in installed if (k or 0) & 0x3FF == 0x01), None)
    if not arabic:
        pytest.skip("no Arabic keyboard is installed")
    before = user.ActivateKeyboardLayout(arabic, 0)
    entry = tk.Entry(window.root)
    entry.pack()
    window.root.deiconify()
    entry.focus_force()
    window.root.update()
    seen = []
    entry.bind("<Control-KeyPress>", lambda e: seen.append(e.keysym))

    def press_with_ctrl(key):
        pressed = (ctypes.c_ubyte * 256)()
        pressed[0x11] = 0x80
        user.SetKeyboardState(pressed)
        user.PostMessageW(entry.winfo_id(), 0x100, key, 1)
        for _ in range(20):
            window.root.update()
            time.sleep(0.005)
        user.SetKeyboardState((ctypes.c_ubyte * 256)())

    try:
        copied(window, "word")
        press_with_ctrl(ord("V"))
        if not seen:
            pytest.skip("this machine does not deliver keys to the test window")
        assert entry.get() == "word"
        press_with_ctrl(ord("A"))
        press_with_ctrl(ord("X"))
        assert entry.get() == ""
        press_with_ctrl(ord("V"))
        press_with_ctrl(ord("V"))
        assert entry.get() == "wordword"
    finally:
        user.ActivateKeyboardLayout(before, 0)
    assert seen[0].lower() != "v", "the keyboard was not Arabic, so nothing was proven"


# --- what is linked, what the watcher does, and the icon ---


def test_saved_password_is_obvious(linked, window):
    assert window.linked["text"] == "✓" and window.model["fg"] == gui.COLORS["good"]
    assert window.buttons["ui_setup"]["text"] == gui.text("ui_relink")
    window.open_setup()
    box = dialog(window)
    entries = [c.get() for c in walk(box) if isinstance(c, tk.Entry)]
    assert entries == [linked.host, linked.user, ""]
    assert i18n.text("ui_relink_note") in paragraphs(box)
    credentials.forget()
    window._show_idle()
    assert window.linked["text"] == ""
    assert window.buttons["ui_setup"]["text"] == gui.text("ui_setup")


def test_window_says_whether_the_watcher_interrupts_the_internet(window):
    def said(**changes):
        window.settings = config.update(changes)
        window._show_idle()
        return one_line(window.about_watcher)

    safe = i18n.text("ui_watcher_safe")
    assert safe in said()
    assert safe not in said(rotate_minutes=45) and "45" in said()
    assert safe not in said(rotate_minutes=0, change_on_start=True)
    assert i18n.text("ui_watcher_looks", seconds=0) in said(change_on_start=False, heal=False)


@pytest.mark.parametrize("running", [True, False])
@pytest.mark.parametrize("auto", [True, False])
def test_running_now_and_starting_with_windows_are_told_apart(window, monkeypatch, running, auto):
    monkeypatch.setattr(watcher, "is_running", lambda: running)
    monkeypatch.setattr(autostart, "state", lambda: autostart.ON if auto else autostart.OFF)
    window._rebuild()
    key = f"ui_watcher_{'running' if running else 'stopped'}_{'auto' if auto else 'manual'}"
    assert one_line(window.watcher_now) == i18n.text(key)
    assert window.watching["text"] == gui.text("ui_running" if running else "ui_stopped")


def test_every_watcher_setting_is_explained(window):
    names = [n for n, f in config.FIELDS.items() if f.metadata["group"] == "watcher"]
    window.open_settings()
    shown = paragraphs(dialog(window))
    assert all(i18n.text("hint_" + name) in shown for name in names)


def test_check_shows_the_active_connection_first(fake, linked, window):
    closed = {"ConnectionType": "PPP_Routed", "ConnectionStatus": "PendingDisconnect", "IPv4Addr": ""}
    fake.extra_wans = [{"ID": f"x{i}", "Name": f"SPARE_{i}", **closed} for i in range(5)]
    before = len(window.log_lines)
    window.check()
    window.settle()
    lines = [line for line, *_ in window.log_lines[before:]]
    assert i18n.text("health_good", ip=fake.ip) in lines.pop(0)
    assert "INTERNET_TR069_R_PTM2" in lines[0] and window.log_lines[before][1] == "good"
    assert i18n.text("connections_hidden", count=5) in lines[1]
    assert not any("SPARE" in line or "PendingDisconnect" in line for line in lines)


def test_icon_button_disappears_once_the_icon_exists(window, monkeypatch):
    made = []
    monkeypatch.setattr(shortcuts, "create", lambda: made.append(1))
    assert window.shortcut.winfo_manager()
    window.shortcut.invoke()
    window.settle()
    assert made and not window.shortcut.winfo_manager()


# --- a quick look, the pause between attempts, reports and the history file ---


def test_the_quick_check_works_before_linking(window, monkeypatch):
    assert state(window, "ui_check") == "normal"
    monkeypatch.setattr(network, "gateway", lambda: None)
    monkeypatch.setattr(routers.HuaweiHG630, "default_host", "127.0.0.1:9")
    window.check()
    window.settle()
    assert i18n.text("health_nothing") in window.log_lines[-1][0]


def test_the_quick_check_tells_where_the_router_went(fake, linked, window, monkeypatch):
    monkeypatch.setattr(credentials, "load", lambda: credentials.Credentials(
        linked.model, "127.0.0.1:9", USER, PASSWORD, linked.fingerprint))  # fmt: skip
    monkeypatch.setattr(network, "gateway", lambda: "192.168.8.1")
    window.check()
    window.settle()
    assert i18n.text("health_no_router", ip=fake.ip, host="127.0.0.1:9") in window.log_lines[-2][0]
    assert "192.168.8.1" in window.log_lines[-1][0]


def test_the_pause_between_attempts_is_counted_down(fake, linked, window, pace, monkeypatch):
    shown = []
    real = window._count_down
    monkeypatch.setattr(window, "_count_down", lambda s: (real(s), shown.append(window.result["text"])))
    fake.next_ips = [fake.ip, NEW]
    window.change()
    window.settle()
    assert window.new_ip["text"] == NEW
    assert shown[0] == gui.text("ui_next_try", time="0:30") and gui.text("ui_next_try", time="0:01") in shown
    assert shown[-1] == gui.text("ui_working")


def open_link(window, monkeypatch, host, asked, agree=True):
    """Fill in the dialog for the login and press its button."""
    monkeypatch.setattr(window, "_ask", lambda key, *a, **k: asked.append((key, k)) or agree)
    window.open_setup()
    box = dialog(window)
    fields = [c for c in walk(box) if isinstance(c, tk.Entry)]
    fields[0].delete(0, "end")
    fields[0].insert(0, host)
    next(f for f in fields if f["show"]).insert(0, PASSWORD)
    press(box, "ui_setup")
    window.settle()


def test_an_unusual_router_address_is_confirmed_first(fake, window, monkeypatch):
    asked = []
    open_link(window, monkeypatch, fake.host, asked, agree=False)
    assert [key for key, _ in asked] == ["ask_host"] and asked[0][1]["host"] == fake.host
    assert fake.log == [] and not credentials.exist()
    open_link(window, monkeypatch, fake.host, asked)
    assert credentials.load().host == fake.host


def test_the_gateway_is_offered_when_the_usual_address_is_silent(fake, window, monkeypatch):
    asked = []
    monkeypatch.setattr(routers.HuaweiHG630, "default_host", "127.0.0.1:9")
    monkeypatch.setattr(network, "gateway", lambda: fake.host)
    open_link(window, monkeypatch, "127.0.0.1:9", asked, agree=False)
    assert [key for key, _ in asked] == ["ask_gateway"] and fake.log == []
    asked.clear()
    open_link(window, monkeypatch, "127.0.0.1:9", asked)
    assert credentials.load().host == fake.host and len(asked) == 1


def test_a_wrong_password_never_leads_to_another_address(fake, window, monkeypatch):
    asked = []
    monkeypatch.setattr(routers.HuaweiHG630, "default_host", fake.host)
    monkeypatch.setattr(network, "gateway", lambda: "192.168.8.1")
    monkeypatch.setattr(sys.modules[__name__], "PASSWORD", "wrong")
    open_link(window, monkeypatch, fake.host, asked)
    assert asked == [] and fake.failures == 1


@pytest.mark.parametrize("language", i18n.languages())
def test_a_report_holds_nothing_private(fake, linked, window, monkeypatch, language):
    opened = []
    monkeypatch.setattr(gui.webbrowser, "open", opened.append)
    window.speak(language)
    window.settle()
    fake.next_ips = [NEW]
    window.change()
    window.settle()
    window.write(f"mac 00:00:5E:00:53:07 {PASSWORD}")
    window.report_problem()
    box = dialog(window)
    shown = next(c for c in walk(box) if isinstance(c, tk.Text)).get("1.0", "end")
    press(box, "ui_copy_text")
    copied = window.root.clipboard_get()
    press(box, "ui_open_github")
    assert opened[0].startswith("https://github.com/wewe00220033/we-ip-changer/issues/new?title=")
    for private in (NEW, "5.6.7.8", PASSWORD, "00:00:5E"):
        assert private not in shown + copied and private not in urllib.parse.unquote(opened[0])
    assert __version__ in copied and "[IP-1]" in copied and "[IP-2]" in copied


def test_the_history_by_period_and_as_a_file(window, monkeypatch, tmp_path):
    old = {"time": "2020-01-01 10:00:00", "event": history.CHANGED, "before": "5.6.7.1", "after": NEW}
    history.add(history.UNCHANGED, "5.6.7.9", "5.6.7.9", 1000, tries=("same", "cgnat"))
    file = history._path()
    file.write_text(json.dumps(old) + "\n" + file.read_text())
    window.show_history()
    box = dialog(window)
    lines = next(c for c in walk(box) if isinstance(c, tk.Text))
    assert "5.6.7.1" in lines.get("1.0", "end") and "5.6.7.9" in lines.get("1.0", "end")
    menu = next(c for c in walk(box) if isinstance(c, tk.OptionMenu))["menu"]
    window.root.nametowidget(menu).invoke(gui.PERIODS.index(7))
    shown = lines.get("1.0", "end")
    assert "5.6.7.1" not in shown and "5.6.7.9" in shown
    assert i18n.text("try_cgnat") in shown and "2" in shown
    target = tmp_path / "out.csv"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **k: "")
    press(box, "ui_save_csv")
    assert not target.exists() and box.winfo_exists()
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **k: str(target))
    press(box, "ui_save_csv")
    rows = list(csv.reader(io.StringIO(target.read_text(encoding="utf-8-sig"))))
    assert rows[0] == list(history.CSV_COLUMNS) and len(rows) == 2
    assert rows[1][2:] == ["5.6.7.9", "5.6.7.9", "2", "cgnat", "same cgnat"]


def test_new_devices_are_counted_on_the_button(linked, window):
    household.meet(["AA", "BB"])
    window._show_idle()
    assert window.buttons["ui_devices"]["text"] == gui.text("ui_devices")
    household.meet(["AA", "BB", "CC"])
    window._show_idle()
    assert window.buttons["ui_devices"]["text"] == gui.text("ui_devices_new", count=1)


def test_a_long_arabic_line_is_divided_before_tk_does_it(window):
    long = " ".join(f"كلمة{n}" for n in range(60))
    window.write(long)
    drawn = window.log.get("1.0", "end").splitlines()
    pieces = [line for line in drawn if "كلمة" in line]
    assert len(pieces) > 1 and all(len(p) <= gui.LINE_CHARACTERS for p in pieces)
    assert all(p[0] == gui.RTL_START and p[-1] == gui.RTL_END for p in pieces)
    assert " ".join(p.strip(gui.RTL_START + gui.RTL_END) for p in pieces).endswith(long)
    assert long in window._steps()[-1], "copied in one piece"


@pytest.mark.skipif(sys.platform != "win32", reason="icons of Windows")
def test_all_windows_share_one_icon(window):
    """Tk 8.6 never frees the icon of a single window, and Windows allows 10000 such things."""
    import ctypes

    windows = ctypes.windll
    windows.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(windows.kernel32.GetCurrentProcess())
    windows.user32.SendMessageW.restype = windows.user32.GetClassLongPtrW.restype = ctypes.c_void_p

    def icon(box):
        box.update()
        frame = ctypes.c_void_p(int(box.wm_frame(), 16))
        own = windows.user32.SendMessageW(frame, 0x7F, 0, None)  # WM_GETICON, small
        return own or windows.user32.GetClassLongPtrW(frame, -34)  # GCLP_HICONSM, of all windows

    def dialog():
        box, _ = window._dialog("ui_settings")
        found = icon(box)
        box.destroy()
        window.root.update()
        return found

    window.root.deiconify()  # the dialogs of a hidden window have no frame
    window.root.update()
    feather = dialog()
    REAL_ICON(window.root)
    assert dialog() not in (feather, None)
    before = windows.user32.GetGuiResources(process, 0)
    for _ in range(10):
        dialog()
    assert windows.user32.GetGuiResources(process, 0) < before + 20
