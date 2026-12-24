"""Small QR codes for short addresses, without a library.

Only what an address needs: bytes, the lowest error correction and versions 1 to 5, which
hold up to 106 characters in a single block (ISO/IEC 18004).
"""

SIZES = {1: (19, 7), 2: (34, 10), 3: (55, 15), 4: (80, 20), 5: (108, 26)}  # data, check bytes
QUIET = 4  # the white edge that a camera needs around the code


def _multiply(a, b):
    """In the field of 256 elements that QR codes use."""
    result = 0
    while b:
        result ^= a * (b & 1)
        a, b = (a << 1) ^ (0x11D * (a >> 7)), b >> 1
    return result


def _check_bytes(data, count):
    divisor, root = [1], 1
    for _ in range(count):
        divisor = [x ^ _multiply(y, root) for x, y in zip([*divisor, 0], [0, *divisor], strict=True)]
        root = _multiply(root, 2)
    rest = [*data, *[0] * count]
    for i in range(len(data)):
        factor = rest[i]
        for j, d in enumerate(divisor):
            rest[i + j] ^= _multiply(d, factor)
    return rest[-count:]


def _bits(content, capacity, checks):
    bits = f"0100{len(content):08b}" + "".join(f"{byte:08b}" for byte in content) + "0000"
    data = [int(bits[i : i + 8].ljust(8, "0"), 2) for i in range(0, len(bits), 8)][:capacity]
    data += [(0xEC, 0x11)[i % 2] for i in range(capacity - len(data))]
    return "".join(f"{byte:08b}" for byte in [*data, *_check_bytes(data, checks)])


def matrix(text):
    """Rows of true (dark) and false, without the white edge. None when the text is too long."""
    content = text.encode()
    version = next((v for v, (data, _) in SIZES.items() if len(content) + 2 <= data), None)
    if version is None:
        return None
    size = 17 + 4 * version
    dark = {}  # (row, column) -> bool

    def square(row, column, radius):
        for r in range(max(row - radius, 0), min(row + radius + 1, size)):
            for c in range(max(column - radius, 0), min(column + radius + 1, size)):
                ring = max(abs(r - row), abs(c - column))
                dark[r, c] = ring not in ((2, 4) if radius == 4 else (1,))

    for i in range(size):
        dark[6, i] = dark[i, 6] = i % 2 == 0
    for corner in ((3, 3), (3, size - 4), (size - 4, 3)):
        square(*corner, 4)
    if version > 1:
        square(size - 7, size - 7, 2)
    # Which error correction and which pattern: always the lowest one and pattern 0.
    form = 0b111011111000100
    for i in range(15):
        bit = bool(form >> i & 1)
        dark[(i if i < 6 else i + 1 if i < 8 else size - 15 + i), 8] = bit
        dark[8, (size - 1 - i if i < 8 else 7 if i == 8 else 14 - i)] = bit
    dark[size - 8, 8] = True

    bits = iter(_bits(content, *SIZES[version]))
    columns = [c for c in range(size - 1, 0, -2) if c > 6] + [5, 3, 1]
    for index, right in enumerate(columns):
        for row in range(size) if index % 2 else reversed(range(size)):
            for column in (right, right - 1):
                if (row, column) not in dark:
                    dark[row, column] = (next(bits, "0") == "1") ^ ((row + column) % 2 == 0)
    return [[dark[r, c] for c in range(size)] for r in range(size)]
