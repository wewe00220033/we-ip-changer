"""The program must not depend on one computer, one system or one router model."""

import json
import os
import subprocess
import sys
import time

import pytest

from we_ip_changer import autostart, credentials, doctor, network, paths, routers, vault, watcher
from we_ip_changer.errors import AppError
from we_ip_changer.routers.huawei_hg630 import HuaweiHG630
from we_ip_changer.service import Service

LOGIN = credentials.Credentials("m", "h", "admin", "pass-word-1", "f")


@pytest.fixture
def other_system(monkeypatch):
    """Pretend to be a system that has no DPAPI."""
    monkeypatch.setattr(vault.sys, "platform", "linux")


def test_login_can_be_saved_without_windows(home, other_system):
    credentials.save(LOGIN)
    assert credentials.load() == LOGIN
    assert not vault.encrypts()


def test_a_file_from_another_system_is_refused(home, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(vault.sys, "platform", "linux")
        credentials.save(LOGIN)
    if sys.platform == "win32":
        with pytest.raises(AppError):
            credentials.load()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such permissions")
def test_only_the_owner_can_read_saved_files(home):
    credentials.save(LOGIN)
    assert credentials.path().stat().st_mode & 0o777 == 0o600


def test_setup_says_how_the_password_was_saved(fake, emitted, pace, other_system):
    from fake_router import PASSWORD, USER

    Service(emitted, pace).setup(fake.host, USER, PASSWORD)
    assert emitted.keys == ["setup_done_plain"]


@pytest.mark.parametrize("host, home_address", [
    ("192.168.1.1", True), ("10.0.0.138:8080", True), ("127.0.0.1", True), ("8.8.8.8", False),
    ("example.com", False), ("", False), ("192.168.1.1.evil.com", False), ("100.64.0.1", False),
])  # fmt: skip
def test_home_addresses(host, home_address):
    assert network.is_home(host) is home_address


def test_gateway_is_a_home_address_or_nothing(monkeypatch):
    found = network.gateway()
    assert found is None or network.is_home(found)
    monkeypatch.setattr(network, "_system_gateway", lambda: "8.8.8.8")  # a VPN, for example
    assert network.gateway() is None
    monkeypatch.setattr(network, "_system_gateway", lambda: 1 / 0)
    assert network.gateway() is None


def test_linux_routing_table():
    table = ("Iface\tDestination\tGateway\tFlags\nwlan0\t0001A8C0\t00000000\t0001\n"
             "wlan0\t00000000\t0101A8C0\t0003\n")  # fmt: skip
    assert network.parse_linux_routes(table) == "192.168.1.1"
    assert network.parse_linux_routes("") is None


def test_router_address_is_found_instead_of_assumed(monkeypatch):
    monkeypatch.setattr(network, "gateway", lambda: "192.168.100.1")
    assert routers.address(HuaweiHG630) == "192.168.100.1"
    monkeypatch.setattr(network, "gateway", lambda: None)
    assert routers.address(HuaweiHG630) == HuaweiHG630.default_host


def test_autostart_elsewhere_is_reported_not_broken(monkeypatch, emitted, pace):
    monkeypatch.setattr(autostart.sys, "platform", "linux")
    assert autostart.state() == autostart.UNSUPPORTED
    with pytest.raises(AppError):
        autostart.enable()
    result = doctor._autostart(Service(emitted, pace))
    assert result[0] == doctor.OK


def test_watcher_starts_in_the_background_on_this_system(home):
    assert autostart.start_now()
    try:
        deadline = time.time() + 15
        while not watcher.is_running() and time.time() < deadline:
            time.sleep(0.1)
        assert watcher.is_running()
    finally:
        watcher.request_stop()
        assert watcher.finish_stopping(15)


def test_command_line_works_without_tkinter(home):
    """Phones and servers have no tkinter; only the window may need it."""
    code = ("import sys; sys.modules['tkinter'] = None\n"
            "from we_ip_changer.cli import main; sys.exit(main(['config', '--json']))")  # fmt: skip
    env = os.environ | {"PYTHONPATH": str(paths.checkout_root() / "src")}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["attempts"] == 3
