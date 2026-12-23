"""Self-check. Add a function to `CHECKS` to add a check.

A check returns (level, text key, parameters). An AppError it raises counts as a failure.
"""

from we_ip_changer import (
    autostart, config, credentials, history, paths, phone, routers, watcher,
)  # fmt: skip
from we_ip_changer.errors import AppError

OK, WARN, FAIL = "ok", "warn", "fail"


def _folder(service):
    probe = paths.data_dir() / "write.test"
    try:
        paths.write_atomic(probe, b"")
        probe.unlink()
    except OSError as e:
        return FAIL, "check_folder_bad", {"path": paths.data_dir(), "reason": e}
    return OK, "check_folder_ok", {"path": paths.data_dir()}


def _settings(service):
    config.load()
    return OK, "check_settings_ok", {}


def _login(service):
    credentials.load()
    return OK, "check_login_ok", {}


def _router(service):
    """Opens the login page only. Nothing is sent, so it cannot use up login attempts."""
    timeout = config.load().request_timeout
    if credentials.exist():
        saved = credentials.load()
        router = routers.get(saved.model)(saved.host, saved.fingerprint, timeout)
    else:
        model = routers.get(routers.DEFAULT)
        router = model(routers.address(model), None, timeout)
    router.probe()
    return OK, "check_router_ok", {"title": router.title}


def _public_ip(service):
    found = service.public_ip()
    if found.warp:
        return WARN, "warp_on", {}
    agree = sum(answer == found.ip for answer in found.answers.values())
    if not found.ip:
        return FAIL, "ip_unknown_before", {}
    return OK, "check_ip_ok", {"ip": found.ip, "agree": agree, "total": len(found.answers)}


def _autostart(service):
    state = autostart.state()
    fine = state in (autostart.ON, autostart.OFF, autostart.UNSUPPORTED)
    return (OK if fine else WARN), f"autostart_{state}", {}


def _watcher(service):
    if watcher.is_running():
        return OK, "check_watcher_on", {}
    return (WARN if autostart.state() == autostart.ON else OK), "check_watcher_off", {}


def _phone(service):
    settings = config.load()
    if not settings.phone:
        return OK, "phone_off", {}
    if not phone.is_up(settings):
        return WARN, "phone_starting", {}
    return OK, "phone_on", {"url": phone.url(settings) or "-"}


def _history(service):
    return OK, "check_history", {"count": len(history.read())}


CHECKS = (_folder, _settings, _login, _router, _public_ip, _autostart, _watcher, _phone, _history)


def run(service):
    for check in CHECKS:
        try:
            yield check(service)
        except AppError as e:
            yield FAIL, e.code, e.params
        except Exception as e:  # one broken check must not hide the others
            yield FAIL, "unexpected", {"problem": repr(e)}
