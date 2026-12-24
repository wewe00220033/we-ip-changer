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


def _linux_macs():
    found = (p.read_text().strip() for p in Path("/sys/class/net").glob("*/address"))
    return frozenset(mac.replace(":", "").upper() for mac in found if mac.strip("0:"))


def _windows_macs():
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
        return frozenset()
    card, found = ctypes.cast(memory, ctypes.POINTER(Card)), set()
    while card:
        if card.contents.mac_length == 6:
            found.add(bytes(card.contents.mac[:6]).hex().upper())
        card = card.contents.next
    return frozenset(found)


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
