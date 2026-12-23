"""Icons in the Start menu and on the desktop that open the window with one click."""

import ctypes
import subprocess
import sys
from pathlib import Path

from we_ip_changer import i18n, paths
from we_ip_changer.errors import AppError

NAME = "WE IP Changer.lnk"
ICON = Path(__file__).parent / "assets" / "icon.ico"
DESKTOP, PROGRAMS = 0x10, 0x02  # Windows' numbers for the two folders
# Windows' own interfaces for shortcuts: their ids, and the places of their functions. The
# simpler script object (WScript.Shell) cannot save into a folder with an Arabic name.
SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
LINK_W = "{000214F9-0000-0000-C000-000000000046}"
PERSIST_FILE = "{0000010B-0000-0000-C000-000000000046}"
QUERY, RELEASE, SAVE = 0, 2, 6
SET_ABOUT, SET_FOLDER, SET_ARGUMENTS, SET_ICON, SET_TARGET = 7, 9, 11, 17, 20


def supported():
    return sys.platform == "win32"


def files():
    """Where the icons belong. The desktop may have been moved, so Windows is asked."""
    if not supported():
        raise AppError("shortcut_unsupported")
    found = []
    for folder in (PROGRAMS, DESKTOP):
        buffer = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(None, folder, None, 0, buffer)
        if buffer.value:
            found.append(Path(buffer.value) / NAME)
    return found


def exist():
    return all(f.is_file() for f in files())


def create():
    """Also repairs icons that point to a place the program has moved away from."""
    target, *arguments = paths.background_command("gui")
    folder = Path(arguments[0]).parent if paths.checkout_root() else Path.home()
    for link in files():
        try:
            _save(link, target, subprocess.list2cmdline(arguments), folder)
        except OSError as e:
            raise AppError("shortcut_failed", problem=e) from None


def _save(link, target, arguments, folder):
    def call(this, place, *values):
        """Every interface starts with a table of its functions; failures raise OSError."""
        table = ctypes.cast(this, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        kinds = [ctypes.c_int if isinstance(v, int) else ctypes.c_wchar_p if isinstance(v, str)
                 else ctypes.c_void_p for v in values]  # fmt: skip
        result = ctypes.c_ulong if place == RELEASE else ctypes.HRESULT
        return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *kinds)(table[place])(this, *values)

    ole = ctypes.OleDLL("ole32")

    def guid(value):
        found = (ctypes.c_byte * 16)()
        ole.CLSIDFromString(ctypes.c_wchar_p(value), found)
        return found

    ctypes.windll.ole32.CoInitialize(None)
    made, file = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        ole.CoCreateInstance(guid(SHELL_LINK), None, 1, guid(LINK_W), ctypes.byref(made))
        call(made, SET_TARGET, str(target))
        call(made, SET_ARGUMENTS, arguments)
        call(made, SET_FOLDER, str(folder))
        call(made, SET_ICON, str(ICON), 0)
        call(made, SET_ABOUT, i18n.text("app_description"))
        call(made, QUERY, guid(PERSIST_FILE), ctypes.byref(file))
        call(file, SAVE, str(link), 1)
    finally:
        for interface in (file, made):
            if interface:
                call(interface, RELEASE)
        ctypes.windll.ole32.CoUninitialize()


def remove():
    for link in files():
        link.unlink(missing_ok=True)
