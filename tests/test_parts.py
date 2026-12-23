import json
import os
import subprocess
import sys

import pytest

from we_ip_changer import config, credentials, history, locks, paths, publicip
from we_ip_changer.errors import AppError
from we_ip_changer.wan import Connection, address_kind, clean_ipv4, pick


def wan(name, **kw):
    defaults = {"id": name, "is_ppp": True, "carries_internet": True, "status": "Connected",
                "connected": True, "ipv4": "41.1.1.1"}  # fmt: skip
    return Connection(**{"name": name, **defaults, **kw})


# --- wan ---


@pytest.mark.parametrize("ip, kind", [
    ("100.68.69.248", "cgnat"), ("100.63.0.1", "public"), ("100.128.0.1", "public"),
    ("192.168.1.2", "private"), ("5.6.7.8", "public"), ("", "none"),
])  # fmt: skip
def test_address_kind(ip, kind):
    assert address_kind(ip) == kind


@pytest.mark.parametrize("raw", [None, "", "0.0.0.0", "41.1.1", "2606::1", "x"])
def test_clean_ipv4_rejects(raw):
    assert clean_ipv4(raw) == ""


def test_pick():
    a, b = wan("a"), wan("b", default=True)
    down = wan("c", connected=False, ipv4="")
    voip = wan("v", carries_internet=False)
    assert pick([a, down, voip]) is a
    assert pick([a, b]) is b
    assert pick([a, b], "a") is a
    assert pick([down], online=False) is down
    assert pick([down, a], online=False) is a
    assert pick([wan("x", connected=False, link_up=False), down], online=False) is down


@pytest.mark.parametrize("conns, name, code", [
    ([wan("a"), wan("b")], None, "wan_several"),
    ([wan("c", ipv4="")], None, "wan_none"),
    ([wan("a")], "zzz", "wan_unknown"),
    ([wan("a", is_ppp=False)], "a", "wan_not_pppoe"),
])  # fmt: skip
def test_pick_refuses_to_guess(conns, name, code):
    with pytest.raises(AppError) as e:
        pick(conns, name)
    assert e.value.code == code


# --- public IP ---


@pytest.mark.parametrize("bodies, ip, warp, online", [
    (["1.1.1.1\n", "1.1.1.1", None], "1.1.1.1", False, True),
    (["1.1.1.1", "2.2.2.2", None], None, False, True),
    (["1.1.1.1", "<html>", "ip=1.1.1.1\nwarp=off\n"], "1.1.1.1", False, True),
    (["1.1.1.1", "2606::1", "ip=1.1.1.1\nwarp=on\n"], "1.1.1.1", True, True),
    ([None] * 3, None, False, False),
])  # fmt: skip
def test_two_sources_must_agree(bodies, ip, warp, online):
    table = dict(zip("abc", bodies, strict=True))
    found = publicip.lookup(tuple("abc"), 2, 1, lambda url, timeout: table[url])
    assert (found.ip, found.warp, found.online) == (ip, warp, online)


# --- settings ---


@pytest.mark.parametrize("name, value, expected", [
    ("attempts", "5", 5), ("heal", "off", False), ("heal", True, True), ("method", "redial", "redial"),
    ("ip_sources", "https://a.example, https://b.example", ("https://a.example", "https://b.example")),
])  # fmt: skip
def test_setting_round_trip(name, value, expected):
    config.update({name: value})
    assert getattr(config.load(), name) == expected


@pytest.mark.parametrize("name, value", [
    ("attempts", "0"), ("attempts", "abc"), ("attempts", True), ("heal", "maybe"), ("method", "magic"),
    ("ip_sources", "http://a"), ("ip_sources", ""), ("ip_sources", 5), ("ip_votes", 1), ("nope", 1),
    ("ip_sources", "https://only.one"), ("window_language", "xx"),
])  # fmt: skip
def test_bad_settings_are_refused_and_not_saved(name, value):
    with pytest.raises(AppError):
        config.update({name: value})
    assert config.load() == config.Settings()


def test_only_changes_are_stored_and_unknown_ones_are_ignored(home):
    config.update({"attempts": 5, "heal": True})
    file = home / "settings.json"
    assert json.loads(file.read_text()) == {"attempts": 5}
    file.write_text('{"attempts": 5, "from_the_future": 1}')
    assert config.load().attempts == 5


@pytest.mark.parametrize("content", ["{", "[]", "", "\xff"])
def test_damaged_settings_are_reported_and_can_be_reset(home, content):
    home.mkdir()
    (home / "settings.json").write_bytes(content.encode("latin-1"))
    with pytest.raises(AppError):
        config.load()
    assert config.reset() == config.load()


# --- files ---


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is part of Windows")
def test_password_is_encrypted_and_hidden(home):
    login = credentials.Credentials("m", "h", "admin", "pässword-1", "f")
    credentials.save(login)
    raw = credentials.path().read_bytes()
    assert "pässword-1".encode() not in raw and b"admin" not in raw
    assert credentials.load() == login
    assert "pässword-1" not in repr(login)


def test_failed_encryption_saves_nothing(home, monkeypatch):
    def broken(*_):
        raise AppError("encryption_failed", number=5)

    monkeypatch.setattr(credentials, "_dpapi", broken)
    with pytest.raises(AppError):
        credentials.save(credentials.Credentials("m", "h", "u", "p", "f"))
    assert not home.exists()


@pytest.mark.parametrize("raw", [b"", b"DPAPI1:garbage", b"plain"])
def test_damaged_login_file_is_reported(home, raw):
    home.mkdir()
    credentials.path().write_bytes(raw)
    with pytest.raises(AppError) as e:
        credentials.load()
    assert e.value.code == "credentials_unreadable"


def test_history_survives_damage_and_stays_small(home):
    for i in range(30):
        history.add(history.CHANGED, "1.1.1.1", f"2.2.2.{i}", limit=10)
    with open(home / "history.jsonl", "a") as f:
        f.write('{"half a li\n[]\n{"time": 1}\n')
    events = history.read()
    assert 10 <= len(events) <= 12
    assert history.last_ip() == "2.2.2.29"
    assert history.read(3) == events[-3:]


def test_interrupted_write_keeps_the_old_file(home, monkeypatch):
    target = home / "x"
    paths.write_atomic(target, b"old")
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError("power cut")))
    with pytest.raises(OSError):
        paths.write_atomic(target, b"new")
    assert target.read_bytes() == b"old"
    assert list(home.iterdir()) == [target]


def test_lock_blocks_other_processes_and_ends_with_them(home):
    code = ("import sys; from we_ip_changer import locks\n"
            "with locks.hold('router'): print('held', flush=True); sys.stdin.read()")  # fmt: skip
    env = os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)}
    child = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, env=env)  # fmt: skip
    try:
        assert child.stdout.readline().strip() == b"held"
        with pytest.raises(AppError) as e, locks.hold(locks.ROUTER):
            pass
        assert e.value.code == "router_busy"
    finally:
        child.kill()
        child.communicate()
    assert not locks.is_held(locks.ROUTER)


# --- where data is kept ---


def test_data_folder_choice(monkeypatch, tmp_path):
    monkeypatch.delenv("WE_IP_HOME")
    assert paths.data_dir() == paths.checkout_root() / "data"
    monkeypatch.setattr(paths, "_ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "local"))
    assert paths.data_dir() == tmp_path / "local" / "we-ip-changer"
    assert paths.background_command("watch")[1:] == ["-m", "we_ip_changer", "watch"]
