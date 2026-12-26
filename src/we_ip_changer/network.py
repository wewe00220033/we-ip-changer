"""What this computer knows about the home network. Nothing here sends anything."""

import ipaddress
import socket
import sys
from pathlib import Path


def is_home(host):
    """True for an address inside a home network, with or without a port. Never for a name."""
    try:
        return ipaddress.IPv4Address(host.partition(":")[0]).is_private
    except ValueError:
        return False


def gateway():
    """The router's address according to the system, or None when that is unknown."""
    try:
        found = _system_gateway()
    except Exception:  # only a convenience: the user can always type the address
        return None
    return found if found and is_home(found) else None


def own_address():
    """This computer's address on the home network, or None."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect((gateway() or "192.168.1.1", 9))  # UDP: chooses a route, sends nothing
            address = s.getsockname()[0]
        except OSError:
            return None
    return address if is_home(address) and not address.startswith("127.") else None


def own_macs():
    """The hardware addresses of this computer's network cards, as text without separators. Unlike
    an IP address, these never pass on to another device. Empty when they are unknown."""
    try:
        return _windows_macs() if sys.platform == "win32" else _linux_macs()
    except Exception:  # the IP address still tells who this is, only less surely
        return frozenset()


def own_traffic():
    """Bytes that each network card of this computer has received and sent, by its hardware
    address. Empty when that is unknown."""
    try:
        return _windows_traffic() if sys.platform == "win32" else _linux_traffic()
    except Exception:  # then this computer is only one of the devices
        return {}


def _linux_traffic():
    found = {}
    for card in Path("/sys/class/net").glob("*"):
        mac = (card / "address").read_text().strip().upper()
        if mac.strip("0:"):
            found[mac] = tuple(int((card / "statistics" / f"{way}_bytes").read_text()) for way in ("rx", "tx"))
    return found


def _windows_traffic():
    import ctypes

    class Counts(ctypes.Structure):  # MIB_IF_ROW2
        _fields_ = [
            ("luid", ctypes.c_uint64), ("index", ctypes.c_uint32), ("id", ctypes.c_ubyte * 16),
            ("names", ctypes.c_wchar * 514), ("mac_length", ctypes.c_uint32), ("macs", ctypes.c_ubyte * 64),
            ("kinds", ctypes.c_uint32 * 7), ("flags", ctypes.c_uint32), ("states", ctypes.c_uint32 * 3),
            ("network", ctypes.c_ubyte * 16), ("connection", ctypes.c_uint32), ("speeds", ctypes.c_uint64 * 2),
            ("received", ctypes.c_uint64 * 9), ("sent", ctypes.c_uint64 * 9),
        ]  # fmt: skip

    ask, found = ctypes.WinDLL("iphlpapi").GetIfEntry2, {}
    for mac, index in _windows_cards():
        card = Counts(index=index)
        if ask(ctypes.byref(card)) == 0:
            found[":".join(f"{byte:02X}" for byte in mac)] = card.received[0], card.sent[0]
    return found


def _linux_macs():
    found = (p.read_text().strip() for p in Path("/sys/class/net").glob("*/address"))
    return frozenset(mac.replace(":", "").upper() for mac in found if mac.strip("0:"))


def _windows_macs():
    return frozenset(mac.hex().upper() for mac, _ in _windows_cards())


def _windows_cards():
    """The hardware address of each card, and its number in Windows."""
    import ctypes

    class Card(ctypes.Structure):
        pass

    pointers = "name", "unicast", "anycast", "multicast", "dns", "suffix", "about", "friendly"
    Card._fields_ = [  # the start of IP_ADAPTER_ADDRESSES
        ("size", ctypes.c_ulong), ("index", ctypes.c_ulong), ("next", ctypes.POINTER(Card)),
        *((pointer, ctypes.c_void_p) for pointer in pointers),
        ("mac", ctypes.c_ubyte * 8), ("mac_length", ctypes.c_ulong),
    ]  # fmt: skip
    room = ctypes.c_ulong(0)
    ask = ctypes.WinDLL("iphlpapi").GetAdaptersAddresses
    ask(0, 0, None, None, ctypes.byref(room))  # only tells how much room it needs
    memory = ctypes.create_string_buffer(room.value + 4096)
    room.value = len(memory)
    if ask(0, 0, None, memory, ctypes.byref(room)) != 0:
        return []
    card, found = ctypes.cast(memory, ctypes.POINTER(Card)), []
    while card:
        if card.contents.mac_length == 6:
            found.append((bytes(card.contents.mac[:6]), card.contents.index))
        card = card.contents.next
    return found


def _system_gateway():
    if sys.platform == "win32":
        return _windows_gateway()
    with open("/proc/net/route", encoding="ascii") as f:
        return parse_linux_routes(f.read())


def _windows_gateway():
    import ctypes

    route = (ctypes.c_uint32 * 14)()  # MIB_IPFORWARDROW; the fourth number is the next hop
    anywhere = int.from_bytes(socket.inet_aton("1.1.1.1"), "little")
    if ctypes.WinDLL("iphlpapi").GetBestRoute(anywhere, 0, route) != 0:
        return None
    return socket.inet_ntoa(route[3].to_bytes(4, "little"))


def parse_linux_routes(table):
    for line in table.splitlines()[1:]:
        _, destination, hop, *_ = line.split()
        if destination == "00000000" and hop != "00000000":
            return socket.inet_ntoa(int(hop, 16).to_bytes(4, "little"))
    return None
