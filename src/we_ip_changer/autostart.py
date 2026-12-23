"""Start the watcher when this Windows user signs in. Needs no administrator rights."""

import contextlib
import subprocess
import sys

from we_ip_changer import paths, watcher
from we_ip_changer.errors import AppError

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"

ON, OFF, STALE, BLOCKED, UNSUPPORTED = "on", "off", "stale", "blocked", "unsupported"


def command():
    return paths.background_command("watch")


def _registry():
    if sys.platform != "win32":
        raise AppError("autostart_unsupported")
    import winreg

    return winreg


def _read(key_path, name):
    winreg = _registry()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except FileNotFoundError:
        return None


def state():
    """ON, OFF, STALE (points to a moved program), BLOCKED (turned off in Task Manager)
    or UNSUPPORTED (not Windows)."""
    if sys.platform != "win32":
        return UNSUPPORTED
    saved = _read(RUN, paths.APP)
    if saved is None:
        return OFF
    if saved != subprocess.list2cmdline(command()):
        return STALE
    approved = _read(APPROVED, paths.APP)
    return BLOCKED if approved and approved[0] & 1 else ON


def enable():
    winreg = _registry()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:
        value = subprocess.list2cmdline(command())
        winreg.SetValueEx(key, paths.APP, 0, winreg.REG_SZ, value)
    _delete(APPROVED)  # an old "disabled" mark from Task Manager would still block it
    start_now()


def disable():
    _delete(RUN)
    watcher.request_stop()


def _delete(key_path):
    winreg = _registry()
    with contextlib.suppress(FileNotFoundError):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, paths.APP)


def start_now():
    """Start the watcher unless one is running."""
    if not watcher.finish_stopping():
        return False
    paths.data_dir().mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        detached = {"creationflags": flags}
    else:
        detached = {"start_new_session": True}
    quiet = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
    subprocess.Popen(command(), close_fds=True, cwd=paths.data_dir(), **quiet, **detached)
    return True
