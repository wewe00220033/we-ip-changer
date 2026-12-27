"""Locks between processes. Windows releases them by itself if a program crashes."""

import contextlib
import os
import sys

from we_ip_changer import paths
from we_ip_changer.errors import AppError

ROUTER, WATCHER = "router", "watcher"  # the router accepts one admin; one watcher is enough

if sys.platform == "win32":
    import msvcrt

    def _try(fd):
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
else:
    import fcntl

    def _try(fd):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextlib.contextmanager
def hold(name, wait=lambda: False):
    """`wait` is called while somebody else holds it, and says whether to try again."""
    path = paths.data_dir() / f"{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        while True:
            try:
                _try(fd)
                break
            except OSError:
                if not wait():
                    raise AppError(f"{name}_busy") from None
        yield
    finally:
        os.close(fd)


def is_held(name):
    try:
        with hold(name):
            return False
    except AppError:
        return True
