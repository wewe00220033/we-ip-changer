"""Huawei HG630 V2 (firmware V100R001).

The request shapes come from the router's own scripts: user_login.js, wan.js, link.js,
menu.js, device_mngt.js, host_info.js, landevices.js, parent_control.js, sntp.js, wlan_access.js,
wlan_ssids.js, lan_setup.js and homenetwork_info.js.
"""

import base64
import functools
import hashlib
import http.client
import http.cookiejar
import json
import re
import ssl
import urllib.error
import urllib.request
from dataclasses import replace
from datetime import datetime

from we_ip_changer import labels
from we_ip_changer.daily import clock_text
from we_ip_changer.devices import ALL_DAY, Clock, Device, Rule, WifiList, mac_key
from we_ip_changer.errors import AppError, LoginRefused, NoReply, SessionExpired
from we_ip_changer.homenet import GuestWifi, HomeDns
from we_ip_changer.routers.base import Router
from we_ip_changer.usage import WIFI
from we_ip_changer.wan import Connection, clean_ipv4

ADMIN_PAGE = "/html/advance.html"
WAN_API = "/api/ntwk/wan"
DEVICES_API = "/api/system/HostInfo"
RULES_API = "/api/ntwk/macfilter"  # "Time Rules" on the parental control page
CLOCK_API = "/api/ntwk/sntp"
WIFI_LISTS_API = "/api/ntwk/wlanfilterone"  # "WLAN Access", one entry for each network
GUEST_WIFI_API = "/api/ntwk/wlan_ssids"  # every network but the main one
LAN_API = "/api/ntwk/lan_server"  # what devices are told when they join
PORTS_API, AIR_API = "/api/ntwk/lan_info", "/api/ntwk/wifi_info"  # the page "Statistics"
LOG_API = "/api/system/loginfo"  # its last 200 lines, which a restart does not delete
# Values of "errcode". The router explains the second one as "maximum number reached".
CSRF_REJECTED, DENIED = 1, 9004
DISCONNECT, CONNECT = 1, 2  # values of "Trigger" in wan.js

DAYS = "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
DAILY, WEEKLY = "0", "1"  # values of "TimeMode"

LOGIN_ERRORS = {
    "user_pass_err": "login_wrong",
    "Three_time_err": "login_locked",
    "Three_time_err_multi": "login_locked",
    "Duplicate_login": "login_duplicate",
    "Too_Many_user": "login_crowded",
}


class _PinnedConnection(http.client.HTTPSConnection):
    """Checks the router's certificate fingerprint before any request is sent."""

    def __init__(self, *args, router, **kwargs):
        super().__init__(*args, **kwargs)
        self._router = router

    def connect(self):
        super().connect()
        actual = hashlib.sha256(self.sock.getpeercert(True)).hexdigest()
        if self._router.expected_fingerprint not in (None, actual):
            self.close()
            raise AppError("certificate_changed")
        self._router.seen_fingerprint = actual


