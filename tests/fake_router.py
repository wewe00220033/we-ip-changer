"""An HTTPS server that behaves like the HG630 V2 pages this tool uses.

The rules (hash, single-use tokens, 404 without a session, one admin, lock after three
wrong passwords, `while(1);` guard) follow the router's own scripts and hg630_cli's notes.
"""

import base64
import functools
import hashlib
import json
import re
import secrets
import shutil
import ssl
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import ThreadingTCPServer

GIT_OPENSSL = r"C:\Program Files\Git\usr\bin\openssl.exe"
WAN_ID = "InternetGatewayDevice.WANDevice.2.WANConnectionDevice.1.WANPPPConnection.1."
USER, PASSWORD = "admin", "pässword-1"
DAYS = "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
# Addresses reserved for documentation, and one that a phone made up.
PC, PHONE, TV, GUEST = (f"00:00:5E:00:53:0{n}" for n in range(1, 5))
MADE_UP = "02:00:5E:00:53:05"
PC_IP = "192.168.1.7"


def host(mac, name, ip, active=True, source="DHCP", port="SSID1", actual=""):
    """The fields of a real HG630 V2, from the report of 0.6.0 (which has no values in it)."""
    return {"ID": f"InternetGatewayDevice.LANDevice.1.Hosts.Host.{int(mac[-2:], 16)}.", "ActualName": actual,
            "HostName": name, "MACAddress": mac, "IPAddress": ip, "Active46": active, "Active": active,
            "AddressSource": source, "LeaseTime": "7260" if source == "DHCP" else "0", "IconType": "",
            "V6Active": False, "Ipv6Addrs": [], "IPv6Address": "", "ParentControl": False,
            "ParentControlEnable": False, "MacFilterID": "", "Layer2Interface": port,
            "WlanActive": active and port.startswith("SSID"), "VendorClassID": "", "domain": ip}  # fmt: skip


def real_wans():
    """What the same report shows besides the active line: another default one that is down, one
    that is turned off although its cable is up, and one that is no PPPoE at all."""
    def wan(number, **changes):
        return {"ID": f"InternetGatewayDevice.WANDevice.1.WANConnectionDevice.{number}.WANPPPConnection.1.",
                "Name": f"SPARE_{number}", "ConnectionType": "PPP_Routed", "IPv4Addr": "",
                "ConnectionStatus": "PendingDisconnect", "AccessStatus": "Down", "IsDefault": 0,
                "Enable": False, "PPPTrigger": "AlwaysOn", "ServiceList": "INTERNET"} | changes  # fmt: skip

    return [wan(1, IsDefault=1, Enable=True), wan(2), wan(3, ConnectionType="Bridged"),
            wan(4, AccessStatus="Up")]  # fmt: skip


@functools.cache
def certificate():
    """A throwaway self-signed certificate, so that no private key is stored in the project."""
    openssl = shutil.which("openssl") or GIT_OPENSSL
    folder = Path(tempfile.mkdtemp())
    cert, key, conf = folder / "cert.pem", folder / "key.pem", folder / "openssl.cnf"
    conf.write_text("[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=fake-router\n")
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-config", conf, "-keyout", key, "-out", cert],
                   check=True, capture_output=True)  # fmt: skip
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    shutil.rmtree(folder, ignore_errors=True)
    return context


