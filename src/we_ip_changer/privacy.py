"""Takes private values out of text that may leave this computer: the steps that somebody copies
into a comment, a report on GitHub, and the watcher's log file.

On the screen everything stays readable. An address becomes [IP-1], and the same address gets the
same number again, so that a reader still sees whether it changed.
"""

import ipaddress
import logging
import re
from pathlib import Path

from we_ip_changer import credentials, household, paths
from we_ip_changer.errors import AppError

_MAC = re.compile(r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])")
_BARE_MAC = re.compile(r"(?<![0-9A-Za-z])(?=[0-9A-Fa-f]*[0-9])[0-9A-Fa-f]{12}(?![0-9A-Za-z])")
_IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.]*\d)")
_IPV6 = re.compile(r"(?<![0-9A-Za-z:.])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![0-9A-Za-z:])")
_names = set()  # of the devices, as far as this process has seen them


def learn(names):
    """Names of devices are often names of people."""
    _names.update(name for name in names if len(name or "") > 1)


def _secrets():
    """The login, which no text should ever contain. Looked up again each time: it may be new."""
    try:
        yield credentials.load().password
    except (AppError, OSError):
        return


def _known_names():
    try:
        kept = household.book().names.values()
    except (AppError, OSError):
        kept = ()
    return _names.union(kept)


def _folders():
    """Paths usually contain the name of the Windows user."""
    for folder, shown in ((paths.data_dir(), "[data]"), (Path.home(), "[home]")):
        path = str(folder)
        for written in (path.replace("\\", "\\\\"), path, path.replace("\\", "/")):
            yield written, shown


class Cleaner:
    """Keep one for each text, or for each log: the numbers of the addresses belong to it."""

    def __init__(self):
        self._numbers = {}

    def clean(self, value):
        value = str(value)
        for secret in _secrets():
            if secret:
                value = value.replace(secret, "[password]")
        for folder, shown in _folders():
            value = re.sub(re.escape(folder), lambda _, shown=shown: shown, value, flags=re.I)
        value = _BARE_MAC.sub("[MAC]", _MAC.sub("[MAC]", value))
        value = _IPV6.sub(self._address, _IPV4.sub(self._address, value))
        # The longest first, or "Mona" would leave the rest of "Mona's TV" behind.
        for name in sorted(_known_names(), key=len, reverse=True):
            value = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "[device]", value)
        return value

    def _address(self, found):
        try:
            address = ipaddress.ip_address(found[0])
        except ValueError:
            return found[0]  # a time, a version number and the like
        # Every home has the same addresses inside, and they tell which router was meant.
        if address.version == 4 and any(address in home for home in _INSIDE):
            return found[0]
        number = self._numbers.setdefault(address, len(self._numbers) + 1)
        return f"[IP-{number}]"


_INSIDE = [
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "0.0.0.0/32")
]  # fmt: skip


def clean(value):
    return Cleaner().clean(value)


class LogFormatter(logging.Formatter):
    """Cleans the finished line, so an unexpected error with its traceback is covered too."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._cleaner = Cleaner()

    def format(self, record):
        return self._cleaner.clean(super().format(record))


def clean_file(path):
    """For a log that an earlier version wrote."""
    try:
        old = path.read_text(encoding="utf-8", errors="replace")
        if (new := clean(old)) != old:
            paths.write_atomic(path, new.encode())
    except FileNotFoundError:
        pass
