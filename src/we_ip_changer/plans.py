"""Cuts that begin later: once, in several periods of the day, or again and again.

The router can end a cut by itself, but it cannot begin one in the middle of a day. So the watcher
begins each of them, and this computer must be on then. Every cut is sent with its end, and from
that moment the router needs nobody: it is over on time whatever happens to this computer.

A cut that was missed because the computer was off is only made up for what is left of it.
`plans.json` has them all.
"""

import itertools
import json
import time
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from random import Random

from we_ip_changer import locks, paths
from we_ip_changer.daily import DAY, EVERY_DAY
from we_ip_changer.errors import AppError

ONCE, HOURS, REPEAT = "once", "hours", "repeat"
MINUTE = 60
LEAST = MINUTE  # seconds of a cut that are worth sending
LEAST_GAP = 5  # minutes between two cuts of a repeated one: each is a login to the router
LONGEST_LATER = 6 * DAY  # minutes that a cut may last, and may be away
MOST_PERIODS, MOST_PLANS = 6, 20
ROUNDS = {"hour": 60, "day": DAY}  # minutes
CHANCE = Random()


@dataclass(frozen=True)
class Plan:
    """Times are seconds since 1970, and lengths are minutes."""

    kind: str
    keys: tuple  # addresses
    person: bool = False  # with every address that this person gets later
    sure: bool = False  # the user has said twice that a protected device is meant
    id: str = ""
    at: float = 0  # ONCE: when it begins. REPEAT: when the first round does
    length: int = 0  # of each cut
    periods: tuple = ()  # HOURS: (from, to) in minutes since midnight
    days: tuple = EVERY_DAY  # HOURS: the days on which a period begins, from Monday
    times: int = 0  # REPEAT: cuts in each round
    per: str = "hour"  # REPEAT: how long a round is
    gap: int = 0  # REPEAT: between the end of a cut and the next one, or at least when `random`
    random: bool = False
    again: bool = True  # REPEAT: round after round, or only one
    round: float = 0  # REPEAT: when the present round began
    cuts: tuple = ()  # REPEAT: each (from, to) of it
    last: float = 0  # when the last cut began that is dealt with

    def windows(self, now):
        """Each (from, to) that is not over yet, the next one first. For REPEAT only this round."""
        if self.kind == ONCE:
            found = [(self.at, self.at + self.length * MINUTE)]
        elif self.kind == REPEAT:
            found = self.cuts
        else:
            found = []
            midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
            for ahead in range(-1, 8):
                day = midnight + timedelta(days=ahead)
                if self.days[day.weekday()]:
                    found += [((day + timedelta(minutes=start)).timestamp(),
                               (day + timedelta(minutes=end if end > start else end + DAY)).timestamp())
                              for start, end in self.periods]  # fmt: skip
        return sorted(window for window in found if window[1] > now)

    def coming(self, now):
        """The next cut that is still to be made, or None. It may have begun without this computer."""
        return next((w for w in self.windows(now) if w[0] > self.last), None)

    def running(self, now):
        """The cut that this plan has made and that goes on now, or None."""
        return next((w for w in self.windows(now) if w[0] <= min(now, self.last)), None)

    def at_round(self, now, chance=CHANCE):
        """With the cuts of the round that is now, or None when nothing is left to do."""
        if self.kind == ONCE:
            return self if self.last < self.at and self.windows(now) else None
        if self.kind == HOURS or now < self.at:
            return self
        size = ROUNDS[self.per] * MINUTE
        begin = self.at + (now - self.at) // size * size
        if self.round and not self.again and (begin != self.round or not self.coming(now)):
            return None
        if begin == self.round:
            return self
        return replace(self, round=begin, cuts=self._spread(begin, chance))

    def _spread(self, begin, chance):
        """The cuts of one round: one gap after the other, or anywhere with at least that gap. The
        last one has its gap too, so the next round never follows at once."""
        step = self.length + self.gap
        free = ROUNDS[self.per] - self.times * step
        late = sorted(chance.randint(0, free) for _ in range(self.times)) if self.random else [0] * self.times
        starts = (begin + (n * step + extra) * MINUTE for n, extra in enumerate(late))
        return tuple((start, start + self.length * MINUTE) for start in starts)