class FakeRouter:
    def __init__(self):
        self.csrf = ("p0", "t0")
        self.session = None
        self.other_admin = False
        self.failures = 0
        self.log = []  # (method, path, action)
        self.ip = "5.6.7.8"
        self.next_ips = []  # address after each reset; empty keeps the same one
        self.down_polls = 0
        self.polls_when_down = 2
        self.stay_down = False
        self.reject_tokens = 0  # answer this many POSTs with a token error
        self.expire_after_reset = False
        self.sleeps = 2  # how many requests get no answer after a restart
        self.asleep = 0
        self.drop_reset_reply = False
        self.extra_wans = []
        self.link = "Up"
        self.triggers = []
        self.refuse_connects = 0
        self.names_fault = None  # what goes wrong when the name of a device is saved
        self.hosts = [
            host(PC, "desktop", PC_IP), host(PHONE, "phone", "192.168.1.8"),
            host(TV, "tv", "192.168.1.9", source="Static"), host(MADE_UP, "", "192.168.1.10", active=False),
        ]  # fmt: skip
        self.wifi_lists = [
            {"ID": "InternetGatewayDevice.LANDevice.1.WLANConfiguration.1.", "Name": "SSID1", "SSID": "HOME-WIFI",
             "FrequencyBand": "2.4GHz", "MACAddressControlEnabled": False, "MacFilterPolicy": 1, "MACAddresses": []},
            {"ID": "InternetGatewayDevice.LANDevice.1.WLANConfiguration.2.", "Name": "SSID2", "SSID": "SPARE",
             "FrequencyBand": "2.4GHz", "MACAddressControlEnabled": False, "MacFilterPolicy": 0, "MACAddresses": []},
        ]  # fmt: skip
        self.guest = {
            "ID": "InternetGatewayDevice.LANDevice.1.WLANConfiguration.2.", "Name": "SSID2", "Ssid": "SPARE",
            "Enable": False, "SecMode": "11i", "WpaPreSharedKey": "guest-key-1", "WpaEncModes": "TKIPEncryption",
            "WpaIEEEEncModes": "AESEncryption", "WpaMixEncModes": "TKIPEncryption", "BasicAuthMode": "None",
            "WepEncLevel": "104-bit", "WepKeyIndex": 1, "WepKeys": {str(n): f"wep-key-{n}-123" for n in range(1, 5)},
            "IsolateControl": False, "HideBroadcast": False, "X_AssociateDeviceNum": 32, "Frequency": "2.4GHz",
        }  # fmt: skip
        self.lan = {
            "ID": "InternetGatewayDevice.LANDevice.1.LANHostConfigManagement.", "ServerEnable": True,
            "MinIP": "192.168.1.2", "MaxIP": "192.168.1.254", "DHCPLeaseTime": 60, "dnsmode": "false",
            "DNSServerone": "192.168.1.1", "DNSServertwo": "192.168.1.1", "UseAllocatedWAN": "Normal",
            "PassthroughMACAddress": "", "PassthroughLease": 60, "AssociatedConnection": "",
        }  # fmt: skip
        self.traffic = {name: [0, 0, 0, 0] for name in ("LAN1", "LAN2", "LAN3", "LAN4", "WIFI")}
        self.counts = True  # does it have the page with the counters?
        self.journal = []  # lines of its own log, the newest first
        self.journal_shows = {"DisplayLevel": "Debug", "DisplayType": 0}
        self.fault = None  # what goes wrong when the guest network or the DNS is saved
        self.wifi_fault = None  # what goes wrong when a list is saved
        self.wifi_forgets = False  # a list that is not in use loses its devices
        self.rules = []
        self.max_rules = 8
        self.next_rule = 1
        self.now = datetime.now
        self.clock_error = timedelta()
        self.clock_status = "Synchronized"
        self.lost_replies = []  # actions on rules that are carried out without an answer
        self.lost_requests = []  # actions on rules that never arrive
        self.ignored = []  # actions on rules that are accepted without any effect
        handler = type("H", (_Handler,), {"router": self})
        self.server = ThreadingTCPServer(("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        self.server.socket = certificate().wrap_socket(self.server.socket, server_side=True)
        self.host = f"127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def change_host(self, data):
        """As the real one answered: letters, digits and hyphens, and no name twice. It says 0 for
        a name that arrived as \\u codes, and keeps something else."""
        item = next((h for h in self.hosts if h["ID"] == data.get("ID")), None)
        name = data["ActualName"]
        if item is None or data.keys() != item.keys():
            return {"errcode": 9003}
        if self.names_fault == "refused" or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", name):
            return {"errcode": 9003, "ActualName": "Host_XDeviceName_err"}
        if any(h is not item and h["ActualName"].casefold() == name.casefold() for h in self.hosts):
            return {"errcode": 9003, "ActualName": "Host_XDeviceNameDup_err"}
        if self.names_fault != "ignored":
            item |= data | ({"ActualName": name.lower()} if self.names_fault == "mangled" else {})
        return {"errcode": 0}

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def move(self, way, down=0, up=0, size=1000):
        """Bytes to and from the devices on it. Real counters begin again after 32 bits."""
        for n, more in enumerate((down, up, down // size, up // size)):
            self.traffic[way][n] = (self.traffic[way][n] + more) % 2**32

    def note(self, words, at=None):
        """One more line in its log."""
        self.journal.insert(0, f"{at or self.now():%Y-%m-%d %H:%M:%S}|User Level|Notice|{words}")

    def join(self, mac, on=True, name="", at=None):
        self.note(f"{name} {mac} is {'connected' if on else 'disconnected'}.", at)

    def counters(self, name):
        names = "sendbytes", "receivebytes", "sendpacket", "receivepacket"
        rest = dict.fromkeys(("senderror", "senddiscard", "receiveerror", "receivediscard"), 0)
        if name == "wifi_info":
            about = {"wifimode": "802.11b/g/n", "name": "HOME-WIFI"}
            return [dict(zip(names, self.traffic["WIFI"], strict=True)) | rest | about]
        ports = [n for n in self.traffic if n != "WIFI"]
        return [dict(zip(names, self.traffic[n], strict=True)) | rest | {"ID": n} for n in ports]

    def rotate(self):
        self.csrf = (secrets.token_hex(8), secrets.token_hex(8))
        return {"csrf_param": self.csrf[0], "csrf_token": self.csrf[1]}

    def count(self, path, action=None):
        return sum(1 for m, p, a in self.log if m == "POST" and p == path and a == action)

    def allows(self, mac, moment):
        """Does the internet work for this device then? What the rules are for."""
        minute, day = f"{moment:%H:%M}", DAYS[moment.weekday()]
        for rule in self.rules:
            if rule["Enable"] != 1 or mac not in [d["MACAddress"] for d in rule["Devices"]]:
                continue
            if rule["TimeMode"] == "0":
                first, last = rule["DailyFrom"], rule["DailyTo"]
            elif rule[day + "enable"]:
                first, last = rule[day + "From"], rule[day + "To"]
            else:
                return False
            if not first <= minute < last:
                return False
        return True

    def offline(self, moment=None):
        return {h["MACAddress"] for h in self.hosts if not self.allows(h["MACAddress"], moment or self.now())}

    def change_rule(self, action, data):
        """The error number."""
        known = next((r for r in self.rules if r["ID"] == data["ID"]), None)
        if action == "delete":
            if not known:
                return 9003
            self.rules.remove(known)
            return 0
        times = [data[d + end] for d in ("Daily", *DAYS) for end in ("From", "To")]
        good = all(datetime.strptime(t, "%H:%M") and len(t) == 5 for t in times)
        good = good and all(first < last for first, last in zip(times[::2], times[1::2], strict=True))
        if not good or not data["Devices"] or not 0 < len(data["RuleName"]) <= 64:
            return 9003
        if any(r["RuleName"] == data["RuleName"] and r is not known for r in self.rules):
            return 9003
        if action == "update":
            if not known:
                return 9003
            known.update(data)
            return 0
        if len(self.rules) >= self.max_rules:
            return 9004
        self.rules.append(data | {"ID": f"InternetGatewayDevice.X_TimeRule.{self.next_rule}."})
        self.next_rule += 1
        return 0

    def allow_only(self, *macs):
        """The list as it is after "Only allow specific computers" was chosen on the page."""
        self.wifi_lists[0] |= {"MACAddressControlEnabled": True, "MACAddresses": [{"MACAddress": m} for m in macs]}

    def allowed(self):
        return [e["MACAddress"] for e in self.wifi_lists[0]["MACAddresses"]]

    def change_wifi(self, data):
        """The whole list and its mode are replaced by what was sent, as on the router."""
        known = next((one for one in self.wifi_lists if one["ID"] == data["ID"]), None)
        fields = {"ID", "FrequencyBand", "MACAddressControlEnabled", "MacFilterPolicy", "MacFilters"}
        if not known or set(data) != fields or len(data["MacFilters"]) > 32:
            return 9003
        fault, self.wifi_fault = self.wifi_fault, None
        if fault == "ignored":
            return 0
        kept = data["MacFilters"][:1] if fault == "loses" else data["MacFilters"]
        if self.wifi_forgets and not data["MACAddressControlEnabled"]:
            kept = []
        known |= {"MACAddressControlEnabled": data["MACAddressControlEnabled"] and fault != "opens",
                  "MacFilterPolicy": data["MacFilterPolicy"], "MACAddresses": kept}  # fmt: skip
        return 0

    def change_guest(self, data):
        """The page sends every plain value, and one WEP key only while WEP is in use."""
        plain = {k for k, v in self.guest.items() if not isinstance(v, dict)}
        if set(data) != plain | ({"WepKey"} if self.guest["SecMode"] == "Basic" else set()):
            return 9003
        fault, self.fault = self.fault, None
        if fault != "ignored":
            self.guest |= {k: v for k, v in data.items() if k != "WepKey"}
        if fault == "opens":
            self.guest |= {"SecMode": "None"}
        return 0

    def change_lan(self, data):
        if set(data) != set(self.lan) or data["dnsmode"] not in ("true", "false"):
            return 9003
        fault, self.fault = self.fault, None
        if fault != "ignored":
            self.lan |= data
        if fault == "breaks":
            self.lan |= {"MaxIP": "192.168.1.2"}
        return 0

    def wans(self):
        up = not self.stay_down and self.down_polls <= 0
        self.down_polls -= 1
        return [
            {"ID": WAN_ID, "Name": "INTERNET_TR069_R_PTM2", "AccessStatus": self.link,
             "ConnectionType": "PPP_Routed", "ConnectionStatus": "Connected" if up else "Connecting",
             "IPv4Addr": self.ip if up else "", "ServiceList": "INTERNET_TR069", "IsDefault": 1,
             "Username": "SECRET-USER@tedata", "Password": "SECRET-PPP"},
            *self.extra_wans,
        ]  # fmt: skip


class _Handler(BaseHTTPRequestHandler):
    router = None

    def log_message(self, *args):
        pass

    def send(self, body, status=200, cookie=None):
        body = body.encode()
        self.send_response(status)
        if cookie:
            self.send_header("Set-Cookie", f"SessionID={cookie}; path=/")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, obj, **kw):
        self.send(f"while(1); /*{json.dumps(obj)}*/", **kw)

    def authed(self):
        r = self.router
        return bool(r.session) and f"SessionID={r.session}" in (self.headers.get("Cookie") or "")

    def do_GET(self):
        r = self.router
        r.log.append(("GET", self.path, None))
        if r.asleep > 0:
            r.asleep -= 1
            self.close_connection = True
            return self.connection.close()
        if self.path in ("/", "/html/advance.html"):
            r.rotate()
            self.send(f'<meta name="csrf_param" content="{r.csrf[0]}"/>\n'
                      f'<meta name="csrf_token" content="{r.csrf[1]}"/>')  # fmt: skip
        elif self.path == "/api/ntwk/wan" and self.authed():
            self.send_json(r.wans())
        elif self.path == "/api/system/HostInfo" and self.authed():
            self.send_json(r.hosts)
        elif self.path == "/api/system/loginfo" and self.authed() and r.journal is not None:
            self.send_json({"LogContent": "\n".join(r.journal)} | r.journal_shows)
        elif self.path == "/api/ntwk/macfilter" and self.authed():
            self.send_json(r.rules)
        elif self.path == "/api/ntwk/wlanfilterone" and self.authed():
            self.send_json(r.wifi_lists)
        elif self.path.startswith("/api/ntwk/wlan_ssids") and self.authed():
            shown = self.path.endswith("?showpass=true")
            self.send_json([r.guest | ({} if shown else {"WpaPreSharedKey": "********"})] if r.guest else [])
        elif self.path == "/api/ntwk/lan_server" and self.authed():
            self.send_json(r.lan)
        elif self.path in ("/api/ntwk/lan_info", "/api/ntwk/wifi_info") and self.authed() and r.counts:
            self.send_json(r.counters(self.path.rpartition("/")[2]))
        elif self.path == "/api/ntwk/sntp" and self.authed():
            self.send_json({"Enable": True, "CurrentLocalTime": f"{r.now():%Y-%m-%dT%H:%M:%S}",
                            "Status": r.clock_status, "TimeZone": "+02:00"})  # fmt: skip
        else:
            self.send("", status=404)

    def do_POST(self):
        r = self.router
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/api/system/HostInfo":
            body = body.replace(b"\\u", b"u")  # it does not know this way to write a letter
        body = json.loads(body)
        action = body.get("action")
        r.log.append(("POST", self.path, action))
        sent = (body["csrf"]["csrf_param"], body["csrf"]["csrf_token"])
        if self.path != "/api/system/user_login" and not self.authed():
            return self.send("", status=404)
        if r.reject_tokens > 0 or sent != r.csrf:
            r.reject_tokens -= 1
            return self.send_json({"errcode": 1, "csrf": "Menu.csrf_err", **r.rotate()})
        if self.path == "/api/system/user_login":
            return self.login(body["data"], sent)
        fresh = r.rotate()
        if self.path == "/api/system/user_logout":
            r.session = None
        elif self.path == "/api/ntwk/wan" and action == "pppreset":
            if body["data"] != {"ID": WAN_ID}:
                return self.send_json({"errcode": 9003, **fresh})
            r.down_polls = r.polls_when_down
            if r.next_ips:
                r.ip = r.next_ips.pop(0)
            if r.expire_after_reset:
                r.session, r.expire_after_reset = None, False
            if r.drop_reset_reply:
                self.close_connection = True
                return self.connection.close()
        elif self.path == "/api/ntwk/wan" and action == "trigger":
            if body["data"]["Path"] != WAN_ID:
                return self.send_json({"errcode": 9003, **fresh})
            connect = body["data"]["Trigger"] == 2
            if connect and r.refuse_connects > 0:
                r.refuse_connects -= 1
                return self.send_json({"errcode": 1234, **fresh})
            r.triggers.append(body["data"]["Trigger"])
            r.stay_down = not connect
            r.down_polls = 0 if connect else 2
            if connect and r.next_ips:
                r.ip = r.next_ips.pop(0)
        elif self.path == "/api/ntwk/wlanfilterone":
            lost = r.wifi_fault == "no answer"
            code = r.change_wifi(body["data"])
            if lost:
                self.close_connection = True
                return self.connection.close()
            return self.send_json({"errcode": code, **fresh})
        elif self.path in ("/api/ntwk/wlan_ssids", "/api/ntwk/lan_server"):
            lost = r.fault == "no answer"
            code = (r.change_guest if self.path.endswith("ssids") else r.change_lan)(body["data"])
            if lost:
                self.close_connection = True
                return self.connection.close()
            return self.send_json({"errcode": code, **fresh})
        elif self.path == "/api/ntwk/macfilter":
            for lost in (r.lost_requests, r.lost_replies):
                if action in lost:
                    lost.remove(action)
                    if lost is r.lost_replies:
                        r.change_rule(action, body["data"])
                    self.close_connection = True
                    return self.connection.close()
            if action in r.ignored:
                return self.send_json({"errcode": 0, **fresh})
            return self.send_json({"errcode": r.change_rule(action, body["data"]), **fresh})
        elif self.path == "/api/system/HostInfo" and action == "update":
            lost = r.names_fault == "no answer"
            reply = r.change_host(body["data"])
            if lost:
                self.close_connection = True
                return self.connection.close()
            return self.send_json({**reply, **fresh})
        elif self.path == "/api/service/reboot.cgi":
            r.session, r.asleep = None, r.sleeps
        else:
            return self.send("", status=404)
        self.send_json({"errcode": 0, **fresh})

    def login(self, data, sent):
        r = self.router
        fresh = r.rotate()
        inner = base64.b64encode(hashlib.sha256(PASSWORD.encode()).hexdigest().encode()).decode()
        good = hashlib.sha256((USER + inner + "".join(sent)).encode()).hexdigest()
        if r.failures >= 3:
            return self.send_json({"errorCategory": "Three_time_err", "count": 3, **fresh})
        if data != {"UserName": USER, "Password": good}:
            r.failures += 1
            return self.send_json({"errorCategory": "user_pass_err", "count": r.failures, **fresh})
        if r.other_admin or r.session:
            return self.send_json({"errorCategory": "Duplicate_login", "count": 0, **fresh})
        r.session = secrets.token_hex(8)
        self.send_json({"errorCategory": "ok", "level": 2, "IsFirst": False, **fresh},
                       cookie=r.session)  # fmt: skip
