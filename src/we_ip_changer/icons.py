"""Small pictures for the list of devices, drawn in any size and colour without other packages."""

import functools
import math
import struct
import tkinter as tk
import zlib

GRID, FINE = 24, 4  # every shape is described on 24 x 24, and each pixel is looked at 4 x 4 times


def _box(x, y, left, top, right, bottom):
    return left <= x <= right and top <= y <= bottom


def _wifi(x, y):
    far, up = math.hypot(x - 12, y - 19), 19 - y >= abs(x - 12) * 0.9
    return far <= 2.4 or up and (6 <= far <= 8.8 or 12.4 <= far <= 15.2)


def _cable(x, y):
    """A plug, with its contacts left out."""
    body = _box(x, y, 2.5, 4, 21.5, 17) or _box(x, y, 7, 17, 17, 20.5)
    return body and not any(_box(x, y, left, 6.5, left + 1.8, 11.5) for left in (6, 9.4, 12.8, 16.2))


def _people(x, y):
    """A screen and a phone: several devices of one person."""
    screen = _box(x, y, 1, 4, 14.5, 14.5) or _box(x, y, 4, 16, 11.5, 18)
    return screen or _box(x, y, 16.5, 7.5, 23, 20)


def _me(x, y):
    """A person cut out of a full disc: you. Nothing else in the list is a disc with a head."""
    head, body = math.hypot(x - 12, y - 8.7) <= 3.9, math.hypot((x - 12) / 6.6, (y - 19.4) / 5.4) <= 1 and y <= 19.4
    return _round(x, y, 11.6) and not (head or body)


def _busy(x, y):
    return _box(x, y, 3, 12, 7, 20) or _box(x, y, 10, 4, 14, 20) or _box(x, y, 17, 8, 21, 20)


def _shared(x, y):
    """The same bars, empty."""
    inside = _box(x, y, 4.2, 13.2, 5.8, 18.8) or _box(x, y, 11.2, 5.2, 12.8, 18.8) or _box(x, y, 18.2, 9.2, 19.8, 18.8)
    return _busy(x, y) and not inside


def _round(x, y, size):
    return math.hypot(x - 12, y - 12) <= size


def _seconds(x, y):
    """Just now: a spot with a ring around it."""
    return _round(x, y, 5) or _round(x, y, 10.5) and not _round(x, y, 8)


def _minutes(x, y):
    """A clock."""
    hands = _box(x, y, 10.9, 6, 13.1, 13.1) or _box(x, y, 10.9, 10.9, 17, 13.1)
    return _round(x, y, 10.5) and not hands


def _hours(x, y):
    """An hourglass."""
    glass = abs(x - 12) <= max(abs(y - 12) * 0.85, 1.2) and 4 <= y <= 20
    return glass or _box(x, y, 3.5, 2, 20.5, 5) or _box(x, y, 3.5, 19, 20.5, 22)


def _days(x, y):
    """A page of a calendar."""
    page = _box(x, y, 2.5, 4, 21.5, 21.5) or _box(x, y, 6, 1.5, 8.5, 5) or _box(x, y, 15.5, 1.5, 18, 5)
    return page and not _box(x, y, 5, 10, 19, 19)


def _months(x, y):
    """The moon."""
    return _round(x, y, 10.5) and math.hypot(x - 16.5, y - 8.5) > 8.5


SHAPES = {"wifi": (_wifi, "#ffa8dc"), "cable": (_cable, "#ffb37d"), "people": (_people, "#ffffff"),
          "me": (_me, "#ffe45c"), "busy": (_busy, "#c8f542"),
          "shared": (_shared, "#93a55c"),  # somebody on its way is busy, and nobody knows who
          # How long ago, from fresh to old.
          "s": (_seconds, "#3fe0f0"), "m": (_minutes, "#8fb4ff"), "h": (_hours, "#d9b25f"),
          "d": (_days, "#e58f6c"), "mo": (_months, "#c0aeb4")}  # fmt: skip


@functools.cache
def _rows(name, size):
    shape, color = SHAPES[name]
    rgb = bytes.fromhex(color[1:])
    spots = [(n + 0.5) * GRID / (size * FINE) for n in range(size * FINE)]
    rows = []
    for top in range(0, size * FINE, FINE):
        row = b""
        for left in range(0, size * FINE, FINE):
            covered = sum(shape(x, y) for y in spots[top:top + FINE] for x in spots[left:left + FINE])
            row += rgb + bytes([covered * 255 // FINE**2])
        rows.append(row)
    return rows


def png(names, size, edge=0):
    """These shapes beside each other, on nothing. An empty name leaves its place free, and so many
    pixels stay free at the left."""
    free = [bytes(4 * size)] * size
    parts = [_rows(name, size) if name else free for name in names]
    lines = b"".join(b"\0" + bytes(4 * edge) + bytes(4 * (size // 4)).join(row) for row in zip(*parts, strict=True))
    width = edge + len(names) * size + (len(names) - 1) * (size // 4)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(lines)) + chunk(b"IEND", b"")


def picture(master, names, size, edge):
    return tk.PhotoImage(master=master, data=png(names, size, edge))
