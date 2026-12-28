"""Who uses the network now, as far as the router can tell.

It counts bytes for each way into the home, which is a cable port or the Wi-Fi as a whole, and
never for a single device. So a device is only called busy or quiet where that follows: on a quiet
way everybody is quiet, and on a busy one it must be the only device that is left. What this
computer moved itself is known here, and is taken off first. A device that is cut cannot be the
one, and neither is an access point that only passes on what others use.

`traffic.json` keeps the counts of the last day, each from a moment when the list was open.
"""

import json
from dataclasses import dataclass, field

from we_ip_changer import paths

WIFI = "WIFI"
# Bytes in a second. Four idle devices together were measured at 170 to 1400, and once at 3000.
IDLE, IDLE_EACH = 3000, 500
# The router counts 36 to 85 bytes more for each packet than this computer does, and not in the
# same moment.
HEADER, HEADER_SLACK, SMALL, SLACK = 40, 40, 60, 0.05
NOW = 5, 120  # seconds between two counts that say something about now
RECENT = 75  # a video comes in portions, so what is quiet for some seconds may be busy in a minute
WAIT = 10  # seconds until the second count
PERIODS = (300, 120, 1800), (5 * 3600, 3600, 24 * 3600)  # wanted, and the least and most that will do
KEPT, FINE, COARSE = 24 * 3600, 600, 240  # a day; every count of ten minutes, then one in four minutes
TURN = 2**32  # these counters begin again at zero after this many
LARGEST = 1600  # bytes in one packet


def busy_from(count):
    """From this speed on, somebody among so many devices uses the network. Every device that is
    only connected says something now and then."""
    return IDLE + IDLE_EACH * count


def way(port):
    """"LAN4", or "WIFI" for every network of the router's own, or "" when it is not known."""
    port = port.upper()
    return WIFI if port.startswith("SSID") else port if port.startswith("LAN") else ""


@dataclass(frozen=True)
class Count:
    at: float  # seconds since 1970
    ways: dict  # name: bytes to the devices, bytes from them, and the packets of both
    own: dict  # address of a card in this computer: bytes received and sent


@dataclass(frozen=True)
class Flow:
    down: int
    up: int
    seconds: float
    exact: bool  # otherwise at least this much: the counter may have begun again unseen
    packets: int = 0

    @property
    def speed(self):
        return (self.down + self.up) / self.seconds


@dataclass(frozen=True)
class Use:
    busy: bool | None  # None: somebody on its way is, and nobody can tell who
    speed: float  # of the device, or of all that may be meant
    among: int = 1
    seconds: float = field(default=0, compare=False)  # how long it was measured


@dataclass(frozen=True)
class Usage:
    counts: tuple  # each `Count`, the newest last
    devices: dict  # address: `Use`, where something is known about now
    # Address: when it was last online, last busy, and last on a way that somebody unknown used.
    seen: dict = field(default_factory=dict)

    @property
    def now(self):
        """The count to compare the newest one with, for what goes on now."""
        return next((c for c in self.counts[-2::-1] if NOW[0] <= self.counts[-1].at - c.at <= NOW[1]), None)

    @property
    def recent(self):
        """The counts to compare the newest one with, the latest first."""
        last = self.counts[-1].at
        return [c for c in self.counts[-2::-1] if NOW[0] <= last - c.at <= RECENT] or ([self.now] if self.now else [])

    def lately(self, name, least):
        """What goes on now: the shortest time in which it was at least this fast, or simply the
        shortest."""
        found = [moved for count in self.recent if (moved := flow(count, self.counts[-1], name))]
        return next((moved for moved in found if moved.speed >= least), found[0] if found else None)

    def flow(self, name, since):
        return flow(since, self.counts[-1], name) if since else None

    def since(self, wanted, least, most):
        """The older count that comes closest to this many seconds, or None."""
        last = self.counts[-1].at
        fitting = [c for c in self.counts if least <= last - c.at <= most]
        return min(fitting, key=lambda c: abs(last - c.at - wanted), default=None)


def flow(old, new, name):
    """What went through between two counts. None for a way that one of them does not have."""
    if name not in old.ways or name not in new.ways or new.at <= old.at:
        return None
    before, after = old.ways[name], new.ways[name]
    if after[2] < before[2] or after[3] < before[3]:  # the router was started again
        return Flow(after[0], after[1], new.at - old.at, False, after[2] + after[3])
    moved, exact = [], True
    for n in (0, 1):
        size = (after[n] - before[n]) % TURN
        # So few packets could not have carried another whole turn of the counter.
        exact = exact and size + TURN > (after[n + 2] - before[n + 2]) * LARGEST
        moved.append(size)
    return Flow(*moved, new.at - old.at, exact, sum(after[2:]) - sum(before[2:]))


