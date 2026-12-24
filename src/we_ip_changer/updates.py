"""New versions of this program, from its own releases on GitHub. Only the program's files are
replaced: the saved password, the settings and the history are never touched."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from we_ip_changer import __version__, autostart, locks, paths, watcher
from we_ip_changer.errors import AppError

PROJECT = "wewe00220033/we-ip-changer"
PAGE = f"https://github.com/{PROJECT}"
LIST = f"https://api.github.com/repos/{PROJECT}/releases?per_page=50"
FOLDER = "we-ip-changer"  # the one folder inside the file
FILE = FOLDER + ".zip"
PREVIOUS = "previous-version"  # the replaced files stay here until the next update
KEEP = {"data", ".git", PREVIOUS}  # never part of an update
LIST_LIMIT, FILE_LIMIT = 4 * 2**20, 50 * 2**20
DAY = 24 * 60 * 60


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    sha256: str


def numbers(version):
    """(0, 10, 1) for "0.10.1", or None when it is not a version."""
    parts = version.split(".")
    return tuple(map(int, parts)) if all(p.isascii() and p.isdigit() for p in parts) else None


def is_newer(version, than=__version__):
    new, old = numbers(version), numbers(than)
    return bool(new and old and new > old)


def fetch(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "we-ip-changer"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read(limit + 1)


def _get(url, limit):
    try:
        body = fetch(url, limit)
    except OSError as e:  # urllib's errors are kinds of OSError
        raise AppError("update_unreachable", reason=e) from None
    if len(body) > limit:
        raise AppError("update_damaged")
    return body


def _release(item):
    tag = item["tag_name"]
    version = tag.removeprefix("v")
    if version == tag or not numbers(version) or item["draft"]:
        return None  # not finished, or for Android
    for file in item["assets"]:
        kind, _, digest = (file.get("digest") or "").partition(":")
        if file["name"] == FILE and kind == "sha256" and 0 < file["size"] <= FILE_LIMIT:
            # The address is made here and not taken from the reply, so it can only be this project's.
            url = f"https://github.com/{PROJECT}/releases/download/{tag}/{FILE}"
            return Release(version, url, file["size"], digest)
    return None


def find():
    """The newest release if it is newer than this program, else None."""
    try:
        found = [release for item in json.loads(_get(LIST, LIST_LIMIT)) if (release := _release(item))]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise AppError("update_damaged") from None
    newest = max(found, key=lambda release: numbers(release.version), default=None)
    _remember(newest.version if newest else None)
    return newest if newest and is_newer(newest.version) else None


# --- the daily look --------------------------------------------------------------------


def _notes():
    return paths.data_dir() / "update.json"


def _remember(newest):
    paths.write_atomic(_notes(), json.dumps({"looked_at": time.time(), "newest": newest}).encode())


def daily():
    """The newer version to offer, or None. GitHub is asked at most once a day."""
    try:
        notes = json.loads(_notes().read_text(encoding="utf-8"))
        newest, age = notes["newest"] or "", time.time() - notes["looked_at"]
    except (OSError, ValueError, KeyError, TypeError):
        newest, age = "", DAY
    if not 0 <= age < DAY:
        try:
            found = find()
            return found.version if found else None
        except AppError:
            pass  # no internet now; it is tried again at the next start
    return newest if is_newer(newest) else None


# --- installing ------------------------------------------------------------------------


def install(release, emit):
    """Replace the program's files. The running program keeps its old code until it restarts;
    a running watcher is restarted here."""
    root = paths.checkout_root()
    if not root:
        raise AppError("update_with_pip", command=f"pip install -U {release.url}")
    with locks.hold(locks.ROUTER):  # nobody is in the middle of changing the IP
        emit("update_downloading", version=release.version)
        (_pull if (root / ".git").exists() else _replace)(root, release)
    if watcher.request_stop() and not autostart.start_now():
        emit("update_watcher_old")
    emit("update_done", version=release.version)


def _run(command, **options):
    """The output of a command, without a console window flashing up."""
    hidden = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, timeout=120, **hidden, **options)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as e:
        raise AppError("update_failed", reason=e) from None
    if done.returncode:
        raise AppError("update_failed", reason=done.stderr.strip()[-300:] or done.returncode)
    return done.stdout.strip()


def _pull(root, release):
    """A copy made with git moves forward to the release, and only when nothing would be lost."""
    quiet = os.environ | {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}

    def git(*args):
        return _run(["git", "-C", str(root), *args], env=quiet)

    if git("status", "--porcelain", "--untracked-files=no"):
        raise AppError("update_local_changes")
    git("fetch", "--quiet", "--no-tags", f"https://github.com/{PROJECT}.git", f"refs/tags/v{release.version}")
    git("merge", "--quiet", "--ff-only", "FETCH_HEAD")


def _replace(root, release):
    body = _get(release.url, release.size)
    if len(body) != release.size or hashlib.sha256(body).hexdigest() != release.sha256:
        raise AppError("update_damaged")
    try:
        # Inside the program's folder, because files can only be swapped within one drive.
        with tempfile.TemporaryDirectory(prefix=".update-", dir=root) as folder:
            _swap(root, _unpack(body, Path(folder), release.version))
    except OSError as e:
        raise AppError("update_failed", reason=e) from None


def _unpack(body, folder, version):
    """The new program, after it has proved that it runs on this computer."""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as file:
            if sum(entry.file_size for entry in file.infolist()) > FILE_LIMIT:
                raise AppError("update_damaged")
            file.extractall(folder)  # it leaves out drives and ".."
    except zipfile.BadZipFile:
        raise AppError("update_damaged") from None
    new = folder / FOLDER
    if not (new / "we-ip.pyw").is_file():
        raise AppError("update_damaged")
    python = Path(sys.executable)
    console = python.with_name("python.exe")  # the windowless one cannot print
    python = str(console if console.exists() else python)
    answer = _run([python, "-B", str(new / "we-ip.pyw"), "--version"], cwd=folder)
    if answer != version:
        raise AppError("update_failed", reason=f"{answer or '-'} != {version}")
    return new


def _swap(root, new):
    """Move the old files aside and the new ones in. If one is in use, everything goes back."""
    old = root / PREVIOUS
    if old.exists():
        shutil.rmtree(old)
    old.mkdir()
    names = sorted({item.name for item in new.iterdir()} - KEEP)
    try:
        for name in names:
            if (root / name).exists():
                os.replace(root / name, old / name)
            os.replace(new / name, root / name)
    except OSError:
        for name in names:
            if (old / name).exists():
                if (root / name).exists():
                    os.replace(root / name, new / name)
                os.replace(old / name, root / name)
        raise
