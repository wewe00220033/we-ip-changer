"""Cuts around the prayers: who, before or after which prayers, and for how long.

`prayers.py` knows when the prayers are, so this works without the internet. As in `plans.py` the
watcher begins each cut and the router ends it. Everything is in `prayer_plans.json`:

- the place, the plans, and `marks`: what the user has said about a single cut, such as "not this one";
- `made`: what this computer has done about the cut that is now. It is never given to anybody.

The app on a phone has the same document (PrayerPlans.kt). `merge` puts the two together: of each
part the one that was changed last counts, so whatever is done on one of them reaches the other.

Nothing here says to the router "end it now". A cut that this computer has made and that should not
be any more, for whatever reason, is noticed by `settle`, which brings the internet back.
"""

import contextlib
import functools
import itertools
import json
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta

from we_ip_changer import locks, paths, plans, prayers
from we_ip_changer.control import ALL, OTHERS, Wish
from we_ip_changer.daily import DAY, EVERY_DAY
from we_ip_changer.devices import mac_key, one_device
from we_ip_changer.errors import AppError
from we_ip_changer.prayers import CITIES, MOST_ADJUST, NAMES, PRAYERS, Place

FRIDAY, CLOCK, NOW = "friday", "clock", "now"  # a slot, an anchor, and a cut that the user began by hand
LENGTH, AFTER = ENDS = "length", "after"  # `minutes` count from the beginning, or from the prayer
WHOLE_DAY = "*"
MINUTE, HOUR = 60, 3600
LEAST = MINUTE  # seconds of a cut that are worth sending
NEAR = 5 * MINUTE  # cuts of one plan that are closer than this become one
LONGEST = 12 * 60  # minutes of one cut, and how far from its prayer it may begin
MOST_PLANS, MOST_SLOTS, MOST_KEYS, MOST_NAME = 40, 20, 200, 60
KEEP_MARKS, KEEP_GONE = 3, 400  # days
WAITS = 1, 1, 2, 2, 5  # minutes until a cut that failed is tried again; the last one is for all later ones
NOTICES = 0, 2, 5, 10  # minutes
clock = time.time  # replaced by the tests


@dataclass(frozen=True)
class Slot:
    """One cut of a day, tied to a prayer, to sunrise, or to the clock on the wall."""

    id: str  # one of PRAYERS, FRIDAY, or anything else for one that the user has added
    on: bool = True
    anchor: str = "dhuhr"  # one of prayers.NAMES, or CLOCK
    clock: int = 0  # minutes since midnight, for CLOCK
    before: int = 10  # minutes from its beginning to the anchor. Less than 0 begins after it
    end: str = LENGTH
    minutes: int = 45
    days: tuple = EVERY_DAY  # from Monday
    name: str = ""
    last: str = ""  # the last day of it, as 2026-03-19, or "" for always

    @property
    def length(self):
        return self.minutes if self.end == LENGTH else self.minutes + self.before


@dataclass(frozen=True)
class Plan:
    slots: tuple = ()
    who: str = ""  # OTHERS, ALL, or "" for `keys` and `people`
    keys: tuple = ()  # addresses
    people: tuple = ()  # an address of each person who is meant with every device
    sure: bool = False  # the user has said twice that protected devices are meant
    name: str = ""
    enabled: bool = True
    paused: int = 0  # until then, in seconds since 1970
    id: str = ""
    updated: int = 0  # milliseconds

    @property
    def whom(self):
        """Differs when it is about somebody else."""
        return json.dumps([self.who, sorted(self.keys), sorted(self.people), self.sure])


@dataclass(frozen=True)
class Mark:
    """What the user has said about one cut, or about a whole day."""

    skip: bool = False
    more: int = 0  # minutes that it is longer
    start: int = 0  # for NOW, in seconds since 1970
    minutes: int = 0
    at: int = 0  # when this was said, in milliseconds


@dataclass(frozen=True)
class Made:
    """What this computer has done for a plan."""

    end: int = 0  # when the cut that it sent is over
    parts: tuple = ()  # the keys of what that cut was for
    keys: tuple = ()  # who was cut
    whom: str = ""
    tries: int = 0
    again: int = 0  # when to try again


