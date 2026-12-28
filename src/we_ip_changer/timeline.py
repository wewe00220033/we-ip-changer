"""When each device was at home, as far as anybody has seen it.

There are two sources, and nothing runs for them while the program is closed:
- The router keeps a log by itself, day and night. It says when a device joined or left the
  router's own Wi-Fi, but nothing about cables or a second access point. It has room for some
  hours, so every look takes what is new and adds it to `presence.json`.
- Whenever the list is open, each device is seen online or away, and busy where that is certain.

What neither of them covers stays unknown, and is shown as that.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from we_ip_changer import paths

BLIP = 120  # seconds. Phones leave the Wi-Fi for some seconds every few minutes, all day long
TOGETHER = 120  # looks that follow each other so closely are one
KEPT = 31 * 24 * 3600
MOST = 300  # times that are kept for one device, for each source
AWAY, ONLINE, BUSY = 0, 1, 2
UNSET = timedelta(days=366)  # a line that is older than this is from before the clock was set


@dataclass(frozen=True)
class Presence:
    """All times are in seconds since 1970, and all lists have the oldest first."""

    now: float
    covered: tuple = ()  # (from, to): when the log is known
    joined: dict = field(default_factory=dict)  # address: (from, to) on the router's Wi-Fi
    seen: dict = field(default_factory=dict)  # address: (from, to, AWAY, ONLINE or BUSY)

    @property
    def fresh(self):
        """Is the log known up to now?"""
        return bool(self.covered) and self.now - self.covered[-1][1] <= TOGETHER

    def since(self, key):
        """(when it joined the router's Wi-Fi, whether that was even earlier), while it is on it."""
        times = self.joined.get(key)
        if not times or not self.fresh or times[-1][1] < self.covered[-1][1]:
            return None
        return times[-1][0], times[-1][0] <= self.covered[-1][0]

    def left(self, key):
        """When it left the router's Wi-Fi for the last time, or None."""
        times = self.joined.get(key)
        return times[-1][1] if times and self.fresh and not self.since(key) else None

    def met(self, key):
        """When it was last seen online, or None."""
        return next((end for _, end, state in reversed(self.seen.get(key, ())) if state != AWAY), None)

    def times(self, key):
        """(from, to, whether it was on the router's Wi-Fi or None when nobody knows), the oldest
        first and without a gap."""
        found, last = [], None
        for begin, end in self.covered:
            if last is not None:
                found.append((last, begin, None))
            for on, off in self.joined.get(key, ()):
                on, off = max(on, begin), min(off, end)
                if on < off:
                    if on > begin:
                        found.append((begin, on, False))
                    found.append((on, off, True))
                    begin = off
            if begin < end:
                found.append((begin, end, False))
            last = end
        return found


def read(lines, now, here):
    """What a log says: the times that it covers, and for each address when it was there.

    `lines` are (router's time, address or None, whether it joined), the oldest first. `now` is
    the router's time, which is `here` for this computer. The router begins in an old year after
    a restart, until it knows the time; those lines are moved to where they belong."""
    parts, shift, newer, raw = [[]], None, now, now
    for at, key, joins in reversed(lines):
        early = now - at > UNSET
        if early and (shift is None or at > raw):
            if shift is not None:  # started twice before it knew the time
                parts.append([])
            shift = newer - at
        elif not early and shift is not None:
            parts.append([])
            shift = None
        raw, newer = at, min(at + (shift or timedelta()), newer)
        parts[-1].append((here - (now - newer).total_seconds(), key, joins))
    covered, there = [], {}
    for n, part in enumerate(reversed(parts)):
        if not part:
            continue
        begin, end = part[-1][0], here if n == len(parts) - 1 else part[0][0]
        covered.append((begin, end))
        open_since, met = {}, set()
        for at, key, joins in reversed(part):
            if not key:
                continue
            if joins:
                open_since.setdefault(key, at)
            elif key in open_since or n == 0 and key not in met:  # it was there before the log begins
                there.setdefault(key, []).append((open_since.pop(key, begin), at))
            met.add(key)
        for key, since in open_since.items():
            there.setdefault(key, []).append((since, end))
    return covered, there


def _joined(times, gap):
    """Without breaks of up to `gap` seconds."""
    done = []
    for begin, end in sorted(times):
        if done and begin - done[-1][1] <= gap:
            done[-1] = done[-1][0], max(done[-1][1], end)
        else:
            done.append((begin, end))
    return done


def _within(times, begin, end):
    return [(max(a, begin), min(b, end)) for a, b in times if min(b, end) > max(a, begin)]


def _file():
    return paths.data_dir() / "presence.json"


def _load(router):
    """Damage and another router only mean a new beginning."""
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
        if saved["router"] != router:
            return Presence(0)
        return Presence(0, tuple((float(a), float(b)) for a, b in saved["covered"]),
                        {k: [(float(a), float(b)) for a, b in v] for k, v in saved["joined"].items()},
                        {k: [(float(a), float(b), int(s)) for a, b, s in v] for k, v in saved["seen"].items()})  # fmt: skip
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return Presence(0)


def _look(runs, now, state):
    """One more look at a device."""
    begin, end, before = runs[-1] if runs else (0, 0, AWAY)
    if now - end <= TOGETHER and (state == AWAY) == (before == AWAY) and runs:
        return [*runs[:-1], (begin, now, max(before, state))]
    return [*runs, (now, now, state)]


def note(now, router, states, log=None, lasting=()):
    """Add what is seen now: `states` is {address: AWAY, ONLINE or BUSY}. `log` is what `read` has
    found, and `lasting` are those on the Wi-Fi now, who may have been there all the time."""
    old, first = _load(router), now - KEPT
    covered, joined = (_within(old.covered, first, now), {k: _within(v, first, now) for k, v in old.joined.items()})
    if log:
        new, there = log
        known = covered[-1][1] if covered else first  # what is known already stays as it is
        for key in lasting:
            if key not in there and len(new) == 1:
                there = there | {key: [new[-1]]}
        for key, times in there.items():
            joined[key] = _joined([*joined.get(key, ()), *_within(times, known, now)], BLIP)
        covered = _joined([*covered, *_within(new, known, now)], 0)
    seen = {k: [run for run in v if first < run[1] <= now] for k, v in old.seen.items()}
    for key, state in states.items():
        if state == AWAY and key not in seen:
            continue
        seen[key] = _look(seen.get(key, []), now, state)
    joined = {k: v[-MOST:] for k, v in joined.items() if v}
    seen = {k: v[-MOST:] for k, v in seen.items() if v}
    paths.write_atomic(_file(), json.dumps(
        {"router": router, "covered": covered, "joined": joined, "seen": seen}, separators=(",", ":"),
    ).encode())  # fmt: skip
    return Presence(now, tuple(covered), joined, seen)


def glance(key, active, busy, shared, usage, presence):
    """The few things to know about a device at first sight, the most important one first:
    ("busy", bytes in a second), or how many seconds ago it was last busy ("idle"), joined ("on",
    or "over" when that was even earlier), left ("left", which the router has noted) or was last
    seen ("last"). "here" is online now, and nothing else is known. `busy` is its speed now.

    "among" (bytes in a second) and "maybe" (seconds ago) are about its way, which somebody uses or
    used, perhaps this device. `shared` is the speed of that now."""
    if not presence:
        return
    now = presence.now
    online, worked, moved = (usage.seen if usage else {}).get(key, (None, None, None))
    if active:
        if busy:
            yield "busy", busy
        elif shared:
            yield "among", shared
        elif moved and moved > (worked or 0):
            yield "maybe", now - moved
        if worked and not busy:
            yield "idle", now - worked
        if joined := presence.since(key):
            yield "over" if joined[1] else "on", now - joined[0]
        elif not (busy or worked or shared or moved):
            yield "here", 0
        return
    left, met = presence.left(key), max(online or 0, presence.met(key) or 0)
    if left and met - left <= BLIP:  # the list of devices is up to a minute behind
        yield "left", now - left
    elif met:
        yield "last", now - met


@dataclass(frozen=True)
class Day:
    start: datetime  # its midnight
    times: tuple  # (from, to, joined or None), the newest first and as `datetime`
    joined: float  # seconds on the router's Wi-Fi
    unknown: float  # seconds that nobody has seen
    seen: tuple = ()  # (from, to, state), the oldest first


def days(presence, key, most=7):
    """The report about one device: each day from today back, while something is known."""
    now = presence.covered[-1][1] if presence.fresh else presence.now
    midnight = datetime.fromtimestamp(presence.now).replace(hour=0, minute=0, second=0, microsecond=0)
    times = presence.times(key) if key in presence.joined else ()
    found = []
    for back in range(most):
        start = midnight - timedelta(days=back)
        begin, end = start.timestamp(), min((start + timedelta(days=1)).timestamp(), now)
        parts = [(max(a, begin), min(b, end), on) for a, b, on in times if min(b, end) > max(a, begin)]
        if parts and parts[0][0] > begin:
            parts.insert(0, (begin, parts[0][0], None))
        if parts and parts[-1][1] < end:  # the log could not be read since
            parts.append((parts[-1][1], end, None))
        seen = tuple(run for run in presence.seen.get(key, ()) if start.date() == datetime.fromtimestamp(run[0]).date())
        known = [p for p in parts if p[2] is not None]
        if known or seen:
            length = {on: sum(b - a for a, b, was in parts if was is on) for on in (True, None)}
            moment = datetime.fromtimestamp
            shown = tuple((moment(a), moment(b), on) for a, b, on in reversed(parts)) if known else ()
            found.append(Day(start, shown, length[True], length[None], tuple((moment(a), moment(b), s) for a, b, s in seen)))
    return found