def _own_speed(old, new, key):
    before, after = old.own.get(key), new.own.get(key)
    if not before or not after or after[0] < before[0] or after[1] < before[1]:
        return None
    return (sum(after) - sum(before)) / (new.at - old.at)


def judge(old, new, devices, own, cut=(), hubs=()):
    """A `Use` for each device that is online, where it follows from the counts. Those that are
    `cut` use nothing. `hubs` connect others, and only count where nobody else is left: then the
    router does not see who is behind them."""
    ways, found = {}, {}
    for device in devices:
        if device.active and way(device.port):
            ways.setdefault(way(device.port), []).append(device.key)
    for name, keys in ways.items():
        total = flow(old, new, name)
        if not total:
            continue
        mine = {key: _own_speed(old, new, key) for key in keys if key in own}
        known = sum(speed or 0 for speed in mine.values())
        packets = min(total.packets / total.seconds, known / SMALL)  # no more than its own can be
        slack = known * SLACK + packets * HEADER_SLACK
        if None in mine.values() or known > total.speed + slack + busy_from(1):  # more than came through at all
            mine, known, slack, packets = {}, 0, 0, 0
        found |= {key: Use(speed >= busy_from(1), speed, 1, total.seconds) for key, speed in mine.items()}
        left = [key for key in keys if key not in mine]
        able = [key for key in left if key not in cut]
        able = [key for key in able if key not in hubs] or able
        # All of them say something now and then, also those that cannot be the one.
        rest, limit = max(total.speed - known - packets * HEADER, 0), busy_from(len(left))
        if rest >= limit + slack:
            found |= {key: Use(True if len(able) == 1 else None, rest, len(able), total.seconds) for key in able}
        elif rest < limit and slack < limit:
            found |= {key: Use(False, rest, 1, total.seconds) for key in left}
    return found


def judge_lately(usage, devices, own, cut=(), hubs=()):
    """The same for the last minute: who was busy in any part of it up to now is. Somebody who has
    left meanwhile may have been the one, so then only the shortest time counts."""
    found, gone = {}, max((usage.seen[d.key][0] for d in devices if not d.active and d.key in usage.seen), default=0)
    for number, old in enumerate(usage.recent):
        if number and gone >= old.at:
            break
        for key, use in judge(old, usage.counts[-1], devices, own, cut, hubs).items():
            if key not in found or found[key].busy is False and use.busy is not False:
                found[key] = use
    return found


def _file():
    return paths.data_dir() / "traffic.json"


def _load(router):
    """Nothing that cannot be lost, so damage and another router only mean a new beginning."""
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
        if saved["router"] != router:
            return [], {}
        counts = [Count(float(at), {k: tuple(map(int, v)) for k, v in ways.items()},
                        {k: tuple(map(int, v)) for k, v in own.items()})
                  for at, ways, own in saved["counts"]]  # fmt: skip
        if any(len(v) != 4 for c in counts for v in c.ways.values()):
            return [], {}
        seen = {k: (float(times[0]), *(at and float(at) for at in (*times[1:3], None, None)[:2])) for k, times in saved["seen"].items()}
        return counts, seen
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return [], {}


def _thin(counts):
    """Enough for the last minutes and for the last hours, in a small file. Nothing from later than
    the newest one, which is there after the clock was set back."""
    last, kept = counts[-1].at, []
    for count in counts:
        age = last - count.at
        if 0 <= age <= FINE or age <= KEPT and age > 0 and (not kept or count.at - kept[-1].at >= COARSE):
            kept.append(count)
    return kept


def note(count, router, devices, own, cut=(), hubs=()):
    """Add a count to those from before, and say what follows for these devices."""
    counts, seen = _load(router)
    counts = _thin([*counts, count])
    usage = Usage(tuple(counts), {}, seen)
    uses = judge_lately(usage, devices, own, cut, hubs)
    for device in devices:
        if device.active:
            _, busy, shared = seen.get(device.key, (0, None, None))
            if use := uses.get(device.key):
                busy, shared = count.at if use.busy else busy, count.at if use.busy is None else shared
            seen[device.key] = count.at, busy, shared
    seen = {k: v for k, v in seen.items() if count.at - v[0] < 90 * 24 * 3600}
    paths.write_atomic(_file(), json.dumps({
        "router": router, "counts": [[c.at, c.ways, c.own] for c in counts], "seen": seen,
    }).encode())  # fmt: skip
    return Usage(usage.counts, uses, seen)
