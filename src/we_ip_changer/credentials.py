"""Router login encrypted with Windows DPAPI, readable only by this Windows user.

DPAPI calls adapted from we-quota-monitor (MIT, (c) 2026 WE Quota Monitor Contributors).
Unlike the original there is no plain-text fallback: if encryption fails, nothing is saved.
"""

import ctypes
import json
import sys
from dataclasses import asdict, dataclass, field

from we_ip_changer import paths
from we_ip_changer.errors import AppError

MAGIC = b"DPAPI1:"
UI_FORBIDDEN = 0x1


@dataclass(frozen=True)
class Credentials:
    model: str
    host: str
    user: str
    password: str = field(repr=False)
    fingerprint: str


def path():
    return paths.data_dir() / "router.bin"


def _dpapi(data, protect):
    if sys.platform != "win32":
        raise AppError("needs_windows")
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


def save(credentials):
    paths.write_atomic(path(), MAGIC + _dpapi(json.dumps(asdict(credentials)).encode(), True))


def load():
    try:
        raw = path().read_bytes()
    except FileNotFoundError:
        raise AppError("not_set_up") from None
    try:
        if not raw.startswith(MAGIC):
            raise ValueError
        return Credentials(**json.loads(_dpapi(raw[len(MAGIC) :], False)))
    except (AppError, ValueError, TypeError):
        raise AppError("credentials_unreadable") from None


def exist():
    return path().is_file()


def forget():
    existed = exist()
    path().unlink(missing_ok=True)
    return existed