class _PinnedHandler(urllib.request.HTTPSHandler):
    def __init__(self, context, router):
        super().__init__(context=context)
        self._connection = functools.partial(_PinnedConnection, router=router)
        self._tls = context

    def https_open(self, req):
        return self.do_open(self._connection, req, context=self._tls)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _legacy_tls():
    """TLS settings for this old firmware only: it has no secure renegotiation and offers
    only plain-RSA key exchange. Never use this for internet hosts."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # self-signed; the fingerprint is checked instead
    context.set_ciphers("DEFAULT:@SECLEVEL=1")
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)  # named since Python 3.12
    return context


def _sha256(value):
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(user, password, csrf):
    """What user_login.js sends. The password itself never leaves this computer."""
    inner = base64.b64encode(_sha256(password).encode()).decode()
    return _sha256(user + inner + csrf["csrf_param"] + csrf["csrf_token"])


def unwrap_json(body):
    """Decode a reply, removing the `while(1); /* ... */` guard around it."""
    body = body.strip()
    if body.startswith("while(1);"):
        body = body[body.find("/*") + 2 : body.rfind("*/")]
    try:
        return json.loads(body)
    except ValueError:
        raise AppError("reply_unreadable") from None


def parse_connections(reply):
    items = reply if isinstance(reply, list) else [reply]
    return [
        Connection(
            id=item["ID"],
            name=str(item.get("Name") or item.get("Alias") or item["ID"]),
            is_ppp=str(item.get("ConnectionType") or "").startswith("PPP"),
            carries_internet="INTERNET" in str(item.get("ServiceList") or "").upper(),
            status=str(item.get("ConnectionStatus") or "-"),
            connected=item.get("ConnectionStatus") == "Connected",
            ipv4=clean_ipv4(item.get("IPv4Addr")),
            link_up=item.get("AccessStatus") != "Down",
            default=bool(item.get("IsDefault")),
        )
        for item in items
        if isinstance(item, dict) and item.get("ID")
    ]


def _items(reply):
    return [item for item in (reply if isinstance(reply, list) else [reply]) if isinstance(item, dict)]


def _word(item, name):
    return str(item.get(name) or "").strip()


def _yes(value):
    return str(value).lower() in ("1", "true")


def parse_devices(reply):
    return [
        Device(
            mac=str(item["MACAddress"]),
            # A name from these programs is for `household.py`. The rest shows what the router knows.
            name=str(item.get("HostName") if labels.read(_word(item, "ActualName")) is not None
                     else item.get("ActualName") or item.get("HostName") or "").strip(),
            ip=clean_ipv4(item.get("IPAddress")),
            active=_yes(item.get("Active46", item.get("Active"))),
            source=str(item.get("AddressSource") or ""),
            lease=int(item["LeaseTime"]) if str(item.get("LeaseTime")).isdigit() else 0,
            port=str(item.get("Layer2Interface") or ""),
            host=str(item.get("HostName") or "").strip(),
            signal=int(item["Rssi"]) if re.fullmatch(r"-\d{1,3}", str(item.get("Rssi"))) else None,
            rate=str(item.get("AssociatedDeviceRate") or "").split(" ")[0],
            label=_word(item, "ActualName"),
            ruled=bool(item.get("MacFilterID")) or _yes(item.get("ParentControlEnable")),
            raw=item,
        )
        for item in _items(reply)
        if mac_key(item.get("MACAddress"))
    ]


def parse_traffic(ports, air):
    """The router sends to the devices what they download."""
    def numbers(item):
        return tuple(int(item[name]) for name in ("sendbytes", "receivebytes", "sendpacket", "receivepacket"))

    try:
        ways = {str(item["ID"]).upper(): numbers(item) for item in _items(ports)}
        networks = [numbers(item) for item in _items(air)]
    except (KeyError, TypeError, ValueError):
        raise AppError("reply_unreadable") from None
    return ways | {WIFI: tuple(map(sum, zip(*networks, strict=True)))} if networks else ways


# "2026-03-02 20:00:00|User Level|Notice|phone 00:00:5E:00:53:01 is connected."
_LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\|[^|]*\|[^|]*\|(.*)")
_JOINED = re.compile(r"(?:.*\s)?([0-9A-F]{2}(?::[0-9A-F]{2}){5}) is (connected|disconnected)\.?\s*", re.IGNORECASE)
_ALL_LINES = "Debug", "Informational", "Notice"  # levels of a log that has these lines


def parse_log(reply):
    """None for a log that is set to leave such lines out, because then nothing follows from it."""
    try:
        if reply["DisplayType"] not in (0, "0") or reply["DisplayLevel"] not in _ALL_LINES:
            return None
        written = str(reply["LogContent"])
    except (KeyError, TypeError):
        raise AppError("reply_unreadable") from None
    found = []
    for line in written.splitlines():
        if not (parts := _LINE.fullmatch(line.strip())):
            continue
        try:
            at = datetime.strptime(parts[1], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        event = _JOINED.fullmatch(parts[2])
        found.append((at, mac_key(event[1]) if event else None, bool(event) and event[2].lower() == "connected"))
    return found[::-1]


def _minute(value):
    hours, minutes = str(value).split(":")[:2]
    return int(hours) * 60 + int(minutes)


def _week(item):
    if str(item.get("TimeMode")) == DAILY:
        return ((_minute(item["DailyFrom"]), _minute(item["DailyTo"])),) * 7
    return tuple(
        (_minute(item[day + "From"]), _minute(item[day + "To"])) if _yes(item.get(day + "enable")) else None
        for day in DAYS
    )


def parse_rules(reply):
    rules = []
    for item in _items(reply):
        if not item.get("ID"):
            continue
        macs = tuple(str(d.get("MACAddress")) for d in _items(item.get("Devices") or []))
        rule = Rule(str(item["ID"]), str(item.get("RuleName") or ""), macs, (), _yes(item.get("Enable")))
        try:
            rule = replace(rule, week=_week(item))
        except (KeyError, TypeError, ValueError):
            if rule.kind:  # the times matter only for rules that this program made
                raise AppError("reply_unreadable") from None
        rules.append(rule)
    return rules


def parse_wifi_lists(reply):
    lists = []
    for item in _items(reply):
        entries, policy = item.get("MACAddresses"), str(item.get("MacFilterPolicy"))
        if not item.get("ID") or not isinstance(entries, list) or not policy.isdigit():
            raise AppError("reply_unreadable")
        if not all(isinstance(e, dict) and mac_key(e.get("MACAddress")) for e in entries):
            raise AppError("reply_unreadable")  # writing it back would lose somebody
        lists.append(WifiList(str(item["ID"]), str(item.get("FrequencyBand") or ""),
                              _yes(item.get("MACAddressControlEnabled")), int(policy), tuple(entries)))  # fmt: skip
    return lists


def wifi_list_data(changed):
    """The router replaces the whole list and its mode at once, so both are always sent."""
    return {"ID": changed.id, "FrequencyBand": changed.band, "MACAddressControlEnabled": changed.enabled,
            "MacFilterPolicy": changed.policy, "MacFilters": list(changed.entries)}  # fmt: skip


def rule_data(rule):
    """Everything that the router's page sends, also the parts that this kind does not use."""
    data = {
        "ID": rule.id, "RuleName": rule.name, "Enable": 1 if rule.enabled else 0, "TimeMode": WEEKLY,
        "DailyFrom": "08:00", "DailyTo": "23:00",
        "Devices": [{"MACAddress": mac} for mac in rule.macs],
    }  # fmt: skip
    for day, allowed in zip(DAYS, rule.week, strict=True):
        first, last = allowed or ALL_DAY
        data |= {day + "From": clock_text(first), day + "To": clock_text(last), day + "enable": bool(allowed)}
    return data


