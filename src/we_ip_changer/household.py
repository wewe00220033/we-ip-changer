"""What this computer remembers about the devices at home, in two files.

`devices.json` holds the user's own choices: names, protected devices. `cuts.json` holds what is
under way, so that the watcher and the next start of the program know what is left to do.
"""

import json
from dataclasses import asdict, dataclass

from we_ip_changer import paths
from we_ip_changer.errors import AppError


def _devices_file():
    return paths.data_dir() / "devices.json"


def _cuts_file():
    return paths.data_dir() / "cuts.json"


def _write(path, value):
    paths.write_atomic(path, json.dumps(value, ensure_ascii=False, indent=1).encode())


@dataclass(frozen=True)
class Book:
    names: dict  # address: the user's own name for it
    protected: tuple = ()
    known: tuple = ()  # every address ever seen


def book():
    """Damage is reported and never read as an empty list: that would drop the protection."""
    path = _devices_file()
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return Book(dict(saved["names"]), tuple(saved["protected"]), tuple(saved["known"]))
    except FileNotFoundError:
        return Book({})
    except (ValueError, KeyError, TypeError):
        raise AppError("devices_file_damaged", path=path) from None


def _save(changed):
    _write(_devices_file(), asdict(changed))


def rename(keys, name):
    """An empty name brings back the one from the router."""
    old = book()
    names = {k: v for k, v in old.names.items() if k not in keys}
    if name := " ".join(name.split()):
        names |= dict.fromkeys(keys, name)
    _save(Book(names, old.protected, old.known))


def protect(keys, on):
    old = book()
    protected = [k for k in old.protected if k not in keys] + (list(keys) if on else [])
    _save(Book(old.names, tuple(protected), old.known))


def meet(keys):
    """Remember these devices. Returns the new ones, except the first time, when all are."""
    old = book()
    new = [k for k in keys if k not in old.known]
    if new:
        _save(Book(old.names, old.protected, (*old.known, *new)))
    return frozenset(new) if old.known else frozenset()


@dataclass(frozen=True)
class Line:
    """The internet of the whole home was cut on purpose. Times are seconds since 1970."""

    since: float
    until: float | None


@dataclass(frozen=True)
class Cuts:
    due: float | None = None  # when the first ended rule can be deleted
    line: Line | None = None


def cuts():
    """Unlike the names this can be found out again, so damage only means "nothing known"."""
    try:
        saved = json.loads(_cuts_file().read_text(encoding="utf-8"))
        line = saved["line"]
        return Cuts(saved["due"], Line(line["since"], line["until"]) if line else None)
    except (OSError, ValueError, KeyError, TypeError):
        return Cuts()


def note_due(moment):
    now = cuts()
    if moment != now.due:
        _write(_cuts_file(), asdict(Cuts(moment, now.line)))


def note_line(line):
    now = cuts()
    if line != now.line:
        _write(_cuts_file(), asdict(Cuts(now.due, line)))
