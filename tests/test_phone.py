"""The page for phones: it works, and nobody else can use it."""

import http.client
import json
import re
import socket
import time

import pytest
from fake_router import PASSWORD

from we_ip_changer import cli, config, history, household, i18n, network, phone, plans, prayer_plans, prayers, watcher
from we_ip_changer.service import Service

NEW = "9.8.7.6"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Phone:
    """A browser on a phone, as far as the server can tell."""

    def __init__(self, port):
        self.port, self.cookie = port, None

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        if self.cookie:
            headers.setdefault("Cookie", self.cookie)
        if method == "POST":
            headers.setdefault("X-WE-IP", "1")
            body = json.dumps(body or {})
        c.request(method, path, body, headers)
        reply = c.getresponse()
        data = reply.read().decode()
        c.close()
        if "json" in reply.headers.get("Content-Type", ""):
            data = json.loads(data)
        return reply.status, data, reply.headers

    def pair(self, code=None):
        status, _, headers = self.ask("POST", "/api/pair", {"code": code or phone.access().code})
        if status == 200:
            self.cookie = headers["Set-Cookie"].partition(";")[0]
        return status

    def state(self):
        return self.ask("GET", "/api/state")[1]

    def wait(self):
        deadline = time.time() + 15
        while (found := self.state())["busy"]:
            assert time.time() < deadline
            time.sleep(0.02)
        return found


@pytest.fixture
def host(monkeypatch, pace):
    monkeypatch.setattr(phone, "BIND", "127.0.0.1")

    def service(emit, real):
        pace.cancel = real.cancel
        return Service(emit, pace)

    settings = config.update({"phone": True, "phone_port": free_port()})
    host = phone.Host(service)
    host.sync(settings)
    yield host
    host.close()


@pytest.fixture
def browser(host):
    return Phone(config.load().phone_port)


@pytest.fixture
def paired(browser):
    assert browser.pair() == 200
    return browser


# --- it works ---


def test_change_from_the_phone(fake, linked, paired):
    fake.next_ips = [NEW]
    assert paired.ask("POST", "/api/change")[0] == 202
    found = paired.wait()
    assert found["ip"] == NEW and found["online"]
    assert found["result"]["level"] == "good" and NEW in found["result"]["text"]
    assert found["lines"] and found["history"][-1]["after"] == NEW
    assert fake.session is None


def test_check_and_errors_reach_the_phone(fake, linked, paired):
    paired.ask("POST", "/api/check")
    assert paired.wait()["ip"] == fake.ip
    fake.other_admin = True
    paired.ask("POST", "/api/check")
    found = paired.wait()
    assert found["result"] == {"level": "bad", "text": i18n.translate("ar", "login_duplicate")}


def test_page_speaks_the_language_of_the_window_not_of_the_terminal(browser):
    page = browser.ask("GET", "/")[1]
    assert '<html lang="ar" dir="rtl">' in page
    config.update({"window_language": "en"})
    page = browser.ask("GET", "/")[1]
    assert '<html lang="en" dir="ltr">' in page
    assert "{{" not in page


def test_one_job_at_a_time_and_stop(fake, linked, paired, monkeypatch):
    import threading

    started, release = threading.Event(), threading.Event()

    def slow(self, *a, **k):
        started.set()
        release.wait(10)
        self.pace.sleep(1)

    monkeypatch.setattr(Service, "change", slow)
    assert paired.ask("POST", "/api/change")[0] == 202
    started.wait(10)
    assert paired.ask("POST", "/api/change")[0] == 409
    assert paired.ask("POST", "/api/stop")[0] == 202
    release.set()
    assert paired.wait()["result"]["level"] == "warn"


def prayers_here(own=()):
    return json.loads(json.dumps(prayer_plans.give(own)))


