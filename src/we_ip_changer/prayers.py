"""When the prayers are, worked out here: no internet, no location and no other library.

The place of the sun follows Jean Meeus, "Astronomical Algorithms", as the MIT licensed library
Adhan does. Every result is a whole minute in seconds since 1970, so no clock change can move it;
summer time only decides how it is shown. The app has the same sums in Prayers.kt, and both are
checked against tests/fixtures/prayer_vectors.json.
"""

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from math import acos, asin, atan, cos, degrees, floor, radians, sin, tan

FAJR, SUNRISE, DHUHR, ASR, MAGHRIB, ISHA = NAMES = "fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha"
PRAYERS = FAJR, DHUHR, ASR, MAGHRIB, ISHA
# How far below the horizon the sun is for fajr and for isha. For Makkah isha is a time after maghrib.
METHODS = {"egypt": (19.5, 17.5), "mwl": (18, 17), "makkah": (18.5, None), "karachi": (18, 18), "isna": (15, 15)}
AUTO, ON, OFF = SUMMER = "auto", "on", "off"
MOST_ADJUST = 30  # minutes
HORIZON = 0.833  # degrees: the size of the sun, and what the air bends
CITIES = {
    "cairo": (30.0444, 31.2357), "giza": (30.0131, 31.2089), "alexandria": (31.2001, 29.9187),
    "qalyubia": (30.466, 31.1848), "dakahlia": (31.0409, 31.3785), "sharqia": (30.5877, 31.502),
    "gharbia": (30.7865, 31.0004), "monufia": (30.5526, 31.009), "beheira": (31.0341, 30.4682),
    "kafr_el_sheikh": (31.1107, 30.9388), "damietta": (31.4165, 31.8133), "port_said": (31.2653, 32.3019),
    "ismailia": (30.5965, 32.2715), "suez": (29.9668, 32.5498), "north_sinai": (31.1316, 33.7984),
    "south_sinai": (28.2364, 33.6254), "red_sea": (27.2579, 33.8116), "matruh": (31.3543, 27.2373),
    "faiyum": (29.3084, 30.8428), "beni_suef": (29.0661, 31.0994), "minya": (28.0871, 30.7618),
    "asyut": (27.181, 31.1837), "new_valley": (25.439, 30.5586), "sohag": (26.5591, 31.6957),
    "qena": (26.1551, 32.716), "luxor": (25.6872, 32.6396), "aswan": (24.0889, 32.8998),
}  # fmt: skip
EGYPT = 120  # minutes ahead of UTC, without summer time


@dataclass(frozen=True)
class Place:
    city: str = "cairo"  # one of CITIES, or "" for `lat` and `lon`
    lat: float = 0
    lon: float = 0
    method: str = "egypt"
    asr: int = 1  # the length of the shadow: 1 for most schools, 2 for the Hanafi one
    ramadan: bool = False  # for Makkah, where isha is later then
    summer: str = AUTO
    adjust: tuple = (0,) * 5  # minutes for each of PRAYERS, to follow the mosque nearby

    @property
    def point(self):
        return CITIES.get(self.city, (self.lat, self.lon))


def _whole(number):
    """Python and Kotlin round halves differently, so both do it this way."""
    return floor(number + 0.5)


def _sun(day, minute):
    """(declination in degrees, how many minutes the sun is ahead of the clock)."""
    t = ((day - date(1970, 1, 1)).days + 2440587.5 + minute / 1440 - 2451545) / 36525
    mean = radians((280.46646 + t * (36000.76983 + t * 0.0003032)) % 360)
    way = radians((357.52911 + t * (35999.05029 - t * 0.0001537)) % 360)
    bent = 0.016708634 - t * (0.000042037 + t * 0.0000001267)
    centre = (1.914602 - t * (0.004817 + t * 0.000014)) * sin(way) + (0.019993 - t * 0.000101) * sin(2 * way) + 0.000289 * sin(3 * way)
    moon = radians(125.04 - 1934.136 * t)
    seen = mean + radians(centre - 0.00569 - 0.00478 * sin(moon))
    tilt = radians(23.4392911 - t * (0.0130042 + t * (0.00000016 - t * 0.000000504)) + 0.00256 * cos(moon))
    y = tan(tilt / 2) ** 2
    ahead = (y * sin(2 * mean) - 2 * bent * sin(way) + 4 * bent * y * sin(way) * cos(2 * mean)
             - y * y * sin(4 * mean) / 2 - 1.25 * bent * bent * sin(2 * way))  # fmt: skip
    return degrees(asin(sin(tilt) * sin(seen))), 4 * degrees(ahead)


