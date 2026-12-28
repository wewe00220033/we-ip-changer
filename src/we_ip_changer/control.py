"""Who is online at home, and cutting the internet: for one device, for everyone else, or for all.

A device is cut with a time rule on the router (`devices.py`), so its Wi-Fi stays connected and
the router ends a timed cut by itself.
"""

import contextlib
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from we_ip_changer import config, homenet, household, labels, network, privacy, timeline, usage
from we_ip_changer.daily import Daily
from we_ip_changer.devices import (
    DAILY, DEVICE, GUEST, HOME, LONGEST, MAX_CUT, Clock, Device, Rule, cut_rule, daily_rule, end_of, mac_key, one_device,
    unmarked,
)  # fmt: skip
from we_ip_changer.errors import AppError, NoReply
from we_ip_changer.i18n import listed
from we_ip_changer.timeline import Presence
from we_ip_changer.usage import Usage

ZONE = 15  # minutes; clocks that differ by such steps are in different time zones
CHECKS = 3  # how often to look whether the router has taken a rule
SUMMER = 30, 120  # minutes that clocks go forward or back; anything else is a clock that is wrong
LOG_AGE = 60  # seconds until an open list reads the router's log again without a reason
NEARLY = timedelta(minutes=2)  # the clocks of the phone and of this computer are not the same
WIFI_CHECKS, WIFI_PAUSE = 12, 5  # the Wi-Fi itself may be gone for a while after its list changed


@dataclass(frozen=True)
class Row:
    """One device as the user sees it."""

    device: Device
    name: str
    mine: bool
    protected: bool
    new: bool
    cut: Rule | None
    other_rule: str | None  # the name of a rule that somebody else made for it
    mates: tuple = ()  # all addresses that the user gave this name, its own included
    guarded: bool = False  # one of these is this computer or protected
    looks_like: str | None = None  # the name of another row that may be the same device
    guest: Rule | None = None  # online only until this ends
    named: bool = False  # by the user
    daily: Daily | None = None  # hours without internet every week, on the router's clock
    resting: bool = False  # these hours are now
    drifted: bool = False  # the clocks here changed, and the router could not be given the new hours
    unsent: bool = False  # the name changed here, and the router does not know yet
    hub: bool = False  # the user says that it only connects other devices

    @property
    def name_at(self):
        """Where the user's name for it is: "shared" when the router has it, so the phone shows the
        same, or why not. None without such a name."""
        if not self.named:
            return None
        if labels.read(self.device.label) == self.name:
            return "shared"
        if not self.unsent:
            return "refused"
        if self.device.ruled or self.cut or self.guest or self.daily or self.other_rule:
            return "rule"
        return "soon" if self.device.raw else "unseen"


OTHERS, ALL = "others", "all"


@dataclass(frozen=True)
class Wish:
    """Who should be offline until a moment, in seconds since 1970."""

    until: float
    keys: tuple = ()  # these addresses
    people: tuple = ()  # and everything that the persons with these addresses have
    who: str = ""  # or OTHERS, everyone but this computer and the protected devices, or ALL
    keep: tuple = ()  # these are never among the OTHERS
    sure: bool = False  # the user has said twice that protected devices are meant


@dataclass(frozen=True)
class Done:
    """What became of a `Wish`: names, and the addresses that are offline until its end."""

    names: tuple = ()  # cut now
    asleep: tuple = ()  # offline all that time anyway, because of the daily hours
    guarded: tuple = ()  # protected, and not agreed to
    keys: tuple = ()
    problem: AppError | None = None


