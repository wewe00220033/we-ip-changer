"""What this computer remembers about the devices at home, in small files.

`devices.json` holds the user's own choices: names, protected devices. `cuts.json` holds what is
under way, so that the watcher and the next start of the program know what is left to do.
`dns-before.json` has the DNS of the home from before a protective one was chosen.
`wifi-open.json` is there while the Wi-Fi is open to everybody, with the lists to bring back.
"""

import json
from dataclasses import asdict, dataclass, replace

from we_ip_changer import paths
from we_ip_changer.devices import WifiList, unmarked
from we_ip_changer.errors import AppError


def _devices_file():
    return paths.data_dir() / "devices.json"


def _cuts_file():
    return paths.data_dir() / "cuts.json"


def keep_wifi_lists(lists):
    """The lists as they were before a change, to type them in again if a router loses them."""
    _write(paths.data_dir() / "wifi-lists.json", [asdict(one) for one in lists])


@dataclass(frozen=True)
class WifiOpen:
    lists: tuple  # each `WifiList` that let in only its own devices before
    until: float | None = None  # when it should again, in seconds since 1970


def _wifi_file():
    return paths.data_dir() / "wifi-open.json"


def wifi_open():
    """None while the lists are in use, or when somebody else turned them off. Damage counts as
    None too: the router usually keeps the lists itself."""
    try:
        saved = json.loads(_wifi_file().read_text(encoding="utf-8"))
        lists = (WifiList(**{**one, "entries": tuple(one["entries"])}) for one in saved["lists"])
        until = saved["until"]
        return WifiOpen(tuple(lists), None if until is None else float(until))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def note_wifi_open(lists, until=None):
    """Without any lists, the Wi-Fi is no longer open."""
    if lists:
        _write(_wifi_file(), {"lists": [asdict(one) for one in lists], "until": until})
    else:
        _wifi_file().unlink(missing_ok=True)


def _dns_file():
    return paths.data_dir() / "dns-before.json"


def dns_before():
    """What the router told the home before a protective DNS was chosen: two addresses, none when
    the router chose by itself, and None when that is not known here."""
    try:
        saved = json.loads(_dns_file().read_text(encoding="utf-8"))["servers"]
        return tuple(map(str, saved)) if len(saved) in (0, 2) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def note_dns_before(servers):
    _write(_dns_file(), {"servers": servers})


def _write(path, value):
    paths.write_atomic(path, json.dumps(value, ensure_ascii=False, indent=1).encode())


@dataclass(frozen=True)
class Book:
    names: dict  # address: the user's own name for it
    protected: tuple = ()
    known: tuple = ()  # every address ever seen
    hidden: tuple = ()  # taken off the list, until the device comes back
    fresh: tuple = ()  # seen for the first time, and the user has not said "I know them" yet


def book():
    """Damage is reported and never read as an empty list: that would drop the protection."""
    path = _devices_file()
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        # Older versions did not write the last ones.
        lists = saved["protected"], saved["known"], saved.get("hidden", ()), saved.get("fresh", ())
        return Book(dict(saved["names"]), *map(tuple, lists))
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
    if name := " ".join(unmarked(name).split()):
        names |= dict.fromkeys(keys, name)
    hidden = tuple(k for k in old.hidden if k not in keys) if name else old.hidden
    fresh = tuple(k for k in old.fresh if k not in keys)
    _save(replace(old, names=names, hidden=hidden, fresh=fresh))


def protect(keys, on):
    old = book()
    protected = [k for k in old.protected if k not in keys] + (list(keys) if on else [])
    _save(replace(old, protected=tuple(protected)))


def forget(keys):
    """Take devices off the list, with their names and protection. A device that comes back
    counts as a new one."""
    old, keys = book(), frozenset(keys)
    groups = old.protected, old.known, old.hidden, old.fresh
    protected, known, hidden, fresh = (tuple(k for k in group if k not in keys) for group in groups)
    names = {k: v for k, v in old.names.items() if k not in keys}
    _save(Book(names, protected, known, (*hidden, *sorted(keys)), fresh))


def meet(keys, online=(), own=()):
    """Remember these devices, compared with the list from last time. Returns those that nobody
    has seen before, which stay marked until `greet`. The first time all are, so none counts, and
    neither does this computer. One that the router forgets before the user has seen it is
    forgotten here too, and would be new again."""
    old = book()
    hidden = tuple(k for k in old.hidden if k not in online)
    new = [k for k in keys if k not in old.known and k not in hidden]
    known = tuple(k for k in (*old.known, *new) if k in keys or k not in old.fresh)
    waiting = (*old.fresh, *new) if old.known else ()
    fresh = tuple(k for k in waiting if k in keys and k not in own and k not in old.names)
    changed = replace(old, known=known, hidden=hidden, fresh=fresh)
    if changed != old:
        _save(changed)
    return frozenset(fresh).difference(old.fresh)


def greet():
    """The user has seen the new devices."""
    if (old := book()).fresh:
        _save(replace(old, fresh=()))


def handover(own=()):
    """The user's choices, for the app on a phone. This computer needs no protection here, but on
    the phone it does. Nothing else is told: not which other devices have been seen."""
    now = book()
    guarded = dict.fromkeys((*now.protected, *(key for key in own if key in now.known)))
    return {"v": 1, "names": now.names, "protected": list(guarded)}


def strangers():
    """How many new devices wait for the user. Never a reason to fail."""
    try:
        return len(book().fresh)
    except (AppError, OSError):
        return 0


@dataclass(frozen=True)
class Cuts:
    """Times are seconds since 1970."""

    due: float | None = None  # when the first ended rule can be deleted
    own_since: float | None = None  # this computer's internet was cut on purpose


def cuts():
    """Unlike the names this can be found out again, so damage only means "nothing known"."""
    try:
        saved = json.loads(_cuts_file().read_text(encoding="utf-8"))
        return Cuts(saved["due"], saved.get("own_since"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return Cuts()


def note_due(moment):
    now = cuts()
    if moment != now.due:
        _write(_cuts_file(), asdict(Cuts(moment, now.own_since)))


def note_own(since):
    now = cuts()
    if since != now.own_since:
        _write(_cuts_file(), asdict(Cuts(now.due, since)))