def parse_guest_wifi(reply):
    for item in _items(reply):
        if not item.get("ID") or not isinstance(item.get("Enable"), bool) or not item.get("SecMode"):
            raise AppError("reply_unreadable")
        if item.get("Frequency") != "5GHz":
            return GuestWifi(item)
    return None


def guest_wifi_data(changed):
    """What the router's page sends: every plain value, and of the four WEP keys the one in use."""
    raw = changed.raw
    data = {k: v for k, v in raw.items() if not isinstance(v, dict | list)}
    if raw["SecMode"] == "Basic":
        keys = raw.get("WepKeys")
        data["WepKey"] = keys.get(str(raw.get("WepKeyIndex")), "") if isinstance(keys, dict) else ""
    return data


def parse_home_dns(reply):
    names = "ID", "dnsmode", "DNSServerone", "DNSServertwo", "ServerEnable", "MinIP", "MaxIP"
    if not isinstance(reply, dict) or not all(name in reply for name in names):
        raise AppError("reply_unreadable")
    return HomeDns(reply)


def parse_clock(reply):
    try:
        now = datetime.strptime(str(reply["CurrentLocalTime"])[:19], "%Y-%m-%dT%H:%M:%S")
        return Clock(now, str(reply.get("Status") or ""))
    except (KeyError, TypeError, ValueError):
        raise AppError("reply_unreadable") from None


