import pytest
from fake_router import PASSWORD, USER, real_wans

from we_ip_changer import config, credentials, history, household, publicip, vault
from we_ip_changer.errors import AppError, Cancelled
from we_ip_changer.i18n import text
from we_ip_changer.service import Service

RESET = ("/api/ntwk/wan", "pppreset")
NEW = "9.8.7.6"


@pytest.fixture
def service(linked, emitted, pace):
    return Service(emitted, pace)


@pytest.fixture(autouse=True)
def always_logged_out(fake):
    """Whatever happens in a test, the router session must be over afterwards."""
    yield
    assert fake.session is None


def fails(code, action, *args, **kw):
    with pytest.raises(AppError) as e:
        action(*args, **kw)
    assert e.value.code == code


def test_success(fake, service):
    fake.next_ips = [NEW]
    outcome = service.change()
    assert (outcome.changed, outcome.after, outcome.attempts) == (True, NEW, 1)
    assert fake.count(*RESET) == 1
    assert history.read()[-1]["event"] == history.CHANGED


def test_the_right_line_among_those_of_a_real_router(fake, service):
    fake.extra_wans, fake.next_ips = real_wans(), [NEW]
    assert service.change().changed and fake.count(*RESET) == 1


def test_repeats_until_it_changes(fake, service):
    fake.next_ips = [fake.ip, fake.ip, NEW]
    assert service.change().attempts == 3


def test_same_ip_is_never_called_success(fake, service):
    outcome = service.change(attempts=2)
    assert (outcome.changed, outcome.reason) == (False, "result_same")
    assert fake.count(*RESET) == 2
    assert fake.count("/api/service/reboot.cgi") == 0
    assert history.read()[-1]["event"] == history.UNCHANGED


def test_cgnat_address_change_alone_is_not_success(fake, service, monkeypatch):
    monkeypatch.setattr(publicip, "lookup", lambda *a: publicip.PublicIP("41.1.1.1"))
    fake.ip, fake.next_ips = "100.68.1.1", ["100.68.1.2"]
    assert service.change(attempts=1).reason == "result_cgnat"


def test_unconfirmed_ip_is_not_success(service, monkeypatch):
    answers = iter([publicip.PublicIP("41.1.1.1")])
    monkeypatch.setattr(publicip, "lookup", lambda *a: next(answers, publicip.PublicIP(None)))
    outcome = service.change(attempts=1)
    assert (outcome.changed, outcome.reason) == (False, "result_unconfirmed")


@pytest.mark.parametrize("flag", ["expire_after_reset", "drop_reset_reply"])
def test_survives_a_lost_session_or_reply_without_resetting_twice(fake, service, flag):
    setattr(fake, flag, True)
    fake.next_ips = [NEW]
    assert service.change().changed
    assert fake.count(*RESET) == 1


def test_internet_not_returning_is_an_error(fake, service, pace):
    real = fake.wans
    fake.wans = lambda: setattr(fake, "stay_down", bool(fake.count(*RESET))) or real()
    fails("did_not_come_back", service.change)
    assert fake.count(*RESET) == 1
    assert pace.time >= config.load().reconnect_timeout


@pytest.mark.parametrize("before, code", [
    (publicip.PublicIP(None), "ip_unknown_before"), (publicip.PublicIP("1.1.1.1", True), "warp_on"),
])  # fmt: skip
def test_router_is_left_alone_when_success_could_not_be_proven(
    fake, service, monkeypatch, before, code
):
    monkeypatch.setattr(publicip, "lookup", lambda *a: before)
    fails(code, service.change)
    assert fake.log == []


def test_refusal_changes_nothing(fake, service):
    assert service.change(approve=lambda connection: False) is None
    assert fake.count(*RESET) == 0
    assert history.read() == []