def check(plan):
    """Raise what is wrong with it."""
    if plan.kind == HOURS:
        if not plan.periods:
            raise AppError("periods_none")
        if not any(plan.days):
            raise AppError("daily_no_day")
        if any(start == end for start, end in plan.periods):
            raise AppError("periods_empty")
        busy = [(start, end if end > start else end + DAY) for start, end in sorted(plan.periods)]
        if any(two[0] < one[1] for one, two in itertools.pairwise(busy)) or busy[-1][1] - DAY > busy[0][0]:
            raise AppError("periods_overlap")
    elif not 1 <= plan.length <= LONGEST_LATER:
        raise AppError("cut_length", days=LONGEST_LATER // DAY)
    if plan.kind == REPEAT:
        if plan.gap < LEAST_GAP:
            raise AppError("repeat_gap_short", least=LEAST_GAP)
        if plan.times < 1 or plan.times * (plan.length + plan.gap) > ROUNDS[plan.per]:
            raise AppError("repeat_full", most=max(ROUNDS[plan.per] // (plan.length + plan.gap), 0))


# --- the file ---------------------------------------------------------------------------------


def _file():
    return paths.data_dir() / "plans.json"


def stamp():
    """Changes whenever the file does."""
    try:
        found = _file().stat()
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size, found.st_ino


def load():
    """Damage means that nothing is planned: a cut that nobody can see would be worse."""
    try:
        return tuple(map(_read, json.loads(_file().read_text(encoding="utf-8"))))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ()


def _read(saved):
    pairs = {name: tuple(tuple(map(kind, pair)) for pair in saved[name]) for name, kind in (("periods", int), ("cuts", float))}
    plan = Plan(**{**saved, **pairs, "keys": tuple(map(str, saved["keys"])), "days": tuple(map(bool, saved["days"]))})
    if plan.kind not in (ONCE, HOURS, REPEAT) or len(plan.days) != 7 or any(len(p) != 2 for p in (*plan.periods, *plan.cuts)):
        raise ValueError
    try:
        check(plan)
    except AppError:
        raise ValueError from None
    return plan


def _change(change):
    """`change(plans)` gives the new ones. The window and the watcher both do this."""
    tries = iter(range(100))

    def wait():
        time.sleep(0.05)
        return next(tries, None) is not None

    with locks.hold("plans", wait):
        old = load()
        new = tuple(change(old))
        if new != old:
            paths.write_atomic(_file(), json.dumps([asdict(plan) for plan in new], indent=1).encode())
    return new


def add(plan):
    check(plan)
    made = replace(plan, id=uuid.uuid4().hex[:12])

    def change(old):
        if len(old) >= MOST_PLANS:
            raise AppError("plans_many", most=MOST_PLANS)
        return *old, made

    _change(change)
    return made


def remove(ids):
    """Nothing of it happens any more."""
    _change(lambda old: [plan for plan in old if plan.id not in ids])


def dealt_with(id, start):
    """This cut was made, or will not be."""
    _change(lambda old: [replace(p, last=max(p.last, start)) if p.id == id else p for p in old])


def up_to_date(now):
    """All plans, with the rounds that are now and without those that are over."""
    if not _file().exists():
        return ()
    return _change(lambda old: [new for plan in old if (new := plan.at_round(now))])


def of(keys, all_plans=None):
    """Those about any of these addresses."""
    return tuple(p for p in (load() if all_plans is None else all_plans) if set(p.keys) & set(keys))


# --- carrying them out --------------------------------------------------------------------------

AGAIN, TRIES = 60, 5  # seconds until a cut that failed is tried again, and how often
# What may be over in a minute. After anything else that one cut is given up, above all after a
# refused login: three of them lock the router.
PASSING = ("router_busy", "router_unreachable", "login_duplicate", "login_crowded", "reply_unreadable",
           "cut_unconfirmed", "router_clock_wrong", "restore_unconfirmed")  # fmt: skip


class Runner:
    """For the watcher, which calls `tick` every few seconds."""

    def __init__(self, control, clock, emit):
        self.control, self.clock, self.emit = control, clock, emit
        self.seen = object()  # differs from every real stamp, so the first look counts
        self.next = 0
        self.failed = {}  # (plan, start): how often, and when to try again

    def tick(self):
        now = self.clock()
        if self.seen == stamp() and now < self.next:
            return
        if any(plan.kind == ONCE and plan.last < plan.at and not plan.windows(now) for plan in load()):
            self.emit("plan_missed")
        for plan in up_to_date(now):
            window = plan.coming(now)
            if window and window[0] <= now and self._ready(plan, window, now):
                self._carry_out(plan, window)
        now, waiting = self.clock(), []
        for plan in up_to_date(now):
            if plan.kind == REPEAT:
                waiting.append(max(plan.at, plan.round + ROUNDS[plan.per] * MINUTE if plan.round else 0))
            if window := plan.coming(now):
                waiting.append(max(window[0], self.failed.get((plan.id, window[0]), (0, 0))[1]))
        self.seen, self.next = stamp(), min(waiting, default=float("inf"))

    def _ready(self, plan, window, now):
        return now >= self.failed.get((plan.id, window[0]), (0, 0))[1]

    def _carry_out(self, plan, window):
        start, end = window
        if end - self.clock() < LEAST:
            self.emit("plan_missed")
            return dealt_with(plan.id, start)
        try:
            names = self.control.cut_until(plan.keys, end, plan.person, plan.sure)
        except AppError as e:
            count = self.failed.get((plan.id, start), (0, 0))[0] + 1
            self.emit("plan_problem", problem=e)
            if e.code in PASSING and count < TRIES:
                self.failed[plan.id, start] = count, self.clock() + AGAIN
                return None
            self.failed.pop((plan.id, start), None)
            return dealt_with(plan.id, start)
        self.failed.pop((plan.id, start), None)
        if plan.id not in {p.id for p in load()}:  # stopped by the user in this very moment
            return self.control.end_planned(plan.keys, end, plan.person)
        dealt_with(plan.id, start)
        if names:
            self.emit("plan_cut", names=names, time=f"{datetime.fromtimestamp(end):%H:%M}")
        else:
            self.emit("plan_nobody")
        return None
