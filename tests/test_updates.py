import hashlib
import io
import json
import os
import shutil
import subprocess
import zipfile

import pytest

from we_ip_changer import __version__, autostart, cli, locks, paths, updates, watcher
from we_ip_changer.errors import AppError

NEW = "99.0.0"
PROGRAM = "src", "pyproject.toml", "we-ip.pyw", "LICENSE"


def entry(tag, body, digest=None, draft=False):
    digest = digest or "sha256:" + hashlib.sha256(body).hexdigest()
    file = {"name": updates.FILE, "size": len(body), "digest": digest}
    return {"tag_name": tag, "draft": draft, "assets": [{"name": "SHA256SUMS.txt"}, file]}


@pytest.fixture
def site(monkeypatch):
    """A pretend GitHub: `site[address] = body`. Everything else is unreachable."""
    pages, asked = {}, []

    def fetch(url, limit):
        asked.append(url)
        if url not in pages:
            raise OSError("unreachable")
        return pages[url][: limit + 1]

    monkeypatch.setattr(updates, "fetch", fetch)
    pages["asked"] = asked
    return pages


def offer(site, *entries):
    site[updates.LIST] = json.dumps(entries).encode()


def copy_program(folder, version=__version__):
    """This program as a user has it, with any version number."""
    source = paths.checkout_root()
    folder.mkdir(parents=True)
    for name in PROGRAM:
        if (source / name).is_dir():
            shutil.copytree(source / name, folder / name, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
        else:
            shutil.copy(source / name, folder / name)
    (folder / "src/we_ip_changer/__init__.py").write_text(f'__version__ = "{version}"\n')
    return folder


def zipped(folder, extra=()):
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as file:
        for path in folder.rglob("*"):
            file.write(path, f"{updates.FOLDER}/{path.relative_to(folder).as_posix()}")
        for name, text in extra:
            file.writestr(name, text)
    return body.getvalue()


def installed_version(root):
    return (root / "src/we_ip_changer/__init__.py").read_text().split('"')[1]


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """The program unpacked from a zip file, with the user's own files beside it."""
    root = copy_program(tmp_path / "installed")
    (root / "data").mkdir()
    (root / "data/router.bin").write_bytes(b"secret")
    monkeypatch.setattr(paths, "checkout_root", lambda: root)
    return root


@pytest.fixture
def newer(tmp_path, site):
    body = zipped(copy_program(tmp_path / "newer", NEW))
    offer(site, entry("v" + NEW, body))
    site[f"https://github.com/{updates.PROJECT}/releases/download/v{NEW}/{updates.FILE}"] = body
    return body


def test_the_newest_finished_release_for_windows_is_found(site):
    offer(
        site, entry("android-v200.0.0", b"x"), entry("v98.0.0", b"x"), entry("v99.0.10", b"xy"),
        entry("v99.0.9", b"x"), entry("v100.0.0", b"x", draft=True), entry("v101.0.0", b"x", digest="md5:1"),
        entry("vnext", b"x"),
    )  # fmt: skip
    found = updates.find()
    assert (found.version, found.size) == ("99.0.10", 2)
    offer(site, entry("v" + __version__, b"x"), entry("v0.0.1", b"x"))
    assert updates.find() is None
    offer(site, entry("v0.0.1", b"x"))  # the program is newer than what is published
    assert updates.find() is None
    offer(site)
    assert updates.find() is None


@pytest.mark.parametrize("reply", [b"", b"{}", b'{"message": "rate limit"}', b"[1]"])
def test_a_strange_reply_is_an_error_a_person_can_read(site, reply):
    site[updates.LIST] = reply
    if reply == b"{}":
        assert updates.find() is None
    else:
        with pytest.raises(AppError):
            updates.find()


def test_github_is_asked_once_a_day(site, monkeypatch):
    assert updates.daily() is None  # unreachable, so it does not count as a look
    offer(site, entry("v" + NEW, b"x"))
    assert updates.daily() == NEW
    assert updates.daily() == NEW
    assert len(site["asked"]) == 2
    now = updates.time.time()
    monkeypatch.setattr(updates.time, "time", lambda: now + updates.DAY + 1)
    offer(site)
    assert updates.daily() is None
    assert len(site["asked"]) == 3


def test_an_update_replaces_the_program_and_nothing_else(installed, newer, emitted):
    (installed / "src/mine.py").write_text("my own change")
    updates.install(updates.find(), emitted)
    assert installed_version(installed) == NEW
    assert (installed / "data/router.bin").read_bytes() == b"secret"
    assert (installed / updates.PREVIOUS / "src/mine.py").exists()
    assert not list(installed.glob(".update-*"))
    assert emitted.keys == ["update_downloading", "update_done"]


def test_an_update_never_brings_its_own_data(tmp_path, installed, site, emitted):
    body = zipped(copy_program(tmp_path / "newer", NEW), [(f"{updates.FOLDER}/data/router.bin", "other")])
    site["file"] = body
    updates.install(updates.Release(NEW, "file", len(body), hashlib.sha256(body).hexdigest()), emitted)
    assert (installed / "data/router.bin").read_bytes() == b"secret"


def test_a_damaged_or_broken_update_changes_nothing(tmp_path, installed, site, emitted):
    broken = copy_program(tmp_path / "broken", NEW)
    (broken / "src/we_ip_changer/cli.py").write_text("this is not Python")
    other = copy_program(tmp_path / "other", "98.0.0")
    good = zipped(copy_program(tmp_path / "good", NEW))
    for body, digest in (
        (zipped(broken), None), (zipped(other), None), (zipped(tmp_path / "nothing"), None),
        (b"not a zip file", None), (good, "0" * 64),
    ):  # fmt: skip
        site["file"] = body
        with pytest.raises(AppError):
            digest = digest or hashlib.sha256(body).hexdigest()
            updates.install(updates.Release(NEW, "file", len(body), digest), emitted)
        assert installed_version(installed) == __version__
        assert not list(installed.glob(".update-*"))


def test_everything_goes_back_when_a_file_is_in_use(installed, newer, emitted, monkeypatch):
    real = os.replace

    def replace(source, target):
        if target == installed / "we-ip.pyw" and updates.PREVIOUS not in str(source):
            raise PermissionError("in use")
        real(source, target)

    monkeypatch.setattr(updates.os, "replace", replace)
    with pytest.raises(AppError) as e:
        updates.install(updates.find(), emitted)
    assert e.value.code == "update_failed"
    assert installed_version(installed) == __version__
    assert all((installed / name).exists() for name in PROGRAM)


def test_no_update_while_the_router_is_in_use(installed, newer, emitted):
    release = updates.find()
    with locks.hold(locks.ROUTER), pytest.raises(AppError) as e:
        updates.install(release, emitted)
    assert e.value.code == "router_busy"
    assert installed_version(installed) == __version__


def test_a_running_watcher_is_restarted(installed, newer, emitted, monkeypatch):
    started = []
    monkeypatch.setattr(watcher, "request_stop", lambda: True)
    monkeypatch.setattr(autostart, "start_now", lambda: started.append(1) or True)
    updates.install(updates.find(), emitted)
    assert started == [1]


def test_a_copy_from_pip_is_told_what_to_do(monkeypatch, emitted):
    monkeypatch.setattr(paths, "checkout_root", lambda: None)
    with pytest.raises(AppError) as e:
        updates.install(updates.Release(NEW, "https://example.com/x.zip", 1, ""), emitted)
    assert "pip install -U https://example.com/x.zip" in str(e.value)


def test_a_git_copy_moves_forward_only_when_nothing_is_lost(tmp_path, installed, monkeypatch, emitted):
    if not shutil.which("git"):
        pytest.skip("git is not installed")

    def git(folder, *args):
        names = "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"
        subprocess.run(["git", "-C", str(folder), *names, *args], check=True, capture_output=True)

    git(installed, "init", "-q")
    git(installed, "add", "src", "we-ip.pyw", "pyproject.toml")
    git(installed, "commit", "-qm", "old")
    server = tmp_path / "server"
    git(tmp_path, "clone", "-q", str(installed), str(server))
    (server / "src/we_ip_changer/__init__.py").write_text(f'__version__ = "{NEW}"\n')
    git(server, "commit", "-qam", "new")
    git(server, "tag", "v" + NEW)
    # Git itself is told that GitHub's address is the folder above.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{server.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"https://github.com/{updates.PROJECT}.git")
    release = updates.Release(NEW, "", 1, "")

    changed = installed / "we-ip.pyw"
    text = changed.read_bytes()
    changed.write_bytes(text + b"# mine\n")
    with pytest.raises(AppError) as e:
        updates.install(release, emitted)
    assert e.value.code == "update_local_changes"
    changed.write_bytes(text)
    updates.install(release, emitted)
    assert installed_version(installed) == NEW
    assert (installed / "data/router.bin").read_bytes() == b"secret"

    git(installed, "reset", "-q", "--hard", "HEAD~1")
    (installed / "own.txt").write_text("x")
    git(installed, "add", "own.txt")
    git(installed, "commit", "-qm", "my own")
    with pytest.raises(AppError) as e:
        updates.install(release, emitted)
    assert e.value.code == "update_failed"
    assert installed_version(installed) == __version__


def test_the_command(installed, newer, capsys, monkeypatch):
    assert cli.main(["update", "--check"]) == cli.EXIT_OK
    assert NEW in capsys.readouterr().out
    monkeypatch.setattr(cli, "interactive", lambda: False)
    assert cli.main(["update"]) == cli.EXIT_ERROR  # nobody said yes
    assert installed_version(installed) == __version__
    assert cli.main(["update", "--yes"]) == cli.EXIT_OK
    assert installed_version(installed) == NEW