@dataclass(frozen=True)
class Home:
    rows: tuple
    clock: Clock
    offset: timedelta  # this computer's time minus the router's
    left_out: tuple = ()  # names that a cut of the whole home did not include
    wifi: tuple = ()  # every `WifiList` that keeps strangers out
    wifi_off: tuple = ()  # those that would, but are not in use: everybody may join
    wifi_until: datetime | None = None  # when they are used again, on this computer's clock
    wifi_blocks: bool = False  # the router keeps certain devices out instead
    usage: Usage | None = None  # who uses the network now, where that is known
    presence: Presence | None = None  # who was here when
    here: str | None = None  # the address that this computer has now, whether it is listed or not
    log_at: float = 0  # when the router's own log was last asked for
    read_at: float = 0  # when `clock` was read, in seconds since 1970

    @property
    def cut(self):
        """The rule for the home, while there is one."""
        return next((r.cut for r in self.rows if r.cut and r.cut.kind == HOME), None)

    @property
    def own(self):
        """The row of this computer as it is connected now, or None while the router does not list
        that address. Another network card of it is not an answer: its MAC would be the wrong one."""
        there = [r for r in self.rows if r.mine and (r.device.ip == self.here if self.here else r.device.active)]
        return next(iter(there), None)

    @property
    def zone(self):
        """Minutes to add to the router's daily hours for this computer's clock. A few minutes of
        difference are only a clock that is not exact."""
        return _zone(self.clock, self.offset)

    def hours(self, row):
        """The daily hours of a device on this computer's clock."""
        return row.daily and row.daily.shifted(self.zone)

    @property
    def all_cut(self):
        """That rule has this computer in it too."""
        return any(r.mine and r.cut and r.cut.kind == HOME for r in self.rows)

    @property
    def outside(self):
        """Devices that joined after everyone else was cut."""
        free = [r for r in self.rows if not (r.cut or r.guarded or r.other_rule or r.guest)]
        return tuple(r.name for r in free) if self.cut else ()

    @property
    def strangers(self):
        """Never seen before, and not looked at yet. Only for the user to know: nothing is cut."""
        return tuple(r.name for r in self.rows if r.new)

    @property
    def perhaps_known(self):
        """New ones that may be a device from before with another address, and its name."""
        news = [r for r in self.rows if r.new and r.looks_like]
        return tuple((r.name, r.looks_like) for r in news if r.looks_like not in self.strangers)

    @property
    def others(self):
        """Those that a cut of everyone else is for, online or not."""
        return tuple(r for r in self.rows if not (r.guarded or r.other_rule))

    @property
    def people(self):
        """The rows by person: a name that the user gave to several addresses is one person."""
        groups = {}
        for row in self.rows:
            groups.setdefault(row.mates, []).append(row)
        return tuple(map(tuple, groups.values()))

    def lets_in(self, key):
        """Is this address on the router's own Wi-Fi list, in use or not? None without a list."""
        lists = self.wifi_off or self.wifi
        return all(key in one.keys for one in lists) if lists else None

    @property
    def shut_out(self):
        """Those on the Wi-Fi now that would lose it when the lists are used again."""
        there = (r for r in self.rows if r.device.active and not r.device.wired)
        return tuple(r for r in there if self.wifi_off and not self.lets_in(r.device.key))

    def find(self, written):
        """The address for a MAC or an IP that the user typed."""
        if key := mac_key(written):
            if not one_device(key):
                raise AppError("mac_wrong")
            return key
        ip = unmarked(written).strip()
        found = [r for r in self.rows if ip and r.device.ip == ip]
        found.sort(key=lambda r: not r.device.active)  # old devices may still have the same one
        if found:
            return found[0].device.key
        raise AppError("ip_unknown" if re.fullmatch(r"[\d.]+", ip) else "mac_wrong")

    def add(self, written, name):
        """Name a device by its address, whether it has ever been here or not."""
        key = self.find(written)
        if not name.strip():
            raise AppError("name_missing")
        household.rename([key], name)
        return key

    def link(self, key, other):
        """Say that two rows are one person's. Both get one name, which nobody else has."""
        names = household.book().names
        others = self.row(other).mates if self.row(other) else (other,)
        keys = dict.fromkeys((*self.row(key).mates, *others))
        taken = {name.casefold() for k, name in names.items() if k not in keys}
        wanted = names.get(key) or names.get(other) or self.row(key).name
        name, number = wanted, 2
        while name.casefold() in taken:
            name, number = f"{wanted} {number}", number + 1
        household.rename(keys, name)

    def end(self, rule):
        """The end of a cut on this computer's clock, in whole minutes."""
        return rule.until and _whole_minute(datetime.fromtimestamp(self.moment(rule.until)))

    def moment(self, there):
        """A time on the router's clock in seconds since 1970. Only what passes between the two is
        counted, so the night when the clocks here change does not matter."""
        return self.read_at + (there - self.clock.now).total_seconds()

    def there(self, moment):
        """The other way round, in whole minutes."""
        return _whole_minute(self.clock.now + timedelta(seconds=moment - self.read_at))

    def use(self, row):
        return self.usage and self.usage.devices.get(row.device.key)

    def busy(self, row):
        """Its speed while it uses the internet, or None."""
        use = self.use(row)
        return use.speed if use and use.busy and row.device.active and not (row.cut or row.resting) else None

    def shared(self, row):
        """The speed of its way while somebody uses that and nobody can tell who, or None."""
        use = self.use(row)
        return use.speed if use and use.busy is None and row.device.active and not (row.cut or row.resting) else None

    def glance(self, row):
        """What to know about it at first sight, see `timeline.glance`."""
        return tuple(timeline.glance(row.device.key, row.device.active, self.busy(row), self.shared(row), self.usage, self.presence))

    def row(self, key):
        return next((r for r in self.rows if r.device.key == key), None)

    def with_book(self, book):
        """The same devices after a name, a protection or the list itself has changed."""
        return replace(self, rows=_named(_listed(self.rows, book), book))

    def to_dict(self):
        return {
            "devices": [
                {"name": r.name, "mac": r.device.key, "ip": r.device.ip, "online": r.device.active,
                 "port": r.device.port, "source": r.device.source, "lease": r.device.lease, "mine": r.mine,
                 "protected": r.protected, "made_up_mac": r.device.made_up_mac, "cut": bool(r.cut),
                 "until": r.cut and r.cut.until and self.end(r.cut).isoformat(),
                 "guest_until": r.guest and self.end(r.guest).isoformat(), "new": r.new,
                 "daily": r.daily and str(self.hours(r)), "resting": r.resting}
                for r in self.rows
            ],
            "all_cut": self.all_cut,
        }  # fmt: skip


def _base_name(name):
    """The router adds how a device is connected, so one phone appears under two names."""
    return re.sub(r"-(wireless|ethernet)$", "", name.casefold())


def _alike(one, two):
    """May these be one device? One that is online twice is two devices, perhaps of one model. And
    the user has already said who is who by giving names, or by protecting: two phones of one
    model have the same name on the router."""
    if one.device.active and two.device.active or _settled(one) and _settled(two):
        return False
    names = [{_base_name(n) for n in (r.device.name, r.device.host) if n} for r in (one, two)]
    return bool(names[0] & names[1])


def _settled(row):
    return row.named or row.protected or row.mine


def _blank(key):
    """A device that the router does not list."""
    return Row(Device(key, "", "", False, "", 0), "", False, False, False, None, None)


def _listed(rows, book):
    """With everyone who has a name, so that a person's other phone is there before it joins, and
    without those taken off the list. What a rule is about stays in sight."""
    rows = [r for r in rows if r.device.key not in book.hidden or r.device.active or r.cut or r.guest or r.daily]
    there = {r.device.key for r in rows}
    # A row that is here only for its name goes when the name does.
    listed = [r for r in rows if r.device.source or r.device.port or r.device.name or r.device.ip
              or r.device.active or r.cut or r.guest or r.daily or r.device.key in book.names]  # fmt: skip
    return [*listed, *(_blank(key) for key in book.names if key not in there)]


