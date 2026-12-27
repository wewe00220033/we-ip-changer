"""Devices on the home network, and router rules that keep them offline for a while.

A router rule lists the times when a device IS allowed online, and it repeats every week. The
router follows it by itself, so a timed cut ends on time even when this computer is off. The
rule has to be deleted within a week after that, or the same hours would be cut again.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta

from we_ip_changer import daily as hours
from we_ip_changer.daily import LAST_MINUTE, NEVER

MAX_CUT = timedelta(days=6)  # a rule only knows days of the week
# Such a cut is without an end on the router, with the day in its name. When only six days are
# left, whichever of the two programs looks next gives it its real hours, see `Rule.closer`.
LONGEST = timedelta(days=30)
ALL_DAY = 0, LAST_MINUTE
RANDOM_BIT = 0x02  # set in addresses that a device made up instead of the factory

DEVICE, HOME, GUEST, DAILY = "dev", "home", "guest", "daily"
# A cut also remembers the daily hours of its devices, because a device has only one rule. When
# the cut is over, this program puts the rule for the daily hours back.
_NAME = re.compile(
    rf"weip-(?:(?P<kind>{DEVICE}|{HOME}|{GUEST})-(?P<end>open|\d{{12}})(?:-{DAILY}-(?P<too>{hours.WRITTEN}))?"
    rf"|{DAILY}-(?P<only>{hours.WRITTEN}))"
)
_STAMP = "%Y%m%d%H%M"


# Signs that nobody sees. Arabic chats and web pages put them around numbers to keep their order.
MARKS = dict.fromkeys([0x200B, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF])


def unmarked(value):
    """The text as it looks. The joiners inside emoji and Persian words stay."""
    return str(value or "").translate(MARKS)


def mac_key(mac):
    """The same address in one spelling, or "" when it is not one."""
    digits = re.sub(r"[\s:.-]", "", unmarked(mac)).upper()
    return ":".join(re.findall("..", digits)) if re.fullmatch(r"[0-9A-F]{12}", digits) else ""


def one_device(key):
    """False for addresses that mean several devices, or none."""
    return bool(key) and not int(key[:2], 16) & 1 and key != "00:00:00:00:00:00"


@dataclass(frozen=True)
class Device:
    mac: str  # as the router writes it
    name: str
    ip: str
    active: bool
    source: str  # "DHCP" or "Static"
    lease: int  # seconds
    port: str = ""  # how it reaches the router: "SSID1", "LAN4"
    host: str = ""  # what the device calls itself
    signal: int | None = None  # of its Wi-Fi in dBm, for one that is on the router's own
    rate: str = ""  # the speed that it agreed on with the router, in Mbps
    label: str = ""  # the name that somebody gave it on the router, see `labels.py`
    ruled: bool = False  # the router keeps the rule of this device together with that name
    raw: dict = field(default_factory=dict, repr=False, compare=False)  # as the router sent it

    @property
    def key(self):
        return mac_key(self.mac)

    @property
    def wired(self):
        """By cable, or through another access point that hangs on this cable."""
        return self.port.upper().startswith("LAN")

    @property
    def wifi(self):
        return self.port.upper().startswith("SSID")

    @property
    def made_up_mac(self):
        """Phones do this for privacy. Such an address can change, and a cut would not follow."""
        return bool(int(self.key[:2], 16) & RANDOM_BIT)


@dataclass(frozen=True)
class Clock:
    """The router's own time, which its rules follow."""

    now: datetime
    status: str

    @property
    def right(self):
        """A router that has not reached a time server yet starts years in the past."""
        return self.now.year >= 2026 and not re.match("unsync|error", self.status, re.IGNORECASE)