def test_names_and_protection_for_the_app(paired, monkeypatch):
    kid, tv, computer, card = (f"00:00:5E:00:53:0{n}" for n in range(1, 5))
    monkeypatch.setattr(network, "own_macs", lambda: [computer.replace(":", ""), card.replace(":", "")])
    assert paired.ask("GET", "/api/names")[1] == {
        "v": 1, "names": {}, "protected": [], "hubs": [], "plans": [], "stopped": [],
        "prayers": prayers_here([computer, card]), "pass": phone.prayer_key(),
    }  # fmt: skip
    household.meet([kid, tv, computer, "00:00:5E:00:53:09"])
    household.rename([kid], "أحمد / موبايل")
    household.protect([tv], True)
    status, found, headers = paired.ask("GET", "/api/names")
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert found["names"] == {kid: "أحمد / موبايل"}
    assert found["protected"] == [tv, computer], "the phone could cut this computer; a card that is not used is no device"
    household.protect([computer], True)
    assert paired.ask("GET", "/api/names")[1]["protected"] == [tv, computer], "not twice"


def test_plans_from_the_app(paired):
    kid, tv = "00:00:5E:00:53:01", "00:00:5E:00:53:02"
    household.rename([kid], "أحمد")
    made = plans.add(plans.Plan(plans.HOURS, (kid,), periods=((600, 660),)))
    old = plans.add(plans.Plan(plans.HOURS, (tv,), periods=((60, 90),)))
    found = paired.ask("GET", "/api/names")[1]
    assert [one["id"] for one in found["plans"]] == [made.id, old.id] and all(plan.both for plan in plans.load())
    body = {"plans": [found["plans"][0] | {"id": "new"}], "stopped": [old.id], "hubs": [tv, "x"]}
    status, said, _ = paired.ask("POST", "/api/take", body)
    assert status == 200 and len(said["lines"]) == 3 and len(plans.load()) == 2, "it only asks"
    assert said["lines"][0].startswith("أحمد: ") and "10:00" in said["lines"][0] and "01:00" in said["lines"][1]
    assert paired.ask("POST", "/api/take", body | {"keep": True})[1]["lines"] == said["lines"]
    assert [plan.id for plan in plans.load()] == [made.id, "new"] and household.book().hubs == (tv,)
    assert paired.ask("POST", "/api/take", body)[1] == {"lines": []}


def test_the_page_says_what_is_wrong_with_the_plans_of_the_app(paired):
    status, said, _ = paired.ask("POST", "/api/take", {"plans": 5})
    assert status == 200 and said == {"problem": i18n.translate("ar", "plans_damaged")}
    assert paired.ask("POST", "/api/take", {"plans": [], "stopped": [], "hubs": 5})[0] == 400


def test_plans_need_the_key_and_have_a_limit(browser, paired):
    assert Phone(browser.port).ask("POST", "/api/take", {"plans": [], "stopped": []})[0] == 401
    assert paired.ask("POST", "/api/take", {"plans": [], "stopped": [], "fill": "x" * 250_000})[0] == 200
    assert paired.ask("POST", "/api/take", {"fill": "x" * 301_000})[0] == 413
    assert paired.ask("POST", "/api/change", {"fill": "x" * 2_000})[0] == 413


def prayer(**more):
    return prayer_plans.Plan((prayer_plans.Slot("asr", anchor="asr"),), keys=("00:00:5E:00:53:01",), **more)


def test_prayers_from_the_app_are_shown_first(paired, home):
    household.rename(["00:00:5E:00:53:01"], "أحمد")
    old = prayer_plans.keep(prayer(name="old"))
    given = paired.ask("GET", "/api/names")[1]["prayers"]
    assert paired.ask("POST", "/api/take", {"plans": [], "stopped": [], "prayers": given})[1] == {"lines": []}
    (home / "prayer_plans.json").rename(home / "here.json")
    prayer_plans.take(given)
    new = prayer_plans.keep(prayer(enabled=False))
    prayer_plans.remove(old.id)
    prayer_plans.set_place(prayers.Place("aswan"), 5)
    prayer_plans.skip(new.id, "2026-12-28/asr")
    body = {"plans": [], "stopped": [], "prayers": prayer_plans.give()}
    (home / "here.json").replace(home / "prayer_plans.json")
    said = paired.ask("POST", "/api/take", body)[1]["lines"]
    assert said[0].startswith("أحمد: ") and i18n.translate("ar", "prayer_off") in said[0]
    assert said[1].startswith(i18n.translate("ar", "phone_take_stop", name="أحمد", plan="")[:12])
    assert said[2:] == [i18n.translate("ar", "prayer_news_place"), i18n.translate("ar", "prayer_news_marks")]
    assert [plan.id for plan in prayer_plans.load().plans] == [old.id], "it only asks"
    assert paired.ask("POST", "/api/take", body | {"keep": True})[1]["lines"] == said
    assert prayer_plans.load().plans == (new,) and prayer_plans.load().place.city == "aswan"
    assert paired.ask("POST", "/api/take", body)[1] == {"lines": []}
    damaged = {"plans": [], "stopped": [], "prayers": {"schema": 2}}
    assert paired.ask("POST", "/api/take", damaged)[1] == {"problem": i18n.translate("ar", "plans_damaged")}


