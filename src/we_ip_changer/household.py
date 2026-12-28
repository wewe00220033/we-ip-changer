"""What this computer remembers about the devices at home, in small files.

`devices.json` holds the user's own choices: names, protected devices. `cuts.json` holds what is
under way, so that the watcher and the next start of the program know what is left to do.
`dns-before.json` has the DNS of the home from before a protective one was chosen.
`hours.json` says what the clock was when the daily hours were written to the router.
`wifi-open.json` is there while the Wi-Fi is open to everybody, with the lists to bring back.
"""

import functools
import json
import threading
from dataclasses import asdict, dataclass, field, replace

from we_ip_changer import labels, paths
from we_ip_changer.devices import WifiList, unmarked
from we_ip_changer.errors import AppError


_turn = threading.RLock()


def _alone(change):
    """The window changes these files while the list behind it is being read again. Each change
    reads the file first, so two of them must not overlap."""
    @functools.wraps(change)
    def one_at_a_time(*args, **kwargs):
        with _turn:
            return change(*args, **kwargs)

    return one_at_a_time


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
    heard: dict = field(default_factory=dict)  # address: its label on the router, last time
    unsent: tuple = ()  # the name changed here, and the router does not know yet
    hubs: tuple = ()  # access points and the like, which only connect other devices


def book():
    """Damage is reported and never read as an empty list: that would drop the protection."""
    path = _devices_file()
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        # Older versions did not write the last ones.
        lists = saved["protected"], saved["known"], saved.get("hidden", ()), saved.get("fresh", ())
        return Book(dict(saved["names"]), *map(tuple, lists),
                    dict(saved.get("heard", {})), tuple(saved.get("unsent", ())), tuple(saved.get("hubs", ())))  # fmt: skip
    except FileNotFoundError:
        return Book({})
    except (ValueError, KeyError, TypeError):
        raise AppError("devices_file_damaged", path=path) from None


def _save(changed):
    _write(_devices_file(), asdict(changed))


@_alone
def rename(keys, name):
    """An empty name brings back the one from the router."""
    old = book()
    names = {k: v for k, v in old.names.items() if k not in keys}
    if name := " ".join(unmarked(name).split()):
        names |= dict.fromkeys(keys, name)
    hidden = tuple(k for k in old.hidden if k not in keys) if name else old.hidden
    fresh = tuple(k for k in old.fresh if k not in keys)
    changed = [k for k in keys if names.get(k) != old.names.get(k)]
    _save(replace(old, names=names, hidden=hidden, fresh=fresh, unsent=_with(old.unsent, changed)))


def _with(keys, more):
    return tuple(dict.fromkeys((*keys, *more)))


def _guarded(names, protected):
    """With everyone who has the same name as one of these: they are one person."""
    people = {names[k].casefold() for k in protected if k in names}
    return {*protected, *(k for k, name in names.items() if name.casefold() in people)}


@_alone
def hear(found, own=()):
    """Take over the names that were given on the phone. `found` has the devices that the router
    knows, by their addresses. A name that changed here and is still `unsent` stays. No name from the router
    ever ends a protection: who was protected only as part of a person is then protected itself."""
    old = book()
    names, heard, unsent = dict(old.names), dict(old.heard), list(old.unsent)
    for key, device in found.items():
        label = device.label
        if key in unsent or heard.get(key) == label:
            continue
        name = labels.read(label)
        if name:
            names[key] = name
        elif name == "":
            names.pop(key, None)
        elif key in names:
            if label in ("", device.host) or key not in heard:  # the router forgot it, or never knew
                unsent.append(key)
                continue
            names[key] = label  # typed on the router's own page
        heard[key] = label
    now, base = {k for k in names if names[k] != old.names.get(k)}, {*old.protected, *own}
    lost = _guarded(old.names, base) - _guarded(names, base)
    changed = replace(old, names=names, heard=heard, unsent=tuple(unsent), protected=_with(old.protected, sorted(lost)),
                      hidden=tuple(k for k in old.hidden if k not in now))  # fmt: skip
    if changed != old:
        _save(changed)


@_alone
def told(key, name, label):
    """The router has this label now, and nothing is left to send, unless the name changed again."""
    old = book()
    if old.names.get(key) == name:
        _save(replace(old, heard=old.heard | {key: label}, unsent=tuple(k for k in old.unsent if k != key)))


@_alone
def protect(keys, on):
    old = book()
    protected = [k for k in old.protected if k not in keys] + (list(keys) if on else [])
    _save(replace(old, protected=tuple(protected)))


@_alone
def mark_hub(keys, on):
    """This device only connects others."""
    old = book()
    _save(replace(old, hubs=(*(k for k in old.hubs if k not in keys), *(keys if on else ()))))


@_alone
def forget(keys):
    """Take devices off the list, with their names and protection. A device that comes back
    counts as a new one."""
    old, keys = book(), frozenset(keys)
    groups = old.protected, old.known, old.hidden, old.fresh, old.hubs
    protected, known, hidden, fresh, hubs = (tuple(k for k in group if k not in keys) for group in groups)
    names = {k: v for k, v in old.names.items() if k not in keys}
    unsent = _with(old.unsent, sorted(k for k in keys if k in old.names))
    _save(Book(names, protected, known, (*hidden, *sorted(keys)), fresh, old.heard, unsent, hubs))


@_alone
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


@_alone
def greet():
    """The user has seen the new devices."""
    if (old := book()).fresh:
        _save(replace(old, fresh=()))


def handover(own=()):
    """The user's choices, for the app on a phone. This computer needs no protection here, but on
    the phone it does. Nothing else is told: not which other devices have been seen."""
    now = book()
    guarded = dict.fromkeys((*now.protected, *(key for key in own if key in now.known)))
    return {"v": 1, "names": now.names, "protected": list(guarded), "hubs": list(now.hubs)}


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


@_alone
def note_due(moment):
    now = cuts()
    if moment != now.due:
        _write(_cuts_file(), asdict(Cuts(moment, now.own_since)))


@dataclass(frozen=True)
class Hours:
    """Daily hours stay on the router, and its clock has no summer time. These notes tell which
    hours the user meant when the clocks here change."""

    utc: int | None = None  # minutes that this computer was ahead of UTC when it last looked
    seen: dict = field(default_factory=dict)  # address: hours on the router, and minutes to add to them then


def _hours_file():
    return paths.data_dir() / "hours.json"


def hours():
    """Damage only means "nothing known": the hours that are found next count as the right ones."""
    try:
        saved = json.loads(_hours_file().read_text(encoding="utf-8"))
        return Hours(int(saved["utc"]), {key: (str(there), int(zone)) for key, (there, zone) in saved["seen"].items()})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return Hours()


@_alone
def note_hours(new):
    if new != hours() and (new.seen or _hours_file().exists()):
        _write(_hours_file(), asdict(new))


@_alone
def note_own(since):
    now = cuts()
    if since != now.own_since:
        _write(_cuts_file(), asdict(Cuts(now.due, since)))