@dataclass(frozen=True)
class Document:
    place: Place = Place()
    notice: int = 2  # minutes before a cut to say that it is coming, or 0
    place_at: int = 0
    paused: int = 0  # a holiday from everything until then
    paused_at: int = 0
    plans: tuple = ()
    gone: dict = field(default_factory=dict)  # the ids of deleted plans, and when that was
    marks: dict = field(default_factory=dict)  # "plan/2026-12-28/dhuhr": Mark
    own: tuple = ()  # the devices that this program runs on, here and on the phone: never among OTHERS
    made: dict = field(default_factory=dict)
    told: tuple = ()  # cuts that were announced here

    def plan(self, id):
        return next((plan for plan in self.plans if plan.id == id), None)


@dataclass(frozen=True)
class Part:
    """One slot on one day."""

    key: str  # "2026-12-28/dhuhr"
    slot: Slot
    start: int
    end: int
    skipped: bool = False


@dataclass(frozen=True)
class Cut:
    start: int
    end: int
    parts: tuple


# --- when ---------------------------------------------------------------------------------------


_times = functools.lru_cache(400)(prayers.times)  # each plan asks for the same days


def times(day, place):
    return _times(day, place)[0]


def today(document, now):
    return prayers.wall(now, document.place).date()


def _window(slot, day, place):
    """(start, end) without what the user has said about that day, or None."""
    anchor = prayers.at(day, slot.clock, place) if slot.anchor == CLOCK else times(day, place).get(slot.anchor)
    if anchor is None:  # no sunrise, for example
        return None
    start = anchor - slot.before * MINUTE
    return start, start + slot.length * MINUTE


def parts(document, plan, now, ahead=1):
    """What this plan has from yesterday until so many days ahead, also what the user has skipped."""
    found, here = [], today(document, now)
    fridays = any(slot.id == FRIDAY and slot.on for slot in plan.slots)
    for day in (here + timedelta(days=n) for n in range(-1, ahead + 1)):
        whole = document.marks.get(f"{plan.id}/{day}/{WHOLE_DAY}", Mark())
        friday = day.weekday() == 4
        for slot in plan.slots:
            other = slot.id == FRIDAY and not friday or slot.id == "dhuhr" and friday and fridays
            if other or not slot.on or not (slot.id == FRIDAY or slot.days[day.weekday()]) or slot.last and str(day) > slot.last:
                continue
            key, window = f"{day}/{slot.id}", _window(slot, day, document.place)
            if window and window[0] >= max(plan.paused, document.paused):
                mark = document.marks.get(f"{plan.id}/{key}", Mark())
                last = mark if mark.at >= whole.at else whole
                found.append(Part(key, slot, window[0], window[1] + mark.more * MINUTE, last.skip))
        if (by_hand := document.marks.get(f"{plan.id}/{day}/{NOW}")) and by_hand.minutes:
            end = by_hand.start + (by_hand.minutes + by_hand.more) * MINUTE
            found.append(Part(f"{day}/{NOW}", Slot(NOW, name=NOW), by_hand.start, end, by_hand.skip))
    found = [part for part in found if plan.enabled or part.slot.id == NOW]
    return sorted(found, key=lambda part: (part.start, part.end, part.key))


def cuts(document, plan, now, ahead=1):
    """Those that are not over yet, the next one first."""
    found = []
    for part in parts(document, plan, now, ahead):
        if part.skipped:
            continue
        if found and part.start - found[-1].end < NEAR:
            before = found[-1]
            found[-1] = Cut(before.start, max(before.end, part.end), (*before.parts, part))
        else:
            found.append(Cut(part.start, part.end, (part,)))
    return [cut for cut in found if cut.end > now]


def running(document, plan, now):
    return next((cut for cut in cuts(document, plan, now) if cut.start <= now), None)


def coming(document, plan, now):
    """The next one that has not begun, at most eight days away, or None."""
    return next((cut for cut in cuts(document, plan, now, 8) if cut.start > now), None)


def coming_part(document, plan, now):
    """The next prayer that the user can skip, also one that would only make a cut longer."""
    return next((part for part in parts(document, plan, now, 8) if part.start > now and not part.skipped), None)


