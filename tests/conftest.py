import gc
import sys
from datetime import datetime

import pytest
from fake_router import PASSWORD, USER, FakeRouter

from we_ip_changer import cli, credentials, i18n, network, publicip, updates
from we_ip_changer.errors import Cancelled
from we_ip_changer.pace import Pace
from we_ip_changer.routers import DEFAULT
from we_ip_changer.routers.huawei_hg630 import HuaweiHG630
from we_ip_changer.service import Service


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Every test gets its own data folder; the real one is never touched."""
    monkeypatch.setenv("WE_IP_HOME", str(tmp_path / "home"))
    i18n.set_language("en")
    return tmp_path / "home"


@pytest.fixture(autouse=True)
def no_old_windows():
    """What is left of closed windows is freed here. In the thread of a pretend router each of
    their pictures would take a second, and the router would seem to be gone."""
    if "tkinter" in sys.modules:
        gc.collect()


@pytest.fixture(autouse=True)
def no_icon(monkeypatch):
    """Tk 8.6 keeps the icon of every closed program, and here hundreds are closed in one process."""
    if "tkinter" in sys.modules:
        from we_ip_changer import gui

        monkeypatch.setattr(gui, "_icon", lambda root: None)


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """A test that forgets to fake the public IP must not reach real services."""
    def unreachable(*_):
        raise OSError("no internet in the tests")

    monkeypatch.setattr(updates, "fetch", unreachable)
    monkeypatch.setattr(publicip, "fetch", lambda *a: None)
    monkeypatch.setattr(publicip.lookup, "__defaults__", (lambda *a: None,))


@pytest.fixture
def fake():
    router = FakeRouter()
    yield router
    router.close()


MONDAY_EVENING = datetime(2026, 3, 2, 20, 0)


class FakePace(Pace):
    """Time that costs nothing. `at` runs something once the clock passes a moment."""

    def __init__(self):
        super().__init__()
        self.time, self.events = 0.0, []

    def now(self):
        return self.time

    def clock(self):
        return MONDAY_EVENING.timestamp() + self.time

    def at(self, moment, action):
        self.events.append((moment, action))

    def sleep(self, seconds):
        self.sleep_through(seconds)
        if self.cancel.is_set():
            raise Cancelled

    def sleep_through(self, seconds):
        self.time += seconds
        due = [e for e in self.events if e[0] <= self.time]
        self.events = [e for e in self.events if e[0] > self.time]
        for _, action in due:
            action()


@pytest.fixture
def pace():
    return FakePace()


@pytest.fixture
def linked(fake, monkeypatch, pace):
    """The program set up with the fake router; the public IP is whatever that router holds."""
    probe = HuaweiHG630(fake.host)
    probe.probe()
    login = credentials.Credentials(DEFAULT, fake.host, USER, PASSWORD, probe.fingerprint)
    credentials.save(login)
    fake.log.clear()
    fake.now = lambda: datetime.fromtimestamp(pace.clock()) + fake.clock_error
    monkeypatch.setattr(publicip, "lookup", lambda *a: publicip.PublicIP(fake.ip))
    monkeypatch.setattr(network, "own_macs", frozenset)  # not those of the real computer
    monkeypatch.setattr(network, "own_traffic", dict)
    monkeypatch.setattr(cli, "Service", lambda emit: Service(emit, pace))
    return login


@pytest.fixture
def emitted():
    """A recorder to pass as `emit`; `.keys` lists what was reported."""

    class Recorder:
        def __init__(self):
            self.keys = []

        def __call__(self, key, **params):
            i18n.text(key, **params)  # must be displayable
            self.keys.append(key)

    return Recorder()
