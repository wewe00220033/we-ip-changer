import pytest
from fake_router import PASSWORD, USER, WAN_ID

from we_ip_changer.errors import AppError, LoginRefused, NoReply, SessionExpired
from we_ip_changer.routers import available, get
from we_ip_changer.routers.huawei_hg630 import HuaweiHG630, parse_connections, unwrap_json


@pytest.fixture
def router(fake):
    r = HuaweiHG630(fake.host)
    r.login(USER, PASSWORD)
    return r


def test_login_read_logout(fake, router):
    assert router.connections()[0].ipv4 == "5.6.7.8"
    assert router.logout() is True
    assert fake.session is None


def test_wrong_password_is_tried_once_only(fake):
    with pytest.raises(LoginRefused) as e:
        HuaweiHG630(fake.host).login(USER, "wrong")
    assert e.value.wrong_password
    assert fake.failures == 1


@pytest.mark.parametrize("name, value, code", [
    ("other_admin", True, "login_duplicate"), ("failures", 3, "login_locked"),
])  # fmt: skip
def test_other_login_refusals_do_not_blame_the_password(fake, name, value, code):
    setattr(fake, name, value)
    with pytest.raises(LoginRefused) as e:
        HuaweiHG630(fake.host).login(USER, PASSWORD)
    assert (e.value.code, e.value.wrong_password) == (code, False)


def test_rejected_token_is_sent_again_once(fake, router):
    fake.reject_tokens = 1
    router.ppp_reset(WAN_ID)
    assert fake.count("/api/ntwk/wan", "pppreset") == 2
    fake.reject_tokens = 5
    with pytest.raises(AppError) as e:
        router.ppp_reset(WAN_ID)
    assert e.value.code == "router_refused"
    assert fake.count("/api/ntwk/wan", "pppreset") == 4


def test_rejected_token_at_login(fake):
    fake.reject_tokens = 1
    HuaweiHG630(fake.host).login(USER, PASSWORD)
    assert fake.failures == 0


def test_changed_certificate_stops_before_any_request(fake):
    with pytest.raises(AppError) as e:
        HuaweiHG630(fake.host, "0" * 64).login(USER, PASSWORD)
    assert e.value.code == "certificate_changed"
    assert fake.log == []


def test_lost_session_and_lost_router(fake, router):
    fake.session = None
    with pytest.raises(SessionExpired):
        router.connections()
    with pytest.raises(NoReply):
        HuaweiHG630("127.0.0.1:1", timeout=1).probe()


def test_probe_sends_no_login(fake):
    HuaweiHG630(fake.host).probe()
    assert [method for method, *_ in fake.log] == ["GET"]


@pytest.mark.parametrize("body", ["<html>", "", "while(1); /*{bad*/", "while(1);"])
def test_unreadable_reply(body):
    with pytest.raises(AppError):
        unwrap_json(body)


def test_pppoe_credentials_are_never_kept():
    item = {"ID": "a.", "Username": "SECRET-USER", "Password": "SECRET-PPP"}
    c = parse_connections([item, None, {}, {"Name": "no id"}])
    assert len(c) == 1
    assert "SECRET" not in repr(c) + str(c[0].to_dict())


def test_registry():
    assert get("huawei_hg630") is HuaweiHG630
    assert all(cls.title and cls.default_host for cls in available().values())
    with pytest.raises(AppError):
        get("toaster")
