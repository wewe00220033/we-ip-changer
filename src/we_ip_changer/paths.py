"""Where files live, and how to start this program again in the background."""

import os
import subprocess
import sys
from pathlib import Path

APP = "we-ip-changer"
_ROOT = Path(__file__).resolve().parents[2]


def checkout_root():
    """The project folder when running from source, or None when installed with pip."""
    return _ROOT if (_ROOT / "pyproject.toml").is_file() else None


def data_dir():
    """WE_IP_HOME, else data/ beside the source, else the user's application data folder."""
    if home := os.environ.get("WE_IP_HOME"):
        return Path(home)
    if root := checkout_root():
        return root / "data"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / APP


def background_command(*args):
    """Command line that runs this program without a console window."""
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    python = str(windowless if windowless.exists() else exe)
    root = checkout_root()
    start = [str(root / "we-ip.pyw")] if root else ["-m", "we_ip_changer"]
    return [python, *start, *args]


def launch(*args):
    """Start this program again without a window of its own, to live longer than this one."""
    data_dir().mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        detached = {"creationflags": flags}
    else:
        detached = {"start_new_session": True}
    quiet = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
    subprocess.Popen(background_command(*args), close_fds=True, cwd=data_dir(), **quiet, **detached)


def write_atomic(path, data):
    """Replace a file completely or not at all, even if the PC loses power midway."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        private = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with open(private, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
