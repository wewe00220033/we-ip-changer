import time
import tkinter as tk

import pytest
from fake_router import PASSWORD, USER

from we_ip_changer import autostart, config, gui, i18n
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
    assert any(color == "bad" for _, color in window.log_lines)
