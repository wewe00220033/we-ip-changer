import subprocess
import sys

import pytest

from we_ip_changer import autostart, config, doctor, history, locks, paths, publicip, watcher
from we_ip_changer.errors import AppError
from we_ip_changer.service import Outcome, Service

UP, OTHER = "41.1.1.1", "41.2.2.2"


class StubService:
    """Counts what the watcher asks for. `ip=None` means no internet."""

    def __init__(self, pace):
        self.pace, self.ip = pace, UP
        self.emit = lambda key, **params: None
        self.heals = self.changes = 0
        self.problem = None

    def public_ip(self, settings, sources=None):
        return publicip.PublicIP(self.ip)

    def session(self, settings):
        raise AppError("router_unreachable")

    def _act(self):
        if self.problem:
            raise self.problem

    def heal(self):
        self.heals += 1
        self._act()

    def change(self):
        self.changes += 1
        self._act()
        return Outcome(True, self.ip, OTHER, 1, "result_changed")


@pytest.fixture
def stub(pace):
    return StubService(pace)


@pytest.fixture
def watch(stub, emitted, pace):
    def start(minutes):
        pace.at(pace.time + minutes * 60, pace.cancel.set)
        watcher.Watcher(stub, emitted).run()

    return start


def test_records_only_real_changes(stub, watch, pace):
    pace.at(600, lambda: setattr(stub, "ip", OTHER))
    watch(30)
    assert [(e["before"], e["after"]) for e in history.read()] == [(None, UP), (UP, OTHER)]
    assert stub.heals == stub.changes == 0


def test_a_change_made_elsewhere_is_not_reported_twice(stub, watch, pace, emitted):
    def changed_from_the_window():
        history.add(history.CHANGED, UP, OTHER, 100)
        stub.ip = OTHER

    pace.at(600, changed_from_the_window)
    watch(30)
    assert [e["event"] for e in history.read()] == [history.SEEN, history.CHANGED]
    assert "watch_ip_changed" not in emitted.keys


def test_heals_after_several_failures_and_then_waits(stub, watch):
    stub.ip = None
    config.update({"watch_seconds": 60, "heal_after": 3, "heal_cooldown_minutes": 10})
    watch(2.5)
    assert stub.heals == 0
    stub.pace.cancel.clear()
    watch(25)
    assert stub.heals == 3


def test_heal_can_be_turned_off_while_running(stub, watch, pace):
    stub.ip = None
    pace.at(60, lambda: config.update({"heal": False}))
    watch(60)
    assert stub.heals == 0


@pytest.mark.parametrize("problem", [AppError("router_busy"), RuntimeError("bug"), OSError("disk")])
def test_no_problem_ends_the_watcher(stub, watch, emitted, problem):
    stub.problem = problem
    config.update({"rotate_minutes": 30})
    watch(100)
    assert stub.changes == 3
    assert emitted.keys.count("watch_problem") == 3
    assert emitted.keys[-1] == "watch_stopped"


def test_damaged_settings_keep_the_last_good_ones(stub, watch, pace, home, emitted):
    config.update({"rotate_minutes": 30})
    pace.at(600, lambda: (home / "settings.json").write_text("{"))
    watch(65)
    assert stub.changes == 2
    assert "watch_problem" in emitted.keys


def test_change_on_start_happens_once(stub, watch):
    config.update({"change_on_start": True})
    watch(60)
    assert stub.changes == 1


def test_no_change_is_scheduled_by_default(stub, watch):
    watch(60 * 24)
    assert stub.changes == 0


def test_stop_request_and_single_instance(stub, emitted, pace):
    assert not watcher.request_stop()
    seen = []

    def inside():
        with pytest.raises(AppError) as e:
            watcher.Watcher(stub, emitted).run()
        seen.append(e.value.code)
        seen.append(watcher.request_stop())

    pace.at(300, inside)
    watcher.Watcher(stub, emitted).run()
    assert seen == ["watcher_busy", True]
    assert not watcher.is_running()
    assert not (paths.data_dir() / "watcher.stop").exists()


def test_finish_stopping_withdraws_a_request_that_is_not_obeyed():
    assert watcher.finish_stopping()
    with locks.hold(locks.WATCHER):
        watcher.request_stop()
        assert not watcher.finish_stopping(0.3)
        assert not (paths.data_dir() / "watcher.stop").exists()


# --- autostart, against a registry that lives in memory ---


@pytest.fixture
def registry(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows only")
    import winreg

    base = r"Software\we-ip-changer-tests"
    monkeypatch.setattr(autostart, "RUN", base + r"\Run")
    monkeypatch.setattr(autostart, "APPROVED", base + r"\Approved")
    started = []
    monkeypatch.setattr(autostart, "start_now", lambda: started.append(1))
    yield started
    for key in (r"\Run", r"\Approved", ""):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, base + key)
        except FileNotFoundError:
            pass


def test_autostart_states(registry):
    import winreg

    assert autostart.state() == autostart.OFF
    autostart.disable()  # harmless when it was never on
    autostart.enable()
    assert autostart.state() == autostart.ON and registry == [1]
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, autostart.APPROVED) as key:
        winreg.SetValueEx(key, paths.APP, 0, winreg.REG_BINARY, b"\x03" + b"\0" * 11)
    assert autostart.state() == autostart.BLOCKED
    autostart.enable()
    assert autostart.state() == autostart.ON
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, autostart.RUN) as key:
        winreg.SetValueEx(key, paths.APP, 0, winreg.REG_SZ, "pythonw old-place")
    assert autostart.state() == autostart.STALE
    autostart.disable()
    assert autostart.state() == autostart.OFF


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_registered_command_really_runs_without_a_console(home):
    """Runs the exact background command, then stops it the way the program does."""
    child = subprocess.Popen(autostart.command(), stdin=None)
    try:
        for _ in range(100):
            if watcher.is_running():
                break
            assert child.poll() is None
            __import__("time").sleep(0.1)
        assert watcher.request_stop()
        assert child.wait(15) == 0
    finally:
        child.kill()
    assert "watcher stopped" in (home / "watcher.log").read_text(encoding="utf-8")


# --- doctor ---


def test_doctor_reports_every_check_even_when_some_break(monkeypatch, linked, emitted, pace):
    from we_ip_changer.service import Service

    def broken(service):
        raise RuntimeError("bug")

    monkeypatch.setattr(doctor, "CHECKS", (*doctor.CHECKS, broken))
    results = list(doctor.run(Service(emitted, pace)))
    assert len(results) == len(doctor.CHECKS)
    assert results[-1][:2] == (doctor.FAIL, "unexpected")
    assert [r[1] for r in results[:4]] == [
        "check_folder_ok", "check_settings_ok", "check_login_ok", "check_router_ok",
    ]  # fmt: skip


def test_a_stop_request_ends_the_pause_between_attempts(fake, linked, pace, emitted):
    """The pause takes minutes; an update waits only seconds for the watcher to finish."""
    service = Service(emitted, pace)
    watcher.Watcher(service, emitted)
    pace.at(20, lambda: paths.write_atomic(watcher._stop_file(), b""))
    outcome = service.change()
    assert outcome.tries == ("same",) and pace.time < 30
