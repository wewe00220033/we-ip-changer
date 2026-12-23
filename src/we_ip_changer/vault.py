"""Keeps secrets in files. On Windows they are encrypted with DPAPI, so only this Windows
user can read them. Elsewhere the file is readable by its owner only, like an SSH key.

DPAPI calls adapted from we-quota-monitor (MIT, (c) 2026 WE Quota Monitor Contributors).
Unlike the original there is no plain fallback on Windows: if encryption fails, nothing is saved.
"""

import ctypes
import sys

from we_ip_changer.errors import AppError

ENCRYPTED, PLAIN = b"DPAPI1:", b"PLAIN1:"
UI_FORBIDDEN = 0x1


def encrypts():
    return sys.platform == "win32"


def seal(data):
    return ENCRYPTED + _dpapi(data, True) if encrypts() else PLAIN + data


def unseal(raw):
    """Raises ValueError for anything that `seal` did not make on this kind of system."""
    mark = ENCRYPTED if encrypts() else PLAIN
    if not raw.startswith(mark):
        raise ValueError("not sealed on this system")
    data = raw[len(mark) :]
    return _dpapi(data, False) if encrypts() else data


def _dpapi(data, protect):
    import ctypes.wintypes as wt

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    call.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, wt.DWORD, ctypes.POINTER(Blob)]  # fmt: skip
    call.restype = wt.BOOL
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p

    buf = ctypes.create_string_buffer(data, len(data))
    source = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    if not call(source, None, None, None, None, UI_FORBIDDEN, result):
        raise AppError("encryption_failed", number=ctypes.get_last_error())
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        free(ctypes.cast(result.pbData, ctypes.c_void_p))