def test_the_app_and_the_computer_put_their_prayers_together(paired, browser, linked):
    """With a key that opens only this."""
    app, key = Phone(browser.port), {"X_WE_IP_Key": phone.prayer_key()}
    made = prayer_plans.keep(prayer())
    prayer_plans.skip(made.id, "2026-12-28/asr")
    here = prayer_plans.give()
    there = here | {"marks": {f"{made.id}/2026-12-28/asr": {"skip": False, "more": 10, "start": 0, "minutes": 0, "at": 1 << 52}}}
    status, found, _ = app.ask("POST", "/api/prayer/override", there, **key)
    assert status == 200 and found["ready"] and found["prayers"]["marks"] == there["marks"]
    assert prayers_here() == found["prayers"] and "made" not in found["prayers"]
    assert paired.ask("POST", "/api/prayer/override", there)[0] == 200, "the page may as well"
    assert app.ask("POST", "/api/prayer/override", {"schema": 1}, **key)[1] == {"problem": i18n.translate("ar", "plans_damaged")}
    assert prayers_here() == found["prayers"]
    for method, path in (("GET", "/api/names"), ("GET", "/api/state"), ("POST", "/api/change"), ("POST", "/api/take")):
        assert app.ask(method, path, **key)[0] == 401
    phone.renew()
    assert app.ask("POST", "/api/prayer/override", there, **key)[0] == 401, "a new code ends it"


def test_damaged_names_are_not_an_empty_list(paired, home):
    (home / "devices.json").write_text("{", encoding="utf-8")
    assert paired.ask("GET", "/api/names")[:2] == (500, {})


def test_not_linked_yet(paired):
    assert paired.state()["linked"] is False


# --- nobody else gets in ---


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/state"), ("POST", "/api/change"), ("POST", "/api/check"), ("POST", "/api/look"),
    ("POST", "/api/stop"), ("GET", "/api/names"), ("POST", "/api/prayer/override"),
])  # fmt: skip
def test_nothing_works_before_pairing(fake, linked, browser, method, path):
    assert browser.ask(method, path)[0] == 401
    browser.cookie = "weip=guess"
    assert browser.ask(method, path)[0] == 401
    assert fake.log == []


def test_codes_cannot_be_guessed(browser):
    right = phone.access().code
    wrong = "00000000" if right != "00000000" else "11111111"
    assert [browser.pair(wrong) for _ in range(phone.MAX_WRONG)] == [403] * phone.MAX_WRONG
    assert browser.pair(right) == 429


def test_code_can_be_typed_the_way_people_type(browser):
    code = phone.access().code
    arabic = code.translate({ord(str(i)): chr(0x660 + i) for i in range(10)})
    assert browser.pair(f" {arabic[:4]} {arabic[4:]} ") == 200


def test_other_websites_cannot_press_the_buttons(fake, linked, paired):
    assert paired.ask("POST", "/api/change", X_WE_IP="")[0] == 403
    assert paired.ask("POST", "/api/change", Host="evil.example")[0] == 403
    assert paired.ask("GET", "/", Host="evil.example")[0] == 403
    assert paired.ask("POST", "/api/change", Origin="http://evil.example")[0] == 403
    assert fake.log == []


def test_strangers_from_the_internet_are_refused(browser, monkeypatch):
    # Only the caller is a stranger; the name it asked for looks fine.
    monkeypatch.setattr(network, "is_home", lambda host: host != "127.0.0.1")
    assert browser.ask("GET", "/")[0] == 403


def test_new_code_signs_every_phone_out(paired):
    old = phone.access().code
    phone.renew()
    assert paired.ask("GET", "/api/state")[0] == 401
    assert phone.access().code != old