def _named(rows, book):
    """Names and protection from the book. Rows that the user gave the same name are one device
    with several addresses, as with a phone that uses two access points: they are cut, restored
    and protected together."""
    rows = [
        replace(r, name=book.names.get(r.device.key) or r.device.name or r.device.key,
                protected=r.device.key in book.protected, named=r.device.key in book.names,
                new=r.device.key in book.fresh, unsent=r.device.key in book.unsent, hub=r.device.key in book.hubs)
        for r in rows
    ]  # fmt: skip
    groups = {}
    for row in rows:
        own_name = book.names.get(row.device.key)
        groups.setdefault(own_name.casefold() if own_name else row.device.key, []).append(row)
    done = []
    for group in groups.values():
        mates = tuple(row.device.key for row in group)
        guarded = any(row.mine or row.protected for row in group)
        for row in group:
            alike = next((r.name for r in rows if r.device.key not in mates and _alike(row, r)), None)
            done.append(replace(row, mates=mates, guarded=guarded, looks_like=alike))
    done.sort(key=lambda r: (not r.mine, not r.device.active, r.name.casefold()))
    return tuple(done)


def _zone(clock, offset):
    return round(offset / timedelta(minutes=ZONE)) * ZONE if clock.right else 0


def _whole_minute(moment):
    return (moment + timedelta(seconds=30)).replace(second=0, microsecond=0)


def _outlasts(rule, end):
    """Does this cut last longer than one until `end`, where None is without an end?"""
    return rule.until is None or (end is not None and rule.until > end)


