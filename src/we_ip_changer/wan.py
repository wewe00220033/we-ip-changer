"""A router-independent view of internet connections, and choosing the right one.

Selection rules adapted from huawei-wan-reconnect (MIT, (c) 2026 back1ply).
"""

import ipaddress
from dataclasses import asdict, dataclass

from we_ip_changer.errors import AppError

CGNAT = ipaddress.ip_network("100.64.0.0/10")


def clean_ipv4(value):
    """The address, or "" when it is missing, malformed or 0.0.0.0."""
    try:
        ip = ipaddress.IPv4Address(str(value or "").strip())
    except ValueError:
        return ""
    return "" if ip.is_unspecified else str(ip)


def address_kind(ip):
    """'cgnat', 'private', 'public' or 'none'. Only 100.64-100.127 is CGNAT, not all of 100.x."""
    if not ip:
        return "none"
    address = ipaddress.IPv4Address(ip)
    if address in CGNAT:
        return "cgnat"
    return "private" if address.is_private else "public"


@dataclass(frozen=True)
class Connection:
    """Routers also report the PPPoE user name and password. There is deliberately no field
    for them, so they can never reach the screen or a log."""

    id: str
    name: str
    is_ppp: bool
    carries_internet: bool
    status: str
    connected: bool
    ipv4: str
    link_up: bool = True
    default: bool = False

    @property
    def online(self):
        return self.connected and bool(self.ipv4)

    @property
    def kind(self):
        return address_kind(self.ipv4)

    def to_dict(self):
        return asdict(self) | {"online": self.online, "kind": self.kind}


def pick(connections, name=None, online=True):
    """The one connection to act on. `online=False` also accepts one that is down."""
    names = ", ".join(c.name for c in connections) or "-"
    if name:
        for c in connections:
            if c.name == name:
                if not c.is_ppp:
                    raise AppError("wan_not_pppoe", name=name)
                return c
        raise AppError("wan_unknown", name=name, names=names)
    found = [c for c in connections if c.is_ppp and c.carries_internet and (c.online or not online)]
    for preferred in (lambda c: c.online, lambda c: c.default, lambda c: c.link_up):
        if len(found) > 1:
            found = [c for c in found if preferred(c)] or found
    if not found:
        raise AppError("wan_none")
    if len(found) > 1:
        raise AppError("wan_several", names=names)
    return found[0]
