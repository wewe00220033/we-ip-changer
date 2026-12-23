"""Huawei HG630 V2 (firmware V100R001).

The request shapes come from the router's own scripts: user_login.js, wan.js, link.js,
menu.js and device_mngt.js.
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

from we_ip_changer.errors import AppError, LoginRefused, NoReply, SessionExpired
from we_ip_changer.routers.base import Router
from we_ip_changer.wan import Connection, clean_ipv4

ADMIN_PAGE = "/html/advance.html"
WAN_API = "/api/ntwk/wan"
CSRF_REJECTED, DENIED = 1, 9004  # values of "errcode"
DISCONNECT, CONNECT = 1, 2  # values of "Trigger" in wan.js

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
            request.data = json.dumps(body, separators=(",", ":")).encode()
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

    def _command(self, path, **fields):
        """A rejected token means nothing was done, so only that case is sent again."""
        reply = self._exchange(path, **fields)
        if reply.get("errcode") == CSRF_REJECTED:
            self._load_csrf(ADMIN_PAGE)
            reply = self._exchange(path, **fields)
        code = reply.get("errcode", 0)
        if code == DENIED:
            raise AppError("router_denied")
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