def test_cancel_and_ctrl_c(fake, service, pace, monkeypatch):
    pace.at(3, pace.cancel.set)
    with pytest.raises(Cancelled):
        service.change()
    pace.cancel.clear()
    fake.down_polls = 0
    pace.at(pace.time + 3, lambda: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        service.change()


# --- the redial method ---


def test_redial_stays_offline_then_connects(fake, service, pace):
    config.update({"method": "redial", "offline_seconds": 25})
    fake.next_ips = [NEW]
    assert service.change().changed
    assert fake.triggers == [1, 2]
    assert pace.time >= 25


def test_cancel_during_the_first_check_leaves_the_internet_alone(fake, service, pace, monkeypatch):
    lookup = service.public_ip

    def cancel_and_look(*args):
        pace.cancel.set()
        return lookup(*args)

    monkeypatch.setattr(service, "public_ip", cancel_and_look)
    with pytest.raises(Cancelled):
        service.change()
    assert fake.count(*RESET) == 0 and fake.session is None


def test_redial_always_reconnects_even_when_cancelled(fake, service, pace):
    config.update({"method": "redial"})
    fake.refuse_connects = 2
    pace.at(5, pace.cancel.set)
    with pytest.raises(Cancelled):
        service.change()
    assert fake.triggers == [1, 2]


def test_redial_reports_when_it_cannot_reconnect(fake, service):
    config.update({"method": "redial"})
    fake.refuse_connects = 99
    fails("connect_failed", service.change)


# --- logging in ---


def test_wrong_saved_password_is_removed_so_it_cannot_lock_the_router(fake, linked, service):
    credentials.save(credentials.Credentials(linked.model, linked.host, USER, "old", None))
    fails("saved_password_wrong", service.status)
    fails("not_set_up", service.status)
    assert fake.failures == 1


def test_connection_lost_right_after_login_still_logs_out(fake, service, monkeypatch):
    from we_ip_changer.routers.huawei_hg630 import HuaweiHG630

    real = HuaweiHG630.login

    def login_then_interrupted(self, *a):
        real(self, *a)
        raise KeyboardInterrupt

    monkeypatch.setattr(HuaweiHG630, "login", login_then_interrupted)
    with pytest.raises(KeyboardInterrupt):
        service.status()


def test_setup(fake, emitted, pace):
    service = Service(emitted, pace)
    fails("password_empty", service.setup, fake.host, USER, "")
    for host in ("8.8.8.8", "example.com", "", "192.168.1.1.evil.com"):
        fails("host_not_local", service.setup, host, USER, PASSWORD)
    fails("login_wrong", service.setup, fake.host, USER, "wrong")
    assert not credentials.exist()
    service.setup(fake.host, USER, PASSWORD)
    assert len(credentials.load().fingerprint) == 64
    assert emitted.keys == ["setup_done" if vault.encrypts() else "setup_done_plain"]


def test_two_at_once_is_refused(fake, service):
    fails("router_busy", service.change, approve=lambda connection: service.status())


def test_status_and_reboot(fake, service):
    status = service.status()
    assert status.active.ipv4 == status.public.ip
    assert "SECRET" not in str(status.to_dict())
    service.reboot()
    assert fake.count("/api/service/reboot.cgi") == 1
    fake.session = None  # it restarted


def test_heal(fake, service):
    fake.down_polls = 1
    assert service.heal().online
    assert fake.count(*RESET) == 1
    fake.link, fake.down_polls = "Down", 5
    fails("line_down", service.heal)
    assert fake.count(*RESET) == 1


# --- the pause between attempts ---

LOGIN = "/api/system/user_login"


def test_the_pauses_grow_and_the_history_has_every_attempt(fake, service, pace, emitted):
    waits, left = [], []
    service.countdown = left.append
    service.emit = lambda key, **p: (emitted(key, **p), waits.append(p["seconds"]) if key == "cooling_down" else None)
    assert service.change(attempts=5).tries == ("same",) * 5
    assert waits == [30, 60, 180, 180]
    assert left[:2] == [30, 29] and left.count(0) == 4 and len(left) == sum(waits) + 4
    assert history.read()[-1]["tries"] == ["same"] * 5
    assert fake.count(*RESET) == fake.count(LOGIN) == 5, "logged out during each pause"


def test_nothing_waits_after_success(fake, service, pace, emitted):
    fake.next_ips = [NEW]
    assert service.change().tries == ("changed",)
    assert "cooling_down" not in emitted.keys and pace.time < 30


def test_stopping_a_pause_keeps_the_result(fake, service, pace):
    def stop(left):
        assert fake.session is None
        if left == 20:
            pace.cancel.set()

    service.countdown = stop
    outcome = service.change()
    assert (outcome.changed, outcome.tries) == (False, ("same",))
    assert fake.count(*RESET) == 1
    assert history.read()[-1]["event"] == history.UNCHANGED


def test_a_refused_password_is_never_tried_again(fake, service, monkeypatch):
    """Three mistakes lock the router, so the second attempt may not become a third login."""
    def new_password(left):
        if left == 1:
            monkeypatch.setattr("fake_router.PASSWORD", "changed-meanwhile")

    service.countdown = new_password
    fails("saved_password_wrong", service.change)
    assert fake.failures == 1 and fake.count(LOGIN) == 2
    assert not credentials.exist()
    assert history.read()[-1]["tries"] == ["same"]
    assert fake.count(*RESET) == 1


def test_a_line_that_stays_down_is_connected_once_more(fake, service, emitted):
    real, sent = fake.wans, []

    def wans():
        if fake.count(*RESET) and 2 not in fake.triggers:
            sent.append(1)
            fake.stay_down = True
        return real()

    fake.wans, fake.next_ips = wans, [NEW]
    assert service.change().changed
    assert fake.triggers == [2] and "bringing_back" in emitted.keys and sent


def test_an_attempt_that_broke_is_noted_too(fake, service):
    real = fake.wans
    fake.wans = lambda: setattr(fake, "stay_down", bool(fake.count(*RESET))) or real()
    fails("did_not_come_back", service.change)
    event = history.read()[-1]
    assert (event["event"], event["after"], event["tries"]) == (history.UNCHANGED, None, ["failed"])


# --- restarting ---


def test_a_restart_is_followed_until_the_router_answers(fake, service, emitted, pace):
    service.reboot()
    assert emitted.keys[-2:] == ["rebooting", "reboot_done"]
    fake.sleeps = 0
    service.reboot()
    assert emitted.keys[-1] == "reboot_unseen"
    fake.sleeps = 10**6
    fails("reboot_not_back", service.reboot)
    fake.asleep = 0


# --- the quick check ---


@pytest.mark.parametrize("router, answers, cut, key", [
    (True, {"a": "41.1.1.1", "b": "41.1.1.1"}, False, "health_good"),
    (True, {"a": "41.1.1.1", "b": ""}, False, "health_unsure"),
    (True, {}, False, "health_no_internet"),
    (True, {}, True, "health_cut"),
    (False, {"a": "41.1.1.1", "b": "41.1.1.1"}, False, "health_no_router"),
    (False, {}, False, "health_nothing"),
])  # fmt: skip
def test_one_sentence_says_what_is_wrong(fake, service, monkeypatch, pace, router, answers, cut, key):
    ip = "41.1.1.1" if len(set(answers.values())) == 1 else None
    monkeypatch.setattr(publicip, "lookup", lambda *a: publicip.PublicIP(ip, False, answers))
    household.note_own(pace.clock() if cut else None)
    fake.asleep = 0 if router else 5
    found = service.health()
    assert found.key == key and found.good == (key == "health_good")
    assert text(key, **found.params)
    assert fake.count(LOGIN) == 0, "the quick check never logs in"
    fake.asleep = 0
