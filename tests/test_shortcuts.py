"""The icons really are made by Windows, in folders of the test instead of the user's own."""

import os
import subprocess
import sys

import pytest

from we_ip_changer import cli, i18n, paths, shortcuts
from we_ip_changer.errors import AppError


def test_icon_file_is_a_windows_icon_with_every_size():
    data = shortcuts.ICON.read_bytes()
    assert data[:4] == b"\0\0\1\0"
    sizes = {data[6 + 16 * i] or 256 for i in range(data[4])}
    assert {16, 32, 48, 256} <= sizes
    assert shortcuts.ICON.with_suffix(".png").read_bytes().startswith(b"\x89PNG")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_icons_open_the_window(tmp_path, monkeypatch, capsys):
    links = [tmp_path / "Start Menu" / shortcuts.NAME, tmp_path / "سطح المكتب" / shortcuts.NAME]
    for link in links:
        link.parent.mkdir()
    monkeypatch.setattr(shortcuts, "files", lambda: links)
    i18n.set_language("ar")
    assert not shortcuts.exist()
    assert cli.main(["shortcut", "on"]) == cli.EXIT_OK
    assert shortcuts.exist()
    script = ("$l = (New-Object -ComObject WScript.Shell).CreateShortcut($env:L);"
              "$l.TargetPath; $l.Arguments; $l.IconLocation; $l.WorkingDirectory")  # fmt: skip
    shown = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                           env=os.environ | {"L": str(links[0])}).stdout.splitlines()  # fmt: skip
    target, *arguments = paths.background_command("gui")
    assert shown[0].lower() == target.lower() and "pythonw" in shown[0].lower()
    assert shown[1] == subprocess.list2cmdline(arguments)
    assert shown[2].lower().startswith(str(shortcuts.ICON).lower())
    assert shown[3].lower() == str(paths.checkout_root()).lower()
    assert links[1].read_bytes() == links[0].read_bytes() or links[1].stat().st_size > 500
    assert cli.main(["shortcut", "off"]) == cli.EXIT_OK
    assert not any(link.exists() for link in links)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_failure_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(shortcuts, "files", lambda: [tmp_path / "missing" / shortcuts.NAME])
    with pytest.raises(AppError) as e:
        shortcuts.create()
    assert e.value.code == "shortcut_failed"


def test_elsewhere(monkeypatch):
    monkeypatch.setattr(shortcuts.sys, "platform", "linux")
    assert not shortcuts.supported()
    assert cli.main(["shortcut", "on"]) == cli.EXIT_ERROR
