"""What this computer knows about the home network. Nothing here sends anything."""

import ipaddress
import socket
import sys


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