def check(plan):
    """Raise what is wrong with it."""
    if not plan.who and not plan.keys and not plan.people:
        raise AppError("prayer_nobody")
    used = [slot for slot in plan.slots if slot.on]
    if not used:
        raise AppError("prayer_nothing")
    if any(not any(slot.days) for slot in used if slot.id != FRIDAY):
        raise AppError("daily_no_day")
    if any(not 1 <= slot.length <= LONGEST or abs(slot.before) > LONGEST for slot in used):
        raise AppError("prayer_length", hours=LONGEST // 60)


# --- the file -------------------------------------------------------------------------------------


def _file():
    return paths.data_dir() / "prayer_plans.json"


def stamp():
    """Changes whenever the file does."""
    try:
        found = _file().stat()
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size, found.st_ino


def _now():
    return int(clock() * 1000)


def write(document, local=False):
    """As both programs write it."""
    place = asdict(document.place) | {"notice": document.notice, "updated": document.place_at}
    marks = {key: asdict(mark) for key, mark in document.marks.items()}
    saved = {"schema": 1, "place": place, "paused": {"until": document.paused, "updated": document.paused_at},
             "plans": [asdict(plan) for plan in document.plans], "gone": document.gone, "marks": marks, "own": document.own}  # fmt: skip
    if local:
        saved |= {"made": {id: asdict(made) for id, made in document.made.items()}, "told": document.told}
    return saved


def _number(value, least, most):
    if type(value) is not int or not least <= value <= most:
        raise ValueError
    return value


def _one_of(value, all_of_them):
    if value not in all_of_them:
        raise ValueError
    return value


def _flag(value):
    if type(value) is not bool:  # 1 would pass for True
        raise ValueError
    return value


def _text(value, most=MOST_NAME):
    if not isinstance(value, str) or len(value) > most:
        raise ValueError
    return value


def _keys(value):
    if not isinstance(value, list | tuple) or len(value) > MOST_KEYS or not all(isinstance(k, str) and mac_key(k) == k and one_device(k) for k in value):
        raise ValueError
    return tuple(value)


def _ms(value):
    return _number(value, 0, 2**53)


def _seconds(value):
    return _number(value, 0, 2**33)


def _degrees(value, most):
    if type(value) not in (int, float) or not -most <= value <= most:
        raise ValueError
    return float(value)


def _days(value):
    if len(value) != 7:
        raise ValueError
    return tuple(map(_flag, value))


def _id(value):
    """No sign in it that keys are taken apart at."""
    if not _text(value, 40).isalnum():
        raise ValueError
    return value


def _day(value):
    if str(date.fromisoformat(_text(value))) != value:  # Python knows other ways to write one
        raise ValueError
    return value


def _read_place(saved):
    adjust = tuple(_number(n, -MOST_ADJUST, MOST_ADJUST) for n in saved["adjust"])
    if len(adjust) != len(PRAYERS):
        raise ValueError
    return Place(_one_of(saved["city"], (*CITIES, "")), _degrees(saved["lat"], 90), _degrees(saved["lon"], 180),
                 _one_of(saved["method"], tuple(prayers.METHODS)), _number(saved["asr"], 1, 2), _flag(saved["ramadan"]),
                 _one_of(saved["summer"], prayers.SUMMER), adjust)  # fmt: skip


def _read_slot(saved):
    return Slot(_id(saved["id"]), _flag(saved["on"]), _one_of(saved["anchor"], (*NAMES, CLOCK)), _number(saved["clock"], 0, DAY - 1),
                _number(saved["before"], -LONGEST, LONGEST), _one_of(saved["end"], ENDS), _number(saved["minutes"], -LONGEST, 2 * LONGEST),
                _days(saved["days"]), _text(saved["name"]), saved["last"] and _day(saved["last"]))  # fmt: skip


def _read_plan(saved):
    slots = tuple(map(_read_slot, saved["slots"]))
    if len(slots) > MOST_SLOTS or len({slot.id for slot in slots}) < len(slots):
        raise ValueError
    plan = Plan(slots, _one_of(saved["who"], ("", OTHERS, ALL)), _keys(saved["keys"]), _keys(saved["people"]), _flag(saved["sure"]),
                _text(saved["name"]), _flag(saved["enabled"]), _seconds(saved["paused"]), _id(saved["id"]), _ms(saved["updated"]))  # fmt: skip
    try:
        check(plan)
    except AppError:
        raise ValueError from None
    return plan


def _read_mark(key, saved):
    plan, day, slot = key.split("/")
    if slot != WHOLE_DAY:
        _id(slot)
    _id(plan), _day(day)
    return Mark(_flag(saved["skip"]), _number(saved["more"], 0, LONGEST), _seconds(saved["start"]),
                _number(saved["minutes"], 0, LONGEST), _ms(saved["at"]))  # fmt: skip


def _read_made(saved):
    return Made(_seconds(saved["end"]), tuple(map(str, saved["parts"])), _keys(saved["keys"]), str(saved["whom"]),
                _number(saved["tries"], 0, 10_000), _seconds(saved["again"]))  # fmt: skip


def read(saved):
    """Strictly, because it may come from a phone. Raises an `AppError`."""
    try:
        if saved["schema"] != 1 or len(saved["plans"]) > MOST_PLANS or len(saved["marks"]) > 5000:
            raise ValueError
        place, paused = saved["place"], saved["paused"]
        return Document(
            _read_place(place), _number(place["notice"], 0, 60), _ms(place["updated"]), _seconds(paused["until"]), _ms(paused["updated"]),
            tuple(map(_read_plan, saved["plans"])), {_id(id): _ms(at) for id, at in saved["gone"].items()},
            {key: _read_mark(key, mark) for key, mark in saved["marks"].items()}, _keys(saved["own"]),
            {_id(id): _read_made(made) for id, made in saved.get("made", {}).items()}, tuple(map(str, saved.get("told", ()))),
        )  # fmt: skip
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise AppError("plans_damaged") from None


def _load():
    """Damage means that nothing is planned: a cut that nobody can see would be worse."""
    try:
        return read(json.loads(_file().read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError, AppError):
        return Document()


def load():
    try:
        return _load()
    except OSError:
        return Document()


def _tidy(document):
    """Without what can never matter again."""
    old = str(date.fromtimestamp(clock()) - timedelta(days=KEEP_MARKS))
    ids, long_ago = {plan.id for plan in document.plans}, _now() - KEEP_GONE * DAY * MINUTE * 1000
    marks = {key: mark for key, mark in document.marks.items() if key.split("/")[1] >= old and key.split("/")[0] in ids}
    told = tuple(key for key in document.told if key.split("/")[1] >= old)
    return replace(document, marks=marks, gone={id: at for id, at in document.gone.items() if at > long_ago}, told=told)


def change(action):
    """`action(document)` gives the new one, or None. The window, the watcher and the page for
    phones all do this."""
    tries = iter(range(100))

    def wait():
        time.sleep(0.05)
        return next(tries, None) is not None

    with locks.hold("plans", wait):
        old = _load()  # a file that cannot be opened for a moment must not be replaced by an empty one
        new = action(old)
        new = old if new is None else _tidy(new)
        if new != old:
            paths.write_atomic(_file(), json.dumps(write(new, local=True), ensure_ascii=False, indent=1).encode())
    return new


# --- what the user does -----------------------------------------------------------------------------


def new_id():
    return uuid.uuid4().hex[:12]


def keep(plan):
    """A new plan, or a changed one."""
    check(plan)
    made = replace(plan, id=plan.id or new_id(), updated=_now())

    def put(document):
        others = [one for one in document.plans if one.id != made.id]
        if len(others) >= MOST_PLANS:
            raise AppError("plans_many", most=MOST_PLANS)
        at = next((n for n, one in enumerate(document.plans) if one.id == made.id), len(others))
        return replace(document, plans=(*others[:at], made, *others[at:]))

    change(put)
    return made


def remove(id):
    change(lambda document: replace(document, plans=tuple(p for p in document.plans if p.id != id), gone={**document.gone, id: _now()}))


def alter(id, **fields):
    """For example `enabled` or `paused`."""
    change(lambda document: replace(document, plans=tuple(
        replace(plan, updated=_now(), **fields) if plan.id == id else plan for plan in document.plans)))  # fmt: skip


def add_own(keys):
    """This computer. The app has these too, so that it never cuts them with everyone else."""
    change(lambda document: replace(document, own=_own(document, keys)))


def _own(document, keys):
    return tuple(dict.fromkeys((*document.own, *keys)))[-10:]


def set_place(place, notice):
    change(lambda document: replace(document, place=place, notice=notice, place_at=_now()))


def pause(until):
    """A holiday from all plans, or 0 to end it."""
    change(lambda document: replace(document, paused=until, paused_at=_now()))


def _mark(id, keys, **fields):
    def put(document):
        new = {f"{id}/{key}": replace(document.marks.get(f"{id}/{key}", Mark()), at=_now(), **fields) for key in keys}
        return replace(document, marks=document.marks | new)

    change(put)


def skip(id, key, on=True):
    """This prayer only, or "2026-12-28/*" for that whole day. Everything else goes on."""
    _mark(id, [key], skip=on)


def release(now, id=None):
    """The internet back in the middle of a cut. What has begun is over for this time, and what
    was only joined to it still comes. Returns whether there was anything."""
    document, found = load(), False
    for plan in document.plans:
        cut = running(document, plan, now) if id in (None, plan.id) else None
        if cut:
            found = True
            _mark(plan.id, [part.key for part in cut.parts if part.start <= now], skip=True)
    return found


def more(id, minutes, now):
    """The cut that is now ends later."""
    document = load()
    plan = document.plan(id)
    if plan and (cut := running(document, plan, now)):
        last = max((part for part in cut.parts if part.start <= now), key=lambda part: part.end)
        longer = document.marks.get(f"{id}/{last.key}", Mark()).more + minutes + (cut.end - last.end) // MINUTE
        _mark(id, [last.key], more=min(longer, LONGEST), skip=False)


def begin(id, minutes, now):
    """A cut by hand, for the prayer that is now."""
    _mark(id, [f"{today(load(), now)}/{NOW}"], start=int(now), minutes=minutes, more=0, skip=False)


# --- the same on the phone -----------------------------------------------------------------------------


def merge(ours, theirs, prefer=False):
    """Of each part the one that was changed last. `prefer` decides between two of the same moment."""
    def later(one, two, at):
        return two if two is not None and (one is None or at(two) > at(one) or prefer and at(two) == at(one)) else one

    here, there = ({plan.id: plan for plan in document.plans} for document in (ours, theirs))
    gone = {id: max(ours.gone.get(id, 0), theirs.gone.get(id, 0)) for id in {**ours.gone, **theirs.gone}}
    kept = [later(here.get(id), there.get(id), lambda plan: plan.updated) for id in {**here, **there}]
    kept = tuple(plan for plan in kept if gone.get(plan.id, -1) < plan.updated)
    if len(kept) > MOST_PLANS:
        raise AppError("plans_many", most=MOST_PLANS)
    marks = {key: later(ours.marks.get(key), theirs.marks.get(key), lambda mark: mark.at) for key in {**ours.marks, **theirs.marks}}
    place = later(ours, theirs, lambda document: document.place_at)
    paused = later(ours, theirs, lambda document: document.paused_at)
    return replace(ours, place=place.place, notice=place.notice, place_at=place.place_at, paused=paused.paused, paused_at=paused.paused_at,
                   plans=kept, gone=gone, marks=marks, own=tuple(dict.fromkeys((*ours.own, *theirs.own)))[-10:])  # fmt: skip


def give(own=()):
    """Everything for the app. `own` are the addresses of this computer."""
    document = _tidy(load())
    return write(replace(document, own=_own(document, own)))


def offered(saved):
    """This document, and how it would be with what the app has. None from an older app."""
    here = _tidy(load())
    return here, _tidy(merge(here, read(saved))) if saved is not None else here


def take(saved):
    """With what the app has. Returns whether that changed anything here."""
    theirs, before = read(saved), load()
    return write(before) != write(change(lambda document: merge(document, theirs)))


# --- carrying them out ------------------------------------------------------------------------------------


def _due(document, now, at_once=False):
    """(what this computer has cut and should not be any more, the plans and cuts to send now, when
    to look again). `at_once` does not wait after a problem."""
    free, wanted, later = [], [], []
    for id, made in document.made.items():
        plan = document.plan(id)
        cut = running(document, plan, now) if plan else None
        if made.end - now >= MINUTE / 2 and (not cut or cut.end < made.end - MINUTE / 2 or made.whom != plan.whom):
            if made.again <= now or at_once:
                free.append(id)
            else:
                later.append(made.again)
    freed = {key for id in free for key in document.made[id].keys}
    for plan in document.plans:
        made = document.made.get(plan.id, Made())
        if plan.id in free or freed & {*made.keys}:  # brought back together with those of another plan
            made = Made()
        for cut in cuts(document, plan, now, 8)[:2]:
            begun = {part.key for part in cut.parts if part.start <= now}
            later += [part.start for part in cut.parts if part.start > now]
            if begun and cut.end - now >= LEAST and (not begun <= {*made.parts} or cut.end > made.end + MINUTE / 2):
                if made.again <= now or at_once:
                    wanted.append((plan, cut, tuple(sorted(begun))))
                else:
                    later.append(made.again)
    return free, wanted, min(later, default=float("inf"))


def pending():
    """Would `settle` have something to do?"""
    free, wanted, _ = _due(load(), clock(), at_once=True)
    return bool(free or wanted)


def settle(control, emit, at_once=True):
    """Make the router fit what is planned now, in one login or in none. Returns the devices at
    home as they are then, or None when there was nothing to do. `at_once` is for something that
    the user has just done: it does not wait after a problem."""
    document, now = load(), clock()
    free, wanted, _ = _due(document, now, at_once)
    if not free and not wanted:
        return None
    wishes = [Wish(cut.end, plan.keys, plan.people, plan.who, document.own, plan.sure) for plan, cut, _ in wanted]
    try:
        results, home = control.cut_batch(wishes, [(document.made[id].keys, document.made[id].end) for id in free])
    except AppError as e:
        _note_failure(free, wanted, e, emit)
        raise
    news = {id: None for id in free}
    for (plan, cut, begun), done in zip(wanted, results, strict=True):
        news[plan.id] = Made(cut.end, begun, done.keys, plan.whom)
        when = f"{datetime.fromtimestamp(cut.end):%H:%M}"
        for names, key in (done.names, "prayer_cut"), (done.asleep, "prayer_asleep"), (done.guarded, "prayer_guarded"):
            if names:
                emit(key, names=control.names(names), time=when)
        if done.problem:
            emit("prayer_problem", problem=done.problem)
    if free:
        emit("prayer_freed")
    _note(news)
    return home


def _note(news):
    def put(document):
        made = {id: one for id, one in {**document.made, **news}.items() if one and max(one.end, one.again) > clock() - HOUR}
        return replace(document, made=made)

    change(put)


def _note_failure(free, wanted, problem, emit):
    """What may be over in a minute is tried again until the cut is over. After anything else this
    one is given up, above all after a refused login: three of them lock the router."""
    made, news = load().made, {}
    tried = {id: made.get(id, Made()) for id in (*free, *(plan.id for plan, _, _ in wanted))}
    if problem.code in plans.PASSING:
        for id, old in tried.items():
            wait = WAITS[min(old.tries, len(WAITS) - 1)] * MINUTE
            news[id] = replace(old, tries=old.tries + 1, again=int(clock()) + wait)
    else:
        news = {id: None for id in free}
        news |= {plan.id: Made(cut.end, begun, tried[plan.id].keys, plan.whom) for plan, cut, begun in wanted}
    if any(not old.again for old in tried.values()):
        emit("prayer_problem", problem=problem)
    _note(news)


class Runner:
    """For the watcher, which calls `tick` every few seconds. `announce(document, soon)` tells the
    user about cuts that begin in a moment: each is (plan, cut)."""

    def __init__(self, control, emit, announce=lambda document, soon: None):
        self.control, self.emit, self.announce = control, emit, announce
        self.seen = object()  # differs from every real stamp, so the first look counts
        self.next = 0

    def tick(self):
        now = clock()
        changed = self.seen != stamp()
        if not changed and now < self.next:
            return
        if not _file().exists():
            self.seen, self.next = None, float("inf")
            return
        with contextlib.suppress(AppError):  # the user was told, and it is noted when to go on
            settle(self.control, self.emit, at_once=changed)
        self._tell()
        document, now = load(), clock()
        self.next = min(_due(document, now)[2], *itertools.chain([float("inf")], self._notices(document, now)))
        self.seen = stamp()

    @staticmethod
    def _notices(document, now):
        """When the next cuts are to be announced."""
        for plan in document.plans if document.notice else ():
            if (cut := coming(document, plan, now)) and f"{plan.id}/{cut.parts[0].key}" not in document.told:
                yield cut.start - document.notice * MINUTE

    def _tell(self):
        document, now = load(), clock()
        soon = [(plan, cut) for plan in document.plans if (cut := coming(document, plan, now)) and document.notice
                and cut.start - now <= document.notice * MINUTE and f"{plan.id}/{cut.parts[0].key}" not in document.told]  # fmt: skip
        if soon:
            told = tuple(f"{plan.id}/{cut.parts[0].key}" for plan, cut in soon)
            change(lambda document: replace(document, told=(*document.told, *told)))
            self.announce(document, soon)