@dataclass(frozen=True)
class Rule:
    """`week` has (first, last) allowed minute of the day from Monday to Sunday."""

    id: str
    name: str
    macs: tuple
    week: tuple
    enabled: bool = True

    @property
    def keys(self):
        return frozenset(map(mac_key, self.macs))

    @property
    def kind(self):
        """DEVICE, HOME, GUEST or DAILY, and None for a rule that this program did not make."""
        found = _NAME.fullmatch(self.name)
        if not found or (found["too"] or found["only"]) and not self.daily:
            return None  # hours that this program would never write
        return found["kind"] or DAILY

    @property
    def daily(self):
        """The `Daily` hours of its devices, on the router's clock."""
        found = _NAME.fullmatch(self.name)
        return hours.read(found["too"] or found["only"]) if found else None

    @property
    def until(self):
        """When it ends, on the router's clock. None for one that lasts until it is removed."""
        found = _NAME.fullmatch(self.name)
        return datetime.strptime(found["end"], _STAMP) if found and found["end"] not in (None, "open") else None

    @property
    def far(self):
        """When there are six days left of a cut that is longer than the router can count, on the
        router's clock. None when it knows the hours already."""
        if self.kind not in (DEVICE, HOME) or not self.until or any(day != NEVER for day in self.week):
            return None
        return datetime.combine(self.until.date() - MAX_CUT, time())

    def closer(self, clock):
        """This rule with the hours of its end, once the router can follow them, or None."""
        if not self.far or not clock.right or clock.now < self.far or self.ended(clock):
            return None
        real = replace(cut_rule(self.kind, self.macs, clock.now, self.until, self.daily), id=self.id)
        return None if real.same_as(self) else real

    def due(self, clock):
        """When something has to be done about it, on the router's clock."""
        return self.far if self.far and self.far > clock.now else self.until

    def ended(self, clock):
        return bool(self.kind and self.until and clock.right and self.until <= clock.now)

    def same_as(self, other):
        return (self.name, self.keys, self.week, self.enabled) == (
            other.name, other.keys, other.week, other.enabled,
        )  # fmt: skip


@dataclass(frozen=True)
class WifiList:
    """The addresses that one Wi-Fi network lets in, or keeps out, whatever the password."""

    id: str
    band: str
    enabled: bool
    policy: int
    entries: tuple  # each one as the router sent it

    ONLY_THESE = 1  # the router's page calls it "Only allow specific computers in the WLAN"
    MOST = 32

    @property
    def lets_in(self):
        """Is everyone who is not on it kept out?"""
        return self.enabled and self.policy == self.ONLY_THESE

    def switched(self, on):
        """In use, or left alone so that everybody who has the password may join."""
        return replace(self, enabled=on, policy=self.ONLY_THESE)

    @property
    def keys(self):
        return frozenset(mac_key(e.get("MACAddress")) for e in self.entries)

    def with_keys(self, keys):
        """In the spelling that the list already uses."""
        small = any(str(e.get("MACAddress")).islower() for e in self.entries)
        new = [{"MACAddress": k.lower() if small else k} for k in keys if k not in self.keys]
        return replace(self, entries=(*self.entries, *new))

    def without(self, keys):
        return replace(self, entries=tuple(e for e in self.entries if mac_key(e.get("MACAddress")) not in keys))

    def same_as(self, other):
        return (self.id, self.enabled, self.policy, self.keys) == (
            other.id, other.enabled, other.policy, other.keys,
        )  # fmt: skip

    def became(self, now):
        """Is `now` what the router should make of this? While a list is not in use, it may
        forget who was on it, so that is kept on this computer."""
        if self.enabled or now.enabled:
            return now.same_as(self)
        return now.id == self.id and (not now.entries or now.keys == self.keys)


def end_of(now, length):
    """The end of a cut in whole minutes, never earlier than asked, and at most six days on unless
    it is one of the long ones."""
    end = now + length
    if end.second or end.microsecond:
        end = end.replace(second=0, microsecond=0) + timedelta(minutes=1)
    if end.hour * 60 + end.minute == LAST_MINUTE:
        end += timedelta(minutes=1)  # nothing would be left of that day to allow
    if length > MAX_CUT:
        return end
    latest = datetime.combine(now.date() + MAX_CUT, time(23, 58))
    return min(end, latest)


def week_until(now, end):
    """Allowed times that keep a device offline from now until `end`, or always when it is None
    or further away than a week can say."""
    if end is None or end.date() - now.date() > MAX_CUT:
        return (NEVER,) * 7
    week = [ALL_DAY] * 7
    for days in range((end.date() - now.date()).days):
        week[(now + timedelta(days=days)).weekday()] = NEVER
    minute = end.hour * 60 + end.minute
    if minute:
        week[end.weekday()] = minute, LAST_MINUTE
    return tuple(week)


def guest_week(now, end):
    """The other way round: online from now until `end`, and offline after it."""
    week = [NEVER] * 7
    for days in range((end.date() - now.date()).days):
        week[(now + timedelta(days=days)).weekday()] = ALL_DAY
    if minute := end.hour * 60 + end.minute:
        week[end.weekday()] = 0, minute
    return tuple(week)


def cut_rule(kind, macs, now, end, daily=None):
    """Both programs, this one and the Android app, know their rules by these names."""
    name = f"weip-{kind}-{end.strftime(_STAMP) if end else 'open'}"
    week = guest_week(now, end) if kind == GUEST else week_until(now, end)
    if daily:
        name, week = f"{name}-{DAILY}-{daily}", hours.both(week, daily.week)
    return Rule("", name, tuple(macs), week)


def daily_rule(macs, daily):
    return Rule("", f"weip-{DAILY}-{daily}", tuple(macs), daily.week)
