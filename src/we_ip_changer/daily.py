"""Hours without internet that come back every week, such as 22:00 to 06:00.

The router keeps one allowed period for each day of the week. So these hours must reach midnight:
what is left of each day is then one period. Hours in the middle of a day would leave two.
"""

import re
from dataclasses import dataclass, replace
from datetime import timedelta

DAY = 24 * 60
LAST_MINUTE = DAY - 1  # the latest time that fits in a rule
# One minute at 4 am. Whether a day without any allowed time means "never" or "always" is up to
# the router, so every day of a rule has a time, and the shortest one stands for "never".
NEVER = 4 * 60, 4 * 60 + 1
EVERY_DAY = (True,) * 7
WRITTEN = r"\d{4}-\d{4}-[01]{7}"  # inside the name of a rule, where both programs find it


def clock_text(minute):
    return f"{minute // 60:02}:{minute % 60:02}"


@dataclass(frozen=True)
class Daily:
    start: int  # minutes since midnight
    end: int
    days: tuple = EVERY_DAY  # from Monday: whether it starts on that day

    @property
    def daytime(self):
        """Fine hours, but the router alone cannot keep them: they do not reach midnight."""
        return 0 < self.start < self.end < DAY and any(self.days)

    @property
    def possible(self):
        """Does it fit in one rule?"""
        good = 0 <= self.start < DAY and 0 <= self.end < LAST_MINUTE and len(self.days) == 7
        return good and any(self.days) and self.start != self.end and (self.end < self.start or not self.start)

    @property
    def week(self):
        """The first and the last allowed minute of each day."""
        if not self.start:
            return tuple((self.end if on else 0, LAST_MINUTE) for on in self.days)
        return tuple(
            (self.end if self.days[day - 1] else 0, self.start if self.days[day] else LAST_MINUTE) for day in range(7)
        )

    def off_at(self, moment):
        minute, day = moment.hour * 60 + moment.minute, moment.weekday()
        if not self.start:
            return self.days[day] and minute < self.end
        return self.days[day] and minute >= self.start or self.days[day - 1] and minute < self.end

    def leaves(self, start, end):
        """Is there a whole minute between these moments that the hours do not cover?"""
        moment, last = start.replace(second=0, microsecond=0) + timedelta(minutes=start.second > 0), end - timedelta(minutes=1)
        while moment <= last:
            if not self.off_at(moment):
                return True
            moment += timedelta(minutes=1)
        return False

    def shifted(self, minutes):
        """The same hours on a clock that is this much ahead, perhaps on another day."""
        over, start = divmod(self.start + minutes, DAY)
        days = tuple(self.days[(day - over) % 7] for day in range(7))
        return replace(self, start=start, end=(self.end + minutes) % DAY, days=days)

    def __str__(self):
        times = (clock_text(minute).replace(":", "") for minute in (self.start, self.end))
        return "-".join((*times, "".join("01"[on] for on in self.days)))


def read(written):
    """What `str` made of it, or None."""
    if not re.fullmatch(WRITTEN, written or ""):
        return None
    start, end, days = written.split("-")
    if int(start[2:]) > 59 or int(end[2:]) > 59:
        return None
    found = Daily(*(int(t[:2]) * 60 + int(t[2:]) for t in (start, end)), tuple(d == "1" for d in days))
    return found if found.possible else None


def both(one, two):
    """Allowed only when both weeks allow it."""
    week = ((max(a[0], b[0]), min(a[1], b[1])) for a, b in zip(one, two, strict=True))
    return tuple(day if day[0] < day[1] else NEVER for day in week)
