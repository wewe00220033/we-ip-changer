"""The reference was made with another QR library, and read back by a camera program."""

import hashlib

from we_ip_changer import qr

# SHA-256 of the dots, row by row, for each version (1 to 5).
REFERENCE = {
    "192.168.1.7":
        "1204cd4e876283be149a3bb4938b5764cbcc9a2a8d1de1701c2f34bc2f3eef52",
    "http://192.168.1.7:8765":
        "e9e304ade473824da6edda19f1ce3ac070c51d820b54104f1ab91b795e113e4b",
    "http://192.168.100.200:8765/some-page/index.html":
        "1de6dea35f5846dffef5d1a102e03b5e65680f1fb2c315c9a89fae1c0328e2e2",
    "http://192.168.100.200:8765/page/page/page/page/page/page/page/page/page/":
        "356cf2b0393067efb45f340e3996d12fad4caaebb8f8ff8665d26493dec3dd69",
    "http://192.168.100.200:8765/page/page/page/page/page/page/page/page/page/page/page/page/page/page/":
        "9a049123b97d6ecf79856e758e9cec136548cdfd41915f60d5e7d9c90d166b55",
}


def dots(text):
    return "\n".join("".join("#" if dark else "." for dark in row) for row in qr.matrix(text))


def test_same_as_another_library():
    for text, expected in REFERENCE.items():
        assert hashlib.sha256(dots(text).encode()).hexdigest() == expected, text


def test_size_and_limit():
    assert len(qr.matrix("http://192.168.1.7:8765")) == 25
    assert len(qr.matrix("x" * 106)) == 37
    assert qr.matrix("x" * 107) is None