class HuaweiHG630(Router):
    model = "huawei_hg630"
    title = "Huawei HG630 V2"

    def __init__(self, host, fingerprint=None, timeout=10):
        self.host, self.timeout = host, timeout
        self.expected_fingerprint, self.seen_fingerprint = fingerprint, None
        self._logged_in = False
        self._csrf = {}
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),  # router traffic must never go through a proxy
            _NoRedirect(),
            _PinnedHandler(_legacy_tls(), self),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )

    @property
    def fingerprint(self):
        return self.seen_fingerprint

    # --- transport -----------------------------------------------------------------

    def _open(self, path, body=None):
        base = f"https://{self.host}"
        request = urllib.request.Request(base + path, headers={"Referer": base + "/"})
        if body is not None:
            # Never as \\u0627: this firmware would keep that as the letters "u0627".
            request.data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
            request.add_header("Content-Type", "application/json;charset=UTF-8")
            request.add_header("X-Requested-With", "XMLHttpRequest")
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            # Without a valid login this firmware answers 404 to every API call.
            if self._logged_in and e.code in (401, 403, 404) and path.startswith("/api/"):
                raise SessionExpired("session_expired") from None
            raise AppError("router_http_error", status=e.code, path=path) from None
        except (OSError, http.client.HTTPException) as e:
            raise NoReply(
                "router_unreachable", host=self.host, reason=getattr(e, "reason", None) or e
            ) from None

    def _load_csrf(self, page):
        html = self._open(page)
        found = {
            name: m.group(1)
            for name in ("csrf_param", "csrf_token")
            if (m := re.search(rf'<meta\s+name="{name}"\s+content="([^"]+)"', html))
        }
        if len(found) != 2:
            raise AppError("router_unsupported", title=self.title)
        self._csrf = found

    def _exchange(self, path, **fields):
        """POST once with the current token and remember the next one."""
        reply = unwrap_json(self._open(path, {"csrf": self._csrf, **fields}))
        if not isinstance(reply, dict):
            raise AppError("reply_unreadable")
        if reply.get("csrf_param") and reply.get("csrf_token"):
            self._csrf = {k: reply[k] for k in ("csrf_param", "csrf_token")}
        return reply

    def _command(self, path, denied="router_denied", **fields):
        """A rejected token means nothing was done, so only that case is sent again."""
        reply = self._exchange(path, **fields)
        if reply.get("errcode") == CSRF_REJECTED:
            self._load_csrf(ADMIN_PAGE)
            reply = self._exchange(path, **fields)
        code = reply.get("errcode", 0)
        if code == DENIED:
            raise AppError(denied)
        if code != 0:
            raise AppError("router_refused", number=code)

    # --- session -------------------------------------------------------------------

    def probe(self):
        self._load_csrf("/")

    def login(self, user, password):
        self._logged_in = False
        self._load_csrf("/")
        for _ in range(2):  # the second round only follows a rejected token
            data = {"UserName": user, "Password": hash_password(user, password, self._csrf)}
            reply = self._exchange("/api/system/user_login", data=data)
            if reply.get("errcode") != CSRF_REJECTED:
                break
        result = reply.get("errorCategory")
        if result != "ok":
            raise LoginRefused(
                LOGIN_ERRORS.get(result, "login_unexpected"),
                wrong_password=result == "user_pass_err",
                answer=result,
            )
        self._logged_in = True
        try:
            self._load_csrf(ADMIN_PAGE)  # the browser does this next; it renews the token
        except AppError:
            pass  # the token from the login reply still works, or the next call will tell

    def logout(self):
        if not self._logged_in:
            return True
        try:
            self._command("/api/system/user_logout")
        except SessionExpired:
            pass
        except AppError:
            return False
        self._logged_in = False
        return True

    # --- actions -------------------------------------------------------------------

    def connections(self):
        found = parse_connections(unwrap_json(self._open(WAN_API)))
        if not found:
            raise AppError("wan_empty")
        return found

    def ppp_reset(self, wan_id):
        self._command(WAN_API, action="pppreset", data={"ID": wan_id})

    def disconnect(self, wan_id):
        self._command(WAN_API, action="trigger", data={"Path": wan_id, "Trigger": DISCONNECT})

    def connect(self, wan_id):
        self._command(WAN_API, action="trigger", data={"Path": wan_id, "Trigger": CONNECT})

    def reboot(self):
        self._load_csrf(ADMIN_PAGE)
        try:
            self._command("/api/service/reboot.cgi")
        finally:
            self._logged_in = False  # it is going down; there is nothing left to log out of

    # --- devices at home -----------------------------------------------------------

    def _read(self, path):
        return unwrap_json(self._open(path))

    def devices(self):
        return parse_devices(self._read(DEVICES_API))

    def clock(self):
        return parse_clock(self._read(CLOCK_API))

    def rules(self):
        return parse_rules(self._read(RULES_API))

    def save_rule(self, rule):
        action = "update" if rule.id else "create"
        self._command(RULES_API, denied="rules_full", action=action, data=rule_data(rule))

    def remove_rule(self, rule_id):
        self._command(RULES_API, action="delete", data={"ID": rule_id})

    def save_label(self, device, label):
        """What the page of a device sends: all that the router said about it."""
        self._command(DEVICES_API, action="update", data={**device.raw, "ActualName": label})

    def traffic(self):
        return parse_traffic(self._read(PORTS_API), self._read(AIR_API))

    def log(self):
        return parse_log(self._read(LOG_API))

    def wifi_lists(self):
        return parse_wifi_lists(self._read(WIFI_LISTS_API))

    def save_wifi_list(self, changed):
        self._command(WIFI_LISTS_API, data=wifi_list_data(changed))

    def guest_wifi(self):
        return parse_guest_wifi(self._read(GUEST_WIFI_API + "?showpass=true"))

    def save_guest_wifi(self, changed):
        self._command(GUEST_WIFI_API, data=guest_wifi_data(changed))

    def home_dns(self):
        return parse_home_dns(self._read(LAN_API))

    def save_home_dns(self, changed):
        self._command(LAN_API, data=changed.raw)

    def raw_replies(self):
        replies = {}
        for path in (DEVICES_API, RULES_API, CLOCK_API, WAN_API, WIFI_LISTS_API):
            try:
                replies[path] = self._read(path)
            except AppError as e:
                replies[path] = e
        return replies
