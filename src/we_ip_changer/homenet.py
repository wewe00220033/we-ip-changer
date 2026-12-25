"""Two settings of the whole home: the guest Wi-Fi, and who turns names into addresses (DNS)."""

import secrets
import socket
from dataclasses import dataclass, field, replace

HIDDEN = "********"  # the router shows this instead of a password


@dataclass(frozen=True)
class GuestWifi:
    """The second network of the router. Only its switch is ever changed."""

    raw: dict = field(repr=False)  # everything as the router sent it, its password included

    # The router's names for WPA2, and for WPA and WPA2 together.
    SAFE = "11i", "WPAand11i"

    @property
    def on(self):
        return bool(self.raw["Enable"])

    @property
    def apart(self):
        """Are the guests kept away from each other and from the home?"""
        return bool(self.raw.get("IsolateControl"))

    @property
    def open(self):
        return self.raw.get("SecMode") == "None"

    @property
    def safe(self):
        """WEP, which this router starts with, is broken within minutes."""
        key = str(self.raw.get("WpaPreSharedKey") or "")
        return self.raw.get("SecMode") in self.SAFE and len(key) >= 8

    def switched(self, on):
        return replace(self, raw=self.raw | {"Enable": on})

    def same_as(self, other):
        names = "ID", "Enable", "Ssid", "SecMode", "WpaPreSharedKey", "IsolateControl", "HideBroadcast"
        return all(self.raw.get(name) == other.raw.get(name) for name in names)


@dataclass(frozen=True)
class HomeDns:
    """What the router tells every device to use. This belongs to the home network, and has
    nothing to do with the line of the provider or its login."""

    raw: dict = field(repr=False)

    @property
    def automatic(self):
        return str(self.raw["dnsmode"]).lower() == "true"

    @property
    def servers(self):
        return () if self.automatic else (self.raw["DNSServerone"], self.raw["DNSServertwo"])

    @property
    def choice(self):
        """The name of one of `PROTECTIVE`, or None for anything else."""
        return next((name for name, servers in PROTECTIVE.items() if servers == self.servers), None)

    @property
    def used(self):
        """Does the router give out addresses at all? Otherwise nobody would hear of this."""
        return bool(self.raw.get("ServerEnable"))

    def with_servers(self, servers):
        """Without any, the router chooses by itself."""
        new = {"dnsmode": "false", "DNSServerone": servers[0], "DNSServertwo": servers[1]} if servers else {}
        return replace(self, raw=self.raw | (new or {"dnsmode": "true"}))

    def same_as(self, other):
        return self.servers == other.servers and self.others == other.others

    @property
    def others(self):
        """What must stay as it was."""
        return {k: v for k, v in self.raw.items() if k not in ("dnsmode", "DNSServerone", "DNSServertwo")}


# Free servers that do not answer for harmful or adult sites, from their makers' own pages.
PROTECTIVE = {
    "cloudflare": ("1.1.1.3", "1.0.0.3"),
    "adguard": ("94.140.14.15", "94.140.15.16"),
    "opendns": ("208.67.222.123", "208.67.220.123"),
}


def answers(server, port=53, timeout=3):
    """Does this DNS server answer from here? Asked before the whole home depends on it."""
    number = secrets.token_bytes(2)
    question = number + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        try:
            for _ in range(2):  # one may get lost
                s.sendto(question, (server, port))
                try:
                    reply = s.recv(2048)
                except TimeoutError:
                    continue
                # An answer to this question, without an error and with at least one address.
                return reply[:2] == number and bool(reply[2] & 0x80) and not reply[3] & 0x0F and reply[6:8] != b"\0\0"
        except OSError:
            pass
    return False