def _when(day, point, side, height):
    """Minutes since midnight UTC when the sun is at `height(declination)` degrees, before noon for
    side -1 and after it for 1, or at noon for 0. None when it never is there on that day."""
    lat, lon = radians(point[0]), point[1]
    minute = 720 - 4 * lon
    for _ in range(5):  # the sun moves on meanwhile
        tilt, ahead = _sun(day, minute)
        noon = 720 - 4 * lon - ahead
        part = 0
        if side:
            down = radians(tilt)
            part = (sin(radians(height(tilt))) - sin(lat) * sin(down)) / (cos(lat) * cos(down))
            if not -1 <= part <= 1:
                return None
            part = 4 * degrees(acos(part))
        minute = noon + side * part
    return minute


def times(day, place):
    """The seconds since 1970 of each prayer and of sunrise on this day of the place's calendar, and
    the names of those that are only estimated: far in the north or south the night has no end or
    no beginning for some weeks. A day without sunrise or sunset has only what there is."""
    point = place.point
    # On the other side of the date line the same day is another one.
    day -= timedelta(days=_whole((offset(_midnight(day), place) / 60 - point[1] / 15) / 24))
    dawn, dusk = METHODS[place.method]
    found = {
        SUNRISE: _when(day, point, -1, lambda _: -HORIZON), DHUHR: _when(day, point, 0, None),
        ASR: _when(day, point, 1, lambda tilt: degrees(atan(1 / (place.asr + tan(radians(abs(point[0] - tilt))))))),
        MAGHRIB: _when(day, point, 1, lambda _: -HORIZON), FAJR: _when(day, point, -1, lambda _: -dawn),
    }  # fmt: skip
    guessed = set()
    rise, down = found[SUNRISE], found[MAGHRIB]
    if dusk is not None:
        found[ISHA] = _when(day, point, 1, lambda _: -dusk)
    elif down is not None:
        found[ISHA] = down + (120 if place.ramadan else 90)
    if rise is not None and down is not None:
        seventh = (rise + 1440 - down) / 7  # a usual rule where the sky stays too bright
        for name, instead in ((FAJR, rise - seventh), (ISHA, down + seventh)):
            if found[name] is None:
                found[name] = instead
                guessed.add(name)
    adjust = dict(zip(PRAYERS, place.adjust, strict=True))
    start = _midnight(day)
    return {n: start + _whole(found[n] + adjust.get(n, 0)) * 60 for n in NAMES if found.get(n) is not None}, guessed


# --- the clock on the wall --------------------------------------------------------------------


def _midnight(day):
    """Of UTC, in seconds since 1970."""
    return (day - date(1970, 1, 1)).days * 86400


def _last(year, month, weekday):
    """The last such day of a month with at least 30 days, as in the law."""
    end = (date(year, month, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return end - timedelta(days=(end.weekday() - weekday) % 7)


def egypt_summer(moment):
    """Law 24 of 2023: from the last Friday of April at 0:00 to the end of the last Thursday of
    October. Windows does not always know it, so it is written here."""
    year = datetime.fromtimestamp(moment, timezone.utc).year
    begin = _midnight(_last(year, 4, 4)) - EGYPT * 60
    end = _midnight(_last(year, 10, 3) + timedelta(days=1)) - (EGYPT + 60) * 60
    return begin <= moment < end


def offset(moment, place):
    """Minutes that the clocks of the place are ahead of UTC. For own coordinates that is the time
    zone of this device."""
    egypt = place.city in CITIES
    if place.summer != AUTO:
        return (EGYPT if egypt else -time.timezone // 60) + (60 if place.summer == ON else 0)
    if egypt:
        return EGYPT + (60 if egypt_summer(moment) else 0)
    return int(datetime.fromtimestamp(moment).astimezone().utcoffset().total_seconds()) // 60


def at(day, minute, place):
    """When the clock on the wall shows this minute, in seconds since 1970."""
    wall = _midnight(day) + minute * 60
    first = wall - offset(wall, place) * 60
    return wall - offset(first, place) * 60


def wall(moment, place):
    """What the clocks there show."""
    return datetime.fromtimestamp(moment + offset(moment, place) * 60, timezone.utc).replace(tzinfo=None)
