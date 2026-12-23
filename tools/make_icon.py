"""Draws the program's icon files. Run it again only after changing the drawing."""

import struct
import zlib
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "src/we_ip_changer/assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
TOP, BOTTOM, WHITE = (13, 148, 110), (4, 104, 76), (255, 255, 255)
RADIUS = 7  # everything is measured on a 32 by 32 grid
FINE = 4  # every pixel is the average of FINE by FINE points


def in_tile(x, y):
    dx, dy = max(RADIUS - x, x - (32 - RADIUS), 0), max(RADIUS - y, y - (32 - RADIUS), 0)
    return dx * dx + dy * dy <= RADIUS * RADIUS


def in_arrow(x, y):
    """The upper arrow points right."""
    return (6 <= x <= 19 and 9.5 <= y <= 12.5) or (18 <= x <= 26 and abs(y - 11) <= (26 - x) * 0.75)


def pixel(column, row, size):
    red = green = blue = covered = 0
    for i in range(FINE * FINE):
        x = (column + (i % FINE + 0.5) / FINE) * 32 / size
        y = (row + (i // FINE + 0.5) / FINE) * 32 / size
        if not in_tile(x, y):
            continue
        covered += 1
        # The lower arrow is the upper one turned by half a circle.
        if in_arrow(x, y) or in_arrow(32 - x, 32 - y):
            color = WHITE
        else:
            color = [a + (b - a) * y / 32 for a, b in zip(TOP, BOTTOM, strict=True)]
        red, green, blue = red + color[0], green + color[1], blue + color[2]
    if not covered:
        return bytes(4)
    return bytes(round(c / covered) for c in (red, green, blue)) + bytes([255 * covered // FINE**2])


def png(size):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\0" + b"".join(pixel(c, r, size) for c in range(size)) for r in range(size))
    head = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows, 9))
            + chunk(b"IEND", b""))  # fmt: skip


def ico(images):
    offset, entries = 6 + 16 * len(images), b""
    for size, data in images.items():
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(images.values())


if __name__ == "__main__":
    ASSETS.mkdir(exist_ok=True)
    pictures = {size: png(size) for size in SIZES}
    (ASSETS / "icon.ico").write_bytes(ico(pictures))
    (ASSETS / "icon.png").write_bytes(pictures[128])
