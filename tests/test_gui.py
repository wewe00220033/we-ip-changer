import time
import tkinter as tk

import pytest
from fake_router import PASSWORD, USER

from we_ip_changer import autostart, config, gui, i18n, network, phone, routers
from we_ip_changer.service import Service

NEW = "9.8.7.6"


@pytest.fixture
def window(monkeypatch, pace):
    monkeypatch.setattr(gui, "Service", lambda emit, real: setattr(pace, "cancel", real.cancel)
                        or Service(emit, pace))  # fmt: skip
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(autostart, "state", lambda: autostart.OFF)
    root = gui.new_root()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda kind, e, trace: errors.append(e)
    w = gui.Window(root)
    w.settle = lambda: settle(w)
    w.settle()
    yield w
    assert errors == []
    if w.worker:
        w.worker.join(10)
    w.close()


def settle(w):
    deadline = time.time() + 15
    while w.worker or not w.inbox.empty():
        assert time.time() < deadline, "the window is stuck"
        w.root.update()
        time.sleep(0.01)
    w.root.update()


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


@pytest.mark.parametrize("language", i18n.languages())
def test_nothing_is_cut_off_in_the_smallest_window(window, language):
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
        return " ".join(c["text"] for c in walk(box) if isinstance(c, tk.Label) and placed(c))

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