def test_replies_reveal_nothing(fake, linked, paired):
    paired.ask("POST", "/api/check")
    paired.wait()
    status, page, headers = paired.ask("GET", "/")
    everything = page + json.dumps(paired.state())
    for secret in (PASSWORD, "SECRET", phone.access().code, phone.access().key):
        assert secret not in everything
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert headers["Cache-Control"] == "no-store"
    assert "Python" not in headers.get("Server", "")
    cookie = paired.ask("POST", "/api/pair", {"code": phone.access().code})[2]["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie


@pytest.mark.parametrize("body, status", [
    (b"{", 400), (b"[]", 400), (b'{"code": 5}', 403), (b"x" * 5000, 413), (b"\xff", 400),
])  # fmt: skip
def test_bad_requests_do_not_break_it(browser, body, status):
    c = http.client.HTTPConnection("127.0.0.1", browser.port, timeout=10)
    c.request("POST", "/api/pair", body, {"X-WE-IP": "1"})
    assert c.getresponse().status == status
    c.close()
    assert browser.ask("GET", "/nothing")[0] == 404
    assert browser.pair() == 200


# --- turning it on and off ---


def test_follows_the_settings(host, browser):
    host.sync(config.update({"phone_port": free_port()}))
    with pytest.raises(OSError):
        browser.ask("GET", "/")
    moved = Phone(config.load().phone_port)
    assert moved.ask("GET", "/")[0] == 200
    host.sync(config.update({"phone": False}))
    with pytest.raises(OSError):
        moved.ask("GET", "/")


def test_busy_port_is_reported_and_harmless(host, emitted):
    second = phone.Host(emit=emitted)
    second.sync(config.load())
    second.sync(config.load())
    assert emitted.keys == ["phone_port_busy"]
    second.close()


def test_off_by_default():
    assert config.Settings().phone is False


def test_the_watcher_hosts_it_and_notices_the_switch(emitted, pace, monkeypatch):
    monkeypatch.setattr(phone, "BIND", "127.0.0.1")
    port, seen = free_port(), []
    config.update({"phone_port": port})
    pace.at(10, lambda: config.update({"phone": True}))
    pace.at(16, lambda: seen.append(Phone(port).ask("GET", "/")[0]))
    pace.at(20, pace.cancel.set)
    watcher.Watcher(Service(emitted, pace), emitted).run()
    assert seen == [200]
    with pytest.raises(OSError):
        Phone(port).ask("GET", "/")


def test_command_line(monkeypatch, capsys):
    started = []
    monkeypatch.setattr(cli.autostart, "start_now", lambda: started.append(1) or True)
    monkeypatch.setattr(network, "own_address", lambda: "192.168.1.7")
    assert cli.main(["phone"]) == cli.EXIT_OK
    assert "http" not in capsys.readouterr().out
    assert cli.main(["phone", "on"]) == cli.EXIT_OK
    shown = capsys.readouterr().out
    assert "http://192.168.1.7:8765" in shown and started
    assert phone.access().code in re.sub(r"\D", "", shown)
    old = phone.access().code
    assert cli.main(["phone", "new-code"]) == cli.EXIT_OK
    assert phone.access().code != old
    assert cli.main(["phone", "off"]) == cli.EXIT_OK
    assert config.load().phone is False


def test_history_on_the_phone_is_short(paired):
    for i in range(30):
        history.add(history.CHANGED, "1.1.1.1", f"2.2.2.{i}", 100)
    assert len(paired.state()["history"]) <= 10


def test_two_quick_changes_are_both_noticed(monkeypatch):
    import os

    config.update({"phone": False})
    before, times = config.stamp(), config._path().stat()
    config.update({"phone": True})
    os.utime(config._path(), ns=(times.st_atime_ns, times.st_mtime_ns))
    assert config.stamp() != before


def test_starting_the_page_asks_no_name_server(monkeypatch, host):
    """The usual server class looks its own name up, which can hang while the internet is down."""

    def lookup(*args):
        raise AssertionError("asked a name server")

    monkeypatch.setattr(socket, "getfqdn", lookup)
    port = free_port()
    host.sync(config.update({"phone_port": port}))
    assert Phone(port).ask("GET", "/")[0] == 200