class Control:
    MAX_CUT, LONGEST = MAX_CUT, LONGEST

    def __init__(self, service):
        self.service, self.emit, self.pace = service, service.emit, service.pace

    # --- reading -------------------------------------------------------------------

    def look(self, send=True):
        """Everyone at home. Rules that have ended are deleted on the way, and names that changed
        here are written to the router, unless nobody is there who asked for the list."""
        with self._session() as session:
            return self._look(session, send=send)

    def follow(self, home):
        """The same list a few seconds later, while it stays open. It asks only for what changes
        that fast, never waits for the router, and ends between two questions when cancelled."""
        with self.service.session(config.load(), patient=False) as session:
            return self._look(session, home.left_out, before=home)

    def _session(self):
        return self.service.session(config.load())

    def _look(self, session, left_out=(), send=False, before=None):
        def go_on():
            if before:
                self.pace.sleep(0)

        clock = session.do(lambda r: r.clock())
        read_at = self.pace.clock()
        offset = datetime.fromtimestamp(read_at) - clock.now
        rules = self._tidy(session, clock)
        if before:  # the open list only shows it, and the next whole look tries again
            drifted = {row.device.key: row.daily for row in before.rows if row.drifted}
        else:
            rules, drifted = self._keep_hours(session, clock, rules, offset)
        go_on()
        devices = {d.key: d for d in session.do(lambda r: r.devices())}
        go_on()
        own = self._own(devices.values())
        privacy.learn(name for d in devices.values() for name in (d.name, d.host, d.label))
        household.hear(devices, own)
        if send:
            devices = self._send_names(session, devices, {key for rule in rules for key in rule.keys})
        new = household.meet(devices, {d.key for d in devices.values() if d.active}, own)
        book = household.book()
        wifi = self._wifi(session) if not before else {
            name: getattr(before, name) for name in ("wifi", "wifi_off", "wifi_until", "wifi_blocks")}  # fmt: skip
        ends = [read_at + (rule.due(clock) - clock.now).total_seconds() for rule in rules if rule.kind and rule.until]
        ends += [wifi["wifi_until"].timestamp()] if wifi.get("wifi_until") else []
        household.note_due(min(ends, default=None))
        # A device that the router has forgotten can still be in a rule, and must stay visible.
        for rule in rules:
            for mac in rule.macs if rule.kind else ():
                if key := mac_key(mac):
                    devices.setdefault(key, Device(mac, "", "", False, "", 0))
        rows = []
        for key, device in devices.items():
            its = [rule for rule in rules if key in rule.keys and rule.enabled]
            rows.append(Row(
                device, "", mine=key in own, protected=False, new=False,
                cut=next((rule for rule in its if rule.kind in (DEVICE, HOME)), None),
                guest=next((rule for rule in its if rule.kind == GUEST), None),
                other_rule=next((rule.name or "-" for rule in its if not rule.kind), None),
                daily=(daily := next((rule.daily for rule in its if rule.daily), None)),
                resting=bool(daily and clock.right and daily.off_at(clock.now)), drifted=bool(daily) and drifted.get(key) == daily,
            ))  # fmt: skip
        self._note_own(any(row.mine and (row.cut or row.resting) for row in rows))
        rows = _named(_listed(rows, household.book()), book)
        still = {row.device.key for row in rows if row.cut or row.resting}
        home = Home(rows, clock, offset, tuple(left_out), usage=self._count(session, devices.values(), own, still),
                    here=network.own_address(), read_at=read_at, **wifi)
        go_on()
        read = not before or self._log_is_old(before, home)
        home = replace(home, presence=self._watch(session, home, read), log_at=self.pace.clock() if read else before.log_at)
        if arrived := [row.name for row in rows if row.new and row.device.key in new]:
            self.emit("devices_arrived", names=listed(arrived))
        return home

    def _send_names(self, session, devices, ruled):
        """Give the router the names that changed here. The router keeps the rule of a device next to
        its name, so while one is in a rule its name waits. Returns the devices as they are then."""
        book, sent, unsure = household.book(), {}, set()
        for key in book.unsent:
            device, name = devices.get(key), book.names.get(key)
            if not device or key in ruled or device.ruled:
                continue
            old = labels.read(device.label)
            if old == name or not (name or old):
                household.told(key, name, device.label)
                continue
            taken = {word.casefold() for k, d in devices.items() if k != key for word in (d.label, sent.get(k, ""))}
            label = labels.write(name, taken) if name else labels.write_none(device.host, taken)
            try:
                if label:
                    session.do(lambda r, device=device, label=label: r.save_label(device, label))
            except AppError as e:  # the next list shows whether it arrived
                if e.code != "router_refused":
                    unsure.add(key)
            sent[key] = label or ""
        now = {d.key: d for d in session.do(lambda r: r.devices())} if any(sent.values()) else devices
        for key in sent:
            # A name that the router does not take stays on this computer, and is not tried again.
            if key in now and key not in unsure:
                household.told(key, book.names.get(key), now[key].label)
        return now

    def measure(self, home):
        """The same home, counted again a little later, which tells what goes on now. Nothing else
        is asked."""
        devices, own = [row.device for row in home.rows], {row.device.key for row in home.rows if row.mine}
        still = {row.device.key for row in home.rows if row.cut or row.resting}
        with self._session() as session:
            home = replace(home, usage=self._count(session, devices, own, still) or home.usage)
            return replace(home, presence=self._watch(session, home) or home.presence)

    def _log_is_old(self, before, home):
        """Has somebody come or gone, or was the log not read for a while?"""
        there = [{row.device.key for row in one.rows if row.device.active} for one in (before, home)]
        return there[0] != there[1] or not 0 <= self.pace.clock() - before.log_at < LOG_AGE

    def _watch(self, session, home, read=False):
        """Add who is here to what is known from before, with the router's own log when it is read.
        Like the counts it is only worth knowing."""
        if session.presence:
            return session.presence
        now, log = self.pace.clock(), None
        try:
            if read and home.clock.right and (lines := session.do(lambda r: r.log(), renew=False)):
                log = timeline.read(lines, home.clock.now, now)
        except AppError:
            pass
        states = {
            row.device.key: timeline.AWAY if not row.device.active else
            timeline.BUSY if home.busy(row) else timeline.ONLINE for row in home.rows
        }  # fmt: skip
        on_air = [row.device.key for row in home.rows if row.device.active and row.device.wifi]
        try:
            session.presence = timeline.note(now, session.router_id, states, log, on_air)
        except OSError:
            return None
        return session.presence

    def _count(self, session, devices, own, cut):
        """Only worth knowing, so the list of devices never fails because of it. Once is enough
        for a cut, which reads the list before and after."""
        if session.usage:
            return session.usage
        try:
            ways, moved = session.do(lambda r: r.traffic(), renew=False), network.own_traffic()
            count = usage.Count(self.pace.clock(), ways, {key: moved[key] for key in own if key in moved})
            session.usage = usage.note(count, session.router_id, devices, own, cut, household.book().hubs) if ways else None
            return session.usage
        except (AppError, OSError):
            return None

    def _note_own(self, cut):
        """The watcher must not take a cut of this computer for a broken line."""
        old = household.cuts().own_since
        household.note_own(old or self.pace.clock() if cut else None)

    @staticmethod
    def _wifi(session):
        """Extra knowledge: a router that does not tell still shows its devices."""
        kept = household.wifi_open()
        until = datetime.fromtimestamp(kept.until) if kept and kept.until else None
        try:
            lists = {one.id: one for one in session.do(lambda r: r.wifi_lists())}
        except AppError:
            return {"wifi_until": until}
        used = [one for one in lists.values() if one.enabled]
        if kept:
            left = [one for one in kept.lists if one.id in lists and not lists[one.id].enabled]
            if len(left) < len(kept.lists):  # brought back from somewhere else
                household.note_wifi_open(left, kept.until)
            off = [replace(lists[one.id], entries=lists[one.id].entries or one.entries) for one in left]
        else:
            # Turned off from the phone, or on the router's page. A list that kept devices out
            # must never become one that lets them in.
            off = [] if used else [one for one in lists.values() if one.entries and one.policy == one.ONLY_THESE]
        return {"wifi": tuple(one for one in used if one.lets_in), "wifi_off": tuple(off),
                "wifi_until": until if off else None,
                "wifi_blocks": any(not one.lets_in for one in used)}  # fmt: skip

    def _own(self, devices):
        """Which of these is this computer. An address that it has now may have belonged to
        another device before, and the router still lists that one."""
        cards = {mac_key(mac) for mac in network.own_macs()}
        if found := {d.key for d in devices if d.key in cards}:
            return found
        ip = network.own_address()
        return {d.key for d in devices if d.active and ip and d.ip == ip}

    def _offset(self, clock):
        return datetime.fromtimestamp(self.pace.clock()) - clock.now

    def _tidy(self, session, clock):
        """Delete the rules that have ended: next week they would cut the same hours again.
        A guest whose time is over stays offline, and daily hours stay too, so another rule takes
        over first."""
        rules = session.do(lambda r: r.rules())
        ended = [rule for rule in rules if rule.ended(clock)]
        for rule in ended:
            after = None
            if rule.kind == GUEST:
                after = cut_rule(DEVICE, rule.macs, clock.now, None, rule.daily)
            elif rule.daily:
                after = daily_rule(rule.macs, rule.daily)
            if after and rule.macs and self._save(session, after, instead=rule.id).id == rule.id:
                continue
            self._send(session, lambda r, rule=rule: r.remove_rule(rule.id))
        closer = [rule for rule in map(lambda rule: rule.closer(clock), rules) if rule]
        for rule in closer:
            self._save(session, rule, instead=rule.id)
        if not ended and not closer:
            return rules
        rules = session.do(lambda r: r.rules())
        if not ended:
            return rules
        self.emit("cuts_tidied")
        return rules

    def _utc(self):
        """Minutes that this computer's clock is ahead of UTC now."""
        return round(datetime.fromtimestamp(self.pace.clock()).astimezone().utcoffset().total_seconds() / 60)

    def _keep_hours(self, session, clock, rules, offset):
        """Daily hours are on the router's clock. When the clocks here go forward or back and that
        one does not, they are written again, so that they stay the same here. Whoever does it first,
        this program or the app, the other one finds hours that it does not know and leaves them.
        Returns the rules as they are then, and who still has hours that are wrong now."""
        if not clock.right:
            return rules, {}
        zone, old, seen, late = _zone(clock, offset), household.hours(), {}, {}
        wrong, failed = {}, False
        for rule in rules:
            for mac in rule.macs if rule.kind and rule.daily and rule.enabled else ():
                there, before = old.seen.get(mac_key(mac), (None, zone))
                if there != str(rule.daily) or before == zone:
                    seen[mac_key(mac)] = str(rule.daily), zone
                    continue
                seen[mac_key(mac)] = there, before
                if rule.kind == DAILY and SUMMER[0] <= abs(zone - before) <= SUMMER[1]:  # a cut ends first
                    late.setdefault(rule.daily.shifted(before - zone), []).append(mac)
                    wrong[mac_key(mac)] = rule.daily
        for daily, macs in late.items():
            if not daily.possible:
                continue
            try:
                self._take_over(session, daily_rule(macs, daily))
            except AppError as e:
                failed = True
                self.emit("hours_not_moved", problem=e)
                continue
            for key in map(mac_key, macs):
                seen[key] = str(daily), zone
                del wrong[key]
        household.note_hours(household.Hours(old.utc if failed else self._utc(), seen))
        if sum(map(len, late.values())) > len(wrong):
            self.emit("hours_moved")
            rules = session.do(lambda r: r.rules())
        return rules, wrong

    def _send(self, session, action):
        try:
            session.do(action)
        except NoReply:
            self.emit("no_reply_checking")  # reading the rules again shows whether it worked

    # --- one device, or everyone else ------------------------------------------------

    def cut(self, keys, length, sure=False):
        """Keep these addresses offline for `length` (a timedelta), or until restored for None.
        For a whole person pass all of `Row.mates`. `sure` is needed for this computer and for
        protected devices."""
        with self._session() as session:
            home = self._look(session)
            rows = self._rows(home, keys, sure)
            self._cut(session, DEVICE, rows, self._end(home, length, LONGEST), home)
            return self._look(session)

    def cut_until(self, keys, until, person=False, sure=False):
        """For a plan (`plans.py`): offline until this moment, in seconds since 1970, which the
        router follows by itself from now on. Returns the names of those that were not yet."""
        wish = Wish(until, *(((), tuple(keys)) if person else (tuple(keys), ())), sure=sure)
        done = self.cut_batch([wish])[0][0]
        if done.guarded and not done.keys:
            raise AppError("device_guarded", name=done.guarded[0])
        return listed(done.names)

    def cut_batch(self, wishes, free=()):
        """Everything that is due now, in one login and with as few rules as possible: first end the
        cuts of `free`, each (addresses, the moment until which they were cut), then carry out the
        `Wish`es. Who is cut for longer already stays so, and a guest or a device with a rule from
        the router's own page is left alone. A protected device that was not agreed to never keeps
        the others from being cut. Returns what became of each wish, and the devices as they are then."""
        with self._session() as session:
            home = self._look(session)
            if not home.clock.right and wishes:
                raise AppError("router_clock_wrong")
            for keys, until in free:
                home = self._end_planned(session, home, self._planned(home, keys, False), until)
            groups, results = {}, []
            for wish in wishes:
                try:
                    results.append(self._sort(home, wish, groups))
                except AppError as e:
                    results.append(Done(problem=e))
            last = {}  # one that is wanted twice is offline until the later end
            for end, rows in groups.items():
                for row in rows:
                    if row.device.key not in last or last[row.device.key][0] < end:
                        last[row.device.key] = end, row
            for wanted in sorted({end for end, _ in last.values()}):
                self._cut(session, DEVICE, [row for end, row in last.values() if end == wanted], wanted, home)
            return results, self._look(session) if last else home

    @staticmethod
    def names(names):
        return listed(names)

    def _sort(self, home, wish, groups):
        """Who of a wish has to be cut: they join the others in `groups` with the same end."""
        end, rows = home.there(wish.until), self._wanted(home, wish)
        guarded = [row for row in rows if row.guarded and not wish.sure]
        rows = [row for row in rows if row not in guarded and not (row.other_rule or row.guest)]
        if end - home.clock.now < timedelta(seconds=30):
            rows = []  # as good as over
        end = end_of(home.clock.now, end - home.clock.now)
        there = [row for row in rows if row.cut and row.cut.until and abs(row.cut.until - end) <= NEARLY]
        asleep = [row for row in rows if row.daily and not row.cut and not row.daily.leaves(home.clock.now, end)]
        cut = [row for row in rows if row not in there and row not in asleep and not (row.cut and _outlasts(row.cut, end))]
        groups.setdefault(end, []).extend(cut)
        return Done(*(tuple(dict.fromkeys(row.name for row in some)) for some in (cut, asleep, guarded)),
                    keys=tuple(row.device.key for row in (*cut, *there)))  # fmt: skip

    def _wanted(self, home, wish):
        if wish.who == ALL:
            return list(home.rows)
        if wish.who == OTHERS:
            if not any(row.mine for row in home.rows):
                raise AppError("own_device_unknown")
            return [row for row in home.rows if not row.guarded and row.device.key not in wish.keep]
        return list(dict.fromkeys((*self._planned(home, wish.keys, False), *self._planned(home, wish.people, True))))

    def end_planned(self, keys, until, person=False):
        """Bring back whom a plan has cut until this moment. Every other cut stays."""
        with self._session() as session:
            home = self._look(session)
            return self._end_planned(session, home, self._planned(home, keys, person), until)

    def _end_planned(self, session, home, rows, until):
        end = home.there(until)
        mine = [row.device.key for row in rows
                if row.cut and row.cut.kind == DEVICE and row.cut.until and abs(row.cut.until - end) <= NEARLY]  # fmt: skip
        if not mine:
            return home
        self._free(session, frozenset(mine), {DEVICE})
        return self._look(session)

    @staticmethod
    def _planned(home, keys, person):
        """The rows for these addresses, also of a device that the router has forgotten."""
        if person:
            keys = [mate for key in keys for mate in (home.row(key).mates if home.row(key) else (key,))]
        return [home.row(key) or replace(_blank(key), name=key) for key in dict.fromkeys(keys)]

    def welcome(self, keys, length):
        """Guests: online for `length` and offline after it. The router ends it by itself."""
        with self._session() as session:
            home = self._look(session)
            if length is None:
                raise AppError("cut_length", days=MAX_CUT.days)
            rows = self._rows(home, keys, False)
            if daily := [row.name for row in rows if row.daily]:
                raise AppError("guest_daily", name=daily[0])
            self._cut(session, GUEST, rows, self._end(home, length), home)
            return self._look(session)

    def set_daily(self, keys, daily, sure=False):
        """Hours without internet that come back by themselves: a `Daily` on this computer's
        clock, or None for no more. A cut that is under way goes on, and they wait behind it."""
        with self._session() as session:
            home = self._look(session)
            rows = self._rows(home, keys, sure or daily is None)
            if daily:
                if not home.clock.right:
                    raise AppError("router_clock_wrong")
                here, daily = daily, daily.shifted(-home.zone)
                if not daily.possible:
                    raise AppError("daily_clock" if here.possible else "daily_midnight")
                if guests := [row.name for row in rows if row.guest]:
                    raise AppError("daily_guest", name=guests[0])
            groups = {}
            for row in rows:
                groups.setdefault(row.cut and row.cut.id, []).append(row)
            for group in groups.values():
                cut, macs = group[0].cut, [row.device.mac for row in group]
                if cut:
                    rule = cut_rule(cut.kind, macs, home.clock.now, cut.until, daily)
                elif daily:
                    rule = daily_rule(macs, daily)
                else:
                    self._drop(session, frozenset(row.device.key for row in group), {DAILY})
                    continue
                self._take_over(session, rule)
            notes = household.hours()  # what the user says now counts, and nothing from before
            household.note_hours(replace(notes, seen={k: v for k, v in notes.seen.items() if k not in keys}))
            return self._look(session)

    def _take_over(self, session, rule, alone=False):
        """Make this the only rule of its devices: which of two would count is up to the router."""
        instead = ""
        if rule.daily:  # these need rules of their own, and the router has room for only a few
            rules = session.do(lambda r: r.rules())
            instead = next((r.id for r in rules if r.kind and r.keys <= rule.keys), "")
        self._save(session, rule, instead, alone)
        self._drop(session, rule.keys, {DEVICE, HOME, GUEST, DAILY}, keep={rule.name})

    @staticmethod
    def _rows(home, keys, sure):
        rows = [home.row(key) for key in dict.fromkeys(keys)]
        if not rows or None in rows:
            raise AppError("device_gone")
        for row in rows:
            if row.guarded and not sure:
                raise AppError("device_guarded", name=row.name)
            if row.other_rule:
                raise AppError("device_other_rule", name=row.name, rule=row.other_rule)
        return rows

    def cut_others(self, length):
        """Everyone except this computer and the protected devices."""
        return self._cut_home(length, lambda row: not row.guarded)

    def cut_all(self, length):
        """Everyone, this computer included. Not by disconnecting the line: a router that is set
        to "always online" dials again within a minute, and has no end for it. The router's own
        page still opens, so this can be undone from inside the home without a reset."""
        return self._cut_home(length, lambda row: True)

    def _cut_home(self, length, chosen):
        with self._session() as session:
            home = self._look(session)
            if not any(row.mine for row in home.rows):
                raise AppError("own_device_unknown")
            end = self._end(home, length)
            wanted = [row for row in home.rows if chosen(row)]
            longer = [r for r in wanted if r.cut and r.cut.kind == DEVICE and _outlasts(r.cut, end)]
            rows = [r for r in wanted if not r.other_rule and r not in longer]
            if not rows:
                raise AppError("nobody_to_cut")
            self._cut(session, HOME, rows, end, home)
            return self._look(session, [r.name for r in wanted if r.other_rule])

    def _check_length(self, length, most=MAX_CUT):
        if not timedelta(minutes=1) <= length <= most:
            raise AppError("cut_length" if most == MAX_CUT else "cut_length_long", days=most.days)

    def _end(self, home, length, most=MAX_CUT):
        if length is None:
            return None
        self._check_length(length, most)
        if not home.clock.right:
            raise AppError("router_clock_wrong")
        return end_of(home.clock.now, length)

    def _cut(self, session, kind, rows, end, home):
        """One rule for all, and one more for each kind of daily hours among them."""
        groups = {}
        for row in rows:
            groups.setdefault(row.daily, []).append(row.device.mac)
        rules = [cut_rule(kind, macs, home.clock.now, end, daily) for daily, macs in groups.items()]
        for rule in rules:
            self._take_over(session, rule, alone=kind == HOME)
        if kind == HOME:  # an earlier cut of everyone else may have had other devices in it
            self._free(session, None, {HOME}, keep={rule.name for rule in rules})

    def _save(self, session, rule, instead="", alone=False):
        """Returns what was saved. It joins a rule with the same name, unless it should be `alone`,
        or takes the place of the one with the id `instead`, which works on a router that has no
        room for another."""
        rules = session.do(lambda r: r.rules())
        if twin := next((r for r in rules if r.name == rule.name), None):
            # Cuts with the same end share a rule: names stay different and rules are few.
            old = () if alone else [m for m in twin.macs if mac_key(m) not in rule.keys]
            rule = replace(rule, id=twin.id, macs=(*old, *rule.macs))
        else:
            rule = replace(rule, id=instead)
        self._send(session, lambda r: r.save_rule(rule))
        self._wait_for(session, lambda rules: any(rule.same_as(r) for r in rules), "cut_unconfirmed")
        return rule

    def _wait_for(self, session, fine, problem):
        for check in range(CHECKS):
            if check:
                self.pace.sleep_through(1)
            if fine(session.do(lambda r: r.rules())):
                return
        raise AppError(problem)

    def _free(self, session, keys, kinds, keep=()):
        """End cuts for these devices, or for all of them for None. Their daily hours go on."""
        for rule in session.do(lambda r: r.rules()):
            if rule.kind in kinds and rule.daily and rule.name not in keep:
                if macs := [m for m in rule.macs if keys is None or mac_key(m) in keys]:
                    whole = len(macs) == len(rule.macs)
                    self._save(session, daily_rule(macs, rule.daily), instead=rule.id if whole else "")
        self._drop(session, keys, kinds, keep)

    def _drop(self, session, keys, kinds, keep=()):
        """Take devices out of our rules, or all of them for None. Safe to repeat."""
        def affected():
            return [
                rule for rule in session.do(lambda r: r.rules())
                if rule.kind in kinds and rule.name not in keep and (keys is None or rule.keys & keys)
            ]  # fmt: skip

        for _ in range(CHECKS):
            rules = affected()
            for rule in rules:
                left = () if keys is None else tuple(m for m in rule.macs if mac_key(m) not in keys)
                if left:
                    self._send(session, lambda r, new=replace(rule, macs=left): r.save_rule(new))
                else:
                    self._send(session, lambda r, rule=rule: r.remove_rule(rule.id))
            if not rules:
                return
        if affected():
            raise AppError("restore_unconfirmed")

    def restore(self, keys):
        """Online again without an end, also for a guest. Daily hours stay as they are."""
        with self._session() as session:
            self._free(session, frozenset(keys), {DEVICE, HOME, GUEST})
            return self._look(session)

    def allow(self, keys, on):
        """Put addresses on the router's own Wi-Fi list, or take them off, whether the list is in
        use or not. Neither this computer, a protected device nor the last entry is ever taken off."""
        keys = frozenset(keys)
        with self._session() as session:
            home = self._look(session)
            if not (home.wifi or home.wifi_off):
                raise AppError("wifi_open")
            guarded = [r for r in home.rows if r.guarded and r.device.key in keys]
            if guarded and not on:
                raise AppError("wifi_guarded", name=guarded[0].name)
            own = [r.device.key for r in home.rows if r.mine]
            for old in (*home.wifi, *home.wifi_off):
                new = old.with_keys(sorted(keys)) if on else old.without(keys)
                if len(new.entries) > new.MOST:
                    raise AppError("wifi_full", most=new.MOST)
                if not on and not own:
                    raise AppError("own_device_unknown")
                if not new.entries:
                    raise AppError("wifi_last")
                if not new.same_as(old):
                    household.keep_wifi_lists((*home.wifi, *home.wifi_off))
                    self._save_wifi(session, old, new)
                    if not new.enabled:
                        self._note_off([new])
            return self._look(session)

    @staticmethod
    def _note_off(lists, **until):
        """Remember these lists for the time when they are used again."""
        kept = household.wifi_open() or household.WifiOpen(())
        ids = {one.id for one in lists}
        others = [one for one in kept.lists if one.id not in ids]
        household.note_wifi_open([*others, *lists], until.get("until", kept.until))

    def open_wifi(self, length):
        """Let in everybody who has the password: for `length`, or until `close_wifi` for None.
        The router has no timer for it, so this program ends it, here or in the watcher."""
        if length is not None:
            self._check_length(length)
        with self._session() as session:
            home = self._look(session)
            if not (home.wifi or home.wifi_off):
                raise AppError("wifi_no_list")
            until = None if length is None else self.pace.clock() + length.total_seconds()
            if home.wifi:
                household.keep_wifi_lists(home.wifi)
            # Before the router is told: a list that it forgets would otherwise be lost.
            self._note_off([one.switched(False) for one in (*home.wifi, *home.wifi_off)], until=until)
            try:
                for one in home.wifi:
                    self._save_wifi(session, one, one.switched(False))
            except AppError:
                with contextlib.suppress(AppError):
                    self._look(session)  # nothing says "open" about a list that is still in use
                raise
            return self._look(session)

    def close_wifi(self):
        """Let in only the devices on the lists again. Never without this computer or a
        protected device that is on the Wi-Fi now."""
        with self._session() as session:
            home = self._look(session)
            if not home.wifi_off:
                raise AppError("wifi_no_list")
            if not any(r.mine for r in home.rows):
                raise AppError("own_device_unknown")
            if locked := [r.name for r in home.shut_out if r.guarded]:
                raise AppError("wifi_lockout", name=", ".join(dict.fromkeys(locked)))
            for one in home.wifi_off:
                self._save_wifi(session, one, one.switched(True))
            return self._look(session)

    def _save_wifi(self, session, old, new):
        self._send(session, lambda r: r.save_wifi_list(new))
        now = self._wifi_list(session, new)
        if now and new.became(now):
            return
        if now and not old.became(now):  # somebody was lost, or the mode changed
            self._send(session, lambda r: r.save_wifi_list(old))
            self._wifi_list(session, old)
        raise AppError("wifi_unconfirmed")

    def _wifi_list(self, session, wanted):
        """The list as it is on the router once it looks like `wanted`, or after a minute."""
        def read(router):
            return next((one for one in router.wifi_lists() if one.id == wanted.id), None)

        return self._settled(session, read, wanted.became)

    def _settled(self, session, read, fine):
        """What the router says once that is `fine`, or after a minute. It may not answer at all
        for a while, because such a change can restart the Wi-Fi."""
        found = None
        for check in range(WIFI_CHECKS):
            if check:
                self.pace.sleep_through(WIFI_PAUSE)
            try:
                found = session.do(read)
            except NoReply:
                continue
            if found and fine(found):
                break
        return found

    # --- the guest network, and the DNS of the home -----------------------------------

    def guest_wifi(self):
        with self._session() as session:
            return session.do(lambda r: r.guest_wifi())

    def switch_guest_wifi(self, on):
        """Only its switch, never its name or password. A network that anybody could enter is
        never turned on. Returns the `GuestWifi` as it is then."""
        with self._session() as session:
            old = session.do(lambda r: r.guest_wifi())
            if not old:
                raise AppError("guest_wifi_none")
            if on and not old.safe:
                raise AppError("guest_wifi_open" if old.open else "guest_wifi_weak")
            if old.on == on:
                return old
            new = old.switched(on)
            self._send(session, lambda r: r.save_guest_wifi(new))
            now = self._settled(session, lambda r: r.guest_wifi(), new.same_as)
            if now and new.same_as(now):
                return now
            if on and now and now.on:  # on, but not as it was: nobody knows who could enter
                self._send(session, lambda r: r.save_guest_wifi(old))
                self._settled(session, lambda r: r.guest_wifi(), lambda found: not found.on)
            raise AppError("guest_wifi_unconfirmed")

    def home_dns(self):
        with self._session() as session:
            return session.do(lambda r: r.home_dns())

    def set_home_dns(self, choice):
        """One of `homenet.PROTECTIVE`, or None for what was there before. The line of the
        provider and its login are not touched. Returns the `HomeDns` as it is then."""
        servers = homenet.PROTECTIVE.get(choice)
        if servers and not any(map(homenet.answers, servers)):
            raise AppError("dns_silent")  # the whole home would lose the internet
        with self._session() as session:
            old = session.do(lambda r: r.home_dns())
            if not old.used:
                raise AppError("dns_unused")
            if servers and not old.choice:
                household.note_dns_before(old.servers)
            if not servers and not old.choice:
                return old
            new = old.with_servers(servers or household.dns_before() or ())
            if new.same_as(old):
                return old
            self._send(session, lambda r: r.save_home_dns(new))
            now = self._settled(session, lambda r: r.home_dns(), new.same_as)
            if now and new.same_as(now):
                return now
            if now and not old.same_as(now):  # something else changed too
                self._send(session, lambda r: r.save_home_dns(old))
                self._settled(session, lambda r: r.home_dns(), old.same_as)
            raise AppError("dns_unconfirmed")

    def restore_others(self):
        """End the cut of the home. A device that was cut on its own stays cut."""
        return self._restore({HOME})

    def restore_all(self):
        return self._restore({DEVICE, HOME})

    def _restore(self, kinds):
        with self._session() as session:
            self._free(session, None, kinds)
            return self._look(session)

    # --- what time brings -------------------------------------------------------------

    def is_due(self):
        due, notes = household.cuts().due, household.hours()
        return due is not None and due <= self.pace.clock() or bool(notes.seen) and notes.utc != self._utc()

    def catch_up(self):
        """End what has reached its time. For the watcher, and for a window that just opened."""
        if self.is_due():
            home = self.look(send=False)
            if home.wifi_off and home.wifi_until and home.wifi_until.timestamp() <= self.pace.clock():
                self._close_on_time()

    def _close_on_time(self):
        try:
            self.close_wifi()
        except AppError as e:
            if e.code in ("wifi_lockout", "own_device_unknown"):
                self._note_off([], until=None)  # only the user can solve that, so it is not repeated
                self.look(send=False)  # finds what else has an end
            raise
        self.emit("wifi_closed")

    # --- seeing how this router answers -------------------------------------------------

    def report(self):
        """How the router answers, without changing anything and without any address, name or
        password in it, so that it can be shown to others. Yields (text key, parameters)."""
        with self._session() as session:
            replies = session.do(lambda r: r.raw_replies())
            parts = {}
            for name in ("devices", "rules", "clock"):
                try:
                    parts[name] = session.do(lambda r, name=name: getattr(r, name)())
                except AppError as e:
                    parts[name] = e
        devices, rules, clock = parts["devices"], parts["rules"], parts["clock"]
        fine = not any(isinstance(part, AppError) for part in parts.values())
        if fine:
            mine = bool(self._own(devices))
            yield "report_devices", {"count": len(devices), "online": sum(d.active for d in devices)}
            yield "report_mine" if mine else "own_device_unknown", {}
            yield "report_rules", {"count": len(rules), "own": sum(bool(r.kind) for r in rules)}
            if clock.right:
                minutes = round(self._offset(clock).total_seconds() / 60)
                yield "report_clock", {"minutes": minutes}
            else:
                yield "router_clock_wrong", {}
            fine = mine and clock.right
        for name, part in parts.items():
            if isinstance(part, AppError):
                yield "report_failed", {"what": name, "problem": part}
        yield "report_ready" if fine else "report_not_ready", {}
        for path, reply in replies.items():
            shown = reply.code if isinstance(reply, AppError) else shape(reply)
            yield "report_shape", {"what": path, "shape": shown}


# Values that say how the router works and nothing about the people who use it.
_OPEN = {"TimeMode", "AddressSource", "Status", "PPPTrigger", "ConnectionStatus", "ConnectionType",
         "AccessStatus", "IconType", "Layer2Interface", "TimeZone"}  # fmt: skip


def shape(value, name=""):
    """What a reply looks like, with the values left out."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{key}: {shape(v, key)}" for key, v in value.items()) + "}"
    if isinstance(value, list):
        return f"[{len(value)}x " + " | ".join(dict.fromkeys(shape(v) for v in value)) + "]"
    if value is None or isinstance(value, bool) or value in ("", 0, 1, "0", "1"):
        return repr(value)
    if isinstance(value, int | float):
        return "number"
    if name == "CurrentLocalTime":
        return re.sub(r"\d", "9", value)
    if mac_key(value):
        return "address " + re.sub("[0-9A-Fa-f]", "x", value)
    if re.fullmatch(r"\d\d?:\d\d", value) or name in _OPEN and re.fullmatch(r"[\w:+ -]{1,30}", value):
        return repr(value)
    return "text"  # not even its length: passwords are among these
