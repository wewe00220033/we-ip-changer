"""The user's names for devices, in a form that the router keeps.

The HG630 V2 has one name for each device. It takes only letters from A to Z, digits and hyphens,
at most 64 of them, and never the same name twice (lang/en/host_info_res.js). So a name gets an
ending that says how it is written, and a number, because one person may have several devices:

    Sam            Sam-weip1, Sam-weip2
    Sam Phone      Sam-Phone-weips1
    أحمد           ypg6hty-weipa1, which is base32 of Windows-1256 ("u": of UTF-8)
    no name        Galaxy-A12-weipn1: the user took the name away

The Android app reads and writes the same, so a name given in one place is there in the other.
"""

import base64
import re

from we_ip_changer.devices import unmarked

MOST = 64
_WORDS = r"[A-Za-z0-9]+(?:{}[A-Za-z0-9]+)*"
_PLAIN, _SPACED = re.compile(_WORDS.format("-")), re.compile(_WORDS.format(" "))
_LABEL = re.compile(r"(.+)-weip([saun]?)([1-9][0-9]?)", re.ASCII)
_CODES = {"a": "cp1256", "u": "utf-8"}


def _coded(name, code):
    return base64.b32encode(name.encode(code)).decode().rstrip("=").lower()


def _forms(name):
    if _PLAIN.fullmatch(name):
        yield name, ""
    elif _SPACED.fullmatch(name):
        yield name.replace(" ", "-"), "s"
    else:
        for kind, code in _CODES.items():
            try:
                yield _coded(name, code), kind
            except UnicodeEncodeError:
                continue


def _free(body, kind, taken):
    """The first one that no other device has. The router does not see capitals as different."""
    for number in range(1, 100):
        label = f"{body}-weip{kind}{number}"
        if label.casefold() not in taken:
            return label if len(label) <= MOST else None
    return None


def write(name, taken=()):
    """None for a name that is too long for the router. `taken` are the others, in small letters."""
    forms = sorted(_forms(name), key=lambda form: len(form[0]))
    return _free(*forms[0], taken) if forms else None


def write_none(host, taken=()):
    """For a device without a name of the user's own, in place of one that it had."""
    body = "-".join(re.findall(r"[A-Za-z0-9]+", host))[:40].strip("-")
    return _free(body or "device", "n", taken)


def read(label):
    """The name, "" where the user took it away, and None for what these programs never wrote."""
    if not (found := _LABEL.fullmatch(label)):
        return None
    body, kind = found[1], found[2]
    if kind == "n":
        return ""
    if kind in _CODES:
        try:
            name = base64.b32decode(body.upper() + "=" * (-len(body) % 8)).decode(_CODES[kind])
        except ValueError:
            return None
        fine = _coded(name, _CODES[kind]) == body
    else:
        name = body.replace("-", " ") if kind else body
        fine = (body, kind) in _forms(name)
    return " ".join(unmarked(name).split()) or None if fine else None
