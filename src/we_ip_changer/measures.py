"""Times, speeds and sizes in a few Latin letters, such as 1h 25m, 1.2 Mb/s and -41 dBm.

They look the same in every language. The marks around each keep its signs in order inside a
sentence that runs from right to left, and its spaces never end a line.
"""

MINUTE, HOUR, DAY = 60, 3600, 24 * 3600
MONTH = 30 * DAY
UNITS = ("mo", MONTH), ("d", DAY), ("h", HOUR), ("m", MINUTE), ("s", 1)


def ltr(words):
    return "\u200e" + words.replace(" ", "\u00a0") + "\u200e"


def unit(seconds):
    """The largest one that fits: "s", "m", "h", "d" or "mo"."""
    return next((name for name, size in UNITS if seconds >= size), "s")


def _parts(seconds):
    """Every unit from the largest one that fits: (1, "h"), (25, "m"), (7, "s")."""
    left = max(int(seconds), 0)
    first = [name for name, _ in UNITS].index(unit(left))
    for name, size in UNITS[first:]:
        count, left = divmod(left, size)
        yield count, name


def age(seconds):
    """How long ago, in one unit: 12s, 5m, 2h, 3d or 1mo."""
    count, name = next(_parts(seconds))
    return ltr(f"{count}{name}")


def lasting(seconds):
    """How long, in up to two units: 1h 25m."""
    parts = [f"{count}{name}" for n, (count, name) in enumerate(_parts(seconds)) if n == 0 or n == 1 and count]
    return ltr(" ".join(parts))


def speed(value):
    """From bytes in a second to what providers count in."""
    kilobits = value * 8 / 1000
    return ltr(f"{kilobits / 1000:.1f} Mb/s" if kilobits >= 1000 else f"{round(kilobits)} Kb/s")


def size(value):
    millions = value / 1e6
    if millions < 1:
        return ltr("<1 MB")
    return ltr(f"{millions / 1000:.1f} GB" if millions >= 1000 else f"{round(millions)} MB")


def signal(value):
    return ltr(f"{value} dBm")


def hours(begin, end):
    """From one time of the day to another."""
    return ltr(f"{begin} → {end}")
