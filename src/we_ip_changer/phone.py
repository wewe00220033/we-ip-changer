"""Control from a phone: a small web page, for devices on the home network only.

`Host` runs inside the watcher and follows the settings `phone` and `phone_port`. A phone is
let in once it sends the code shown on the computer; after that it keeps a random key in a
cookie. The page never asks for the router password and never shows it.
"""

import hmac
import json
import re
import secrets
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler
from importlib.resources import files
from socketserver import ThreadingTCPServer

from we_ip_changer import config, credentials, history, household, i18n, network, paths, plans, prayer_plans, vault, wording
from we_ip_changer.devices import mac_key, one_device
from we_ip_changer.errors import AppError, Cancelled
from we_ip_changer.pace import Pace
from we_ip_changer.service import Service

BIND = "0.0.0.0"
MAX_WRONG, LOCK_SECONDS = 5, 60
MAX_BODY, MAX_DISCARDED = 1024, 65536
MAX_PLANS = 300_000  # what the app gives is longer
LONG = "/api/take", "/api/prayer/override"
HISTORY_SHOWN = 8
COOKIE = "weip"
PAGE_TEXTS = (
    "app_title", "ui_current_ip", "ui_previous_ip", "ui_change", "ui_check", "ui_stop",
    "ui_history", "ui_online", "ui_offline", "ui_working", "ui_ready", "ui_not_linked",
    "history_empty", "ask_change", "phone_pair_title", "phone_pair_note", "phone_enter",
    "phone_wrong_code", "phone_locked", "phone_unreachable", "phone_link_first", "phone_yes",
    "phone_no", "phone_steps", "phone_names", "phone_names_none", "phone_names_failed", "phone_names_sent",
    "phone_take", "phone_take_yes", "phone_taken", "phone_take_none",
)  # fmt: skip


# --- who may come in --------------------------------------------------------------------


@dataclass(frozen=True)
class Access:
    code: str = field(repr=False)  # typed once on each phone
    key: str = field(repr=False)  # what the phone keeps afterwards

    @property
    def shown_code(self):
        return f"{self.code[:4]} {self.code[4:]}"


def _access_path():
    return paths.data_dir() / "phone.bin"


def renew():
    """A new code. Phones that used the old one are signed out."""
    access = Access(f"{secrets.randbelow(10**8):08}", secrets.token_urlsafe(32))
    document = json.dumps({"code": access.code, "key": access.key})
    paths.write_atomic(_access_path(), vault.seal(document.encode()))
    return access


def access():
    try:
        return Access(**json.loads(vault.unseal(_access_path().read_bytes())))
    except (OSError, ValueError, TypeError, AppError):
        return renew()  # missing or damaged: a fresh code is always safe


def prayer_key():
    """For the app, which keeps it to put its cuts around the prayers together with those here.
    It opens nothing else, and a new code ends it as well."""
    return hmac.new(access().key.encode(), b"prayer", "sha256").hexdigest()


def url(settings):
    """What to type on the phone, or None when this computer is not on a home network."""
    address = network.own_address()
    return f"http://{address}:{settings.phone_port}" if address else None


def is_up(settings):
    try:
        with socket.create_connection(("127.0.0.1", settings.phone_port), timeout=1):
            return True
    except OSError:
        return False


# --- what a phone can do ----------------------------------------------------------------


def _look(desk, service):
    desk.show_ip(service.public_ip())


def _check(desk, service):
    health = service.health()
    desk.show_ip(health.public)
    if health.good and credentials.exist():
        if active := service.status(health.public).active:
            service.emit(f"kind_{active.kind}")
    return "good" if health.good else "warn", health.key, health.params


def _change(desk, service):
    outcome = service.change()
    if outcome.after:
        desk.ip, desk.online = outcome.after, True
    level = "good" if outcome.changed else "warn"
    return level, outcome.reason, {"before": outcome.before, "after": outcome.after}


ACTIONS = {"look": _look, "check": _check, "change": _change}


class Desk:
    """Runs one action at a time and remembers what every phone should see."""

    def __init__(self, make_service):
        self._make_service = make_service
        self._lock = threading.Lock()
        self._worker = None
        self._cancel = threading.Event()
        self.busy, self.started = None, 0.0
        self.waiting = 0  # seconds until the next attempt
        self.ip, self.online = None, None
        self.lines, self.result = [], None

    def show_ip(self, found):
        self.ip, self.online = found.ip, found.online

    def start(self, name):
        """False when something is already running."""
        with self._lock:
            if self.busy:
                return False
            self.busy, self.started = name, time.monotonic()
            self.lines, self.result, self.waiting = [], None, 0
            self._cancel = threading.Event()
            service = self._make_service(self._emit, Pace(self._cancel))
            service.countdown = self._count
            # Not a daemon: leaving must not cut off the router logout.
            self._worker = threading.Thread(target=self._work, args=(name, service))
            self._worker.start()
        return True

    def _work(self, name, service):
        try:
            self.result = ACTIONS[name](self, service)
        except AppError as e:
            self.result = "warn" if isinstance(e, Cancelled) else "bad", e.code, e.params
        except Exception as e:
            self.result = "bad", "unexpected", {"problem": repr(e)}
        finally:
            self.busy = None

    def _emit(self, key, **params):
        self.lines = [*self.lines[-50:], (time.strftime("%H:%M:%S"), key, params)]

    def _count(self, seconds):
        self.waiting = seconds

    def stop(self, wait=False):
        self._cancel.set()
        if wait and self._worker:
            self._worker.join()

    def state(self, language):
        busy, result = self.busy, self.result
        return {
            "linked": credentials.exist(),
            "busy": busy,
            "seconds": int(time.monotonic() - self.started) if busy else 0,
            "waiting": self.waiting if busy else 0,
            "ip": self.ip,
            "online": self.online,
            "result": result and {"level": result[0],
                                  "text": i18n.translate(language, result[1], **result[2])},
            "lines": [{"time": when, "text": i18n.translate(language, key, **params)}
                      for when, key, params in self.lines],
            "history": [{**e, "text": i18n.translate(language, "event_" + e["event"])}
                        for e in history.read(HISTORY_SHOWN)],
        }  # fmt: skip


# --- the web server ---------------------------------------------------------------------


class Refused(Exception):
    def __init__(self, status):
        self.status = status


class _Server(ThreadingTCPServer):
    # Not HTTPServer: that one asks DNS for its own name, which hangs while the internet is down.
    daemon_threads = True
    # On Windows this option would let two programs share one port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, address, desk):
        self.desk = desk
        self.wrong, self.locked_until = 0, 0.0
        self.pairing = threading.Lock()
        super().__init__(address, _Handler)

    def handle_error(self, request, client_address):
        pass  # a phone that lost its Wi-Fi in the middle of a reply


class _Handler(BaseHTTPRequestHandler):
    timeout = 10
    server_version, sys_version = "we-ip", ""
    _body_read = False

    def log_message(self, *args):
        pass

    def do_GET(self):
        self._answer(self._get)

    def do_POST(self):
        self._answer(self._post)

    def _answer(self, handle):
        try:
            # Checking the name as well stops websites that point their own name at us.
            if not (network.is_home(self.client_address[0]) and self._own_host()):
                raise Refused(403)
            handle()
        except Refused as e:
            self._discard_body()
            self._send(e.status, {})

    def _own_host(self):
        host = self.headers.get("Host", "")
        return network.is_home(host) or host.partition(":")[0] == "localhost"

    def _get(self):
        if self.path == "/":
            return self._send_page()
        if self.path == "/icon.svg":
            return self._send(200, _asset("icon.svg"), "image/svg+xml")
        if self.path not in ("/api/state", "/api/names"):
            raise Refused(404)
        self._require_key()
        if self.path == "/api/state":
            return self._send(200, self.server.desk.state(_language()))
        try:
            own = [mac_key(mac) for mac in network.own_macs()]
            prayer = {"prayers": prayer_plans.give(own), "pass": prayer_key()}
            return self._send(200, household.handover(own) | plans.give() | prayer)
        except (AppError, OSError):
            raise Refused(500) from None  # the window says what is wrong with the file

    def _post(self):
        body = self._body()
        # Other websites cannot send this header, so they cannot press our buttons.
        origin = self.headers.get("Origin")
        if self.headers.get("X-WE-IP") != "1" or origin not in (None, f"http://{self.headers['Host']}"):
            raise Refused(403)
        name = self.path.removeprefix("/api/")
        if name == "pair":
            return self._pair(body)
        self._require_key(prayer=name == "prayer/override")
        if name == "prayer/override":
            return self._override(body)
        if name == "stop":
            self.server.desk.stop()
        elif name == "take":
            return self._take(body)
        elif name not in ACTIONS:
            raise Refused(404)
        elif not self.server.desk.start(name):
            raise Refused(409)
        self._send(202, {})

    def _take(self, body):
        """The plans of the app. First only what would change, in words, and after a yes for real."""
        try:
            new, gone = plans.read_given(body)
            hubs = [key for key in map(mac_key, body.get("hubs", ())) if one_device(key)]
            book, now = household.book(), time.time()
            more, less = plans.news(new, gone)
            before, after = prayer_plans.offered(body.get("prayers"))
            hubs = [key for key in dict.fromkeys(hubs) if key not in book.hubs]
            if body.get("keep") is True:
                plans.take(new, gone)
                household.mark_hub(hubs, True)
                if after != before:
                    prayer_plans.take(body["prayers"])
            with i18n.speaking(_language()):
                said = [i18n.text("phone_take_plan", name=_who(plan, book), plan=wording.describe(plan, now)) for plan in more]
                said += [i18n.text("phone_take_stop", name=_who(plan, book), plan=wording.describe(plan, now)) for plan in less]
                said += [i18n.text("phone_take_hub", name=book.names.get(key, key)) for key in hubs]
                said += wording.prayer_news(before, after, book.names)
            return self._send(200, {"lines": said})
        except AppError as e:
            return self._send(200, {"problem": i18n.translate(_language(), e.code, **e.params)})
        except (TypeError, OSError):
            raise Refused(400) from None

    def _override(self, body):
        """The app gives everything it has about the prayers, and gets what both have together. The
        watcher, which this runs in, sees the change at once. `ready` says whether it can do anything."""
        try:
            prayer_plans.take(body)
            return self._send(200, {"prayers": prayer_plans.give(), "ready": credentials.exist()})
        except AppError as e:
            return self._send(200, {"problem": i18n.translate(_language(), e.code, **e.params)})
        except OSError:
            raise Refused(500) from None

    def _discard_body(self):
        """Closing with unread data resets the connection, and the reply would be lost."""
        size = self.headers.get("Content-Length", "")
        if not self._body_read and size.isdecimal():
            self.rfile.read(min(int(size), MAX_DISCARDED))

    def _body(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= (MAX_PLANS if self.path in LONG else MAX_BODY):
                raise Refused(413)
            self._body_read = True
            body = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            raise Refused(400) from None
        if not isinstance(body, dict):
            raise Refused(400)
        return body

    def _require_key(self, prayer=False):
        if prayer and _same(self.headers.get("X-WE-IP-Key", ""), prayer_key()):
            return
        found = re.search(rf"(?:^|;\s*){COOKIE}=([^;]*)", self.headers.get("Cookie", ""))
        if not found or not _same(found[1], access().key):
            raise Refused(401)

    def _pair(self, body):
        """The limit counts every phone together, so changing address does not help."""
        server, now = self.server, time.monotonic()
        # Phones may type Arabic digits; int() understands them.
        typed = "".join(str(int(c)) for c in str(body.get("code", "")) if c.isdecimal())
        with server.pairing:
            if now < server.locked_until:
                raise Refused(429)
            current = access()
            if not _same(typed, current.code):
                server.wrong += 1
                if server.wrong >= MAX_WRONG:
                    server.wrong, server.locked_until = 0, now + LOCK_SECONDS
                raise Refused(403)
            server.wrong = 0
        cookie = f"{COOKIE}={current.key}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict"
        self._send(200, {}, cookie=cookie)

    def _send_page(self):
        language, nonce = _language(), secrets.token_urlsafe(16)
        texts = json.dumps({key: i18n.translate(language, key) for key in PAGE_TEXTS})
        page = _asset("phone.html").decode()
        for name, value in {
            "language": language,
            "direction": i18n.catalog(language)["_direction"],
            "title": i18n.translate(language, "app_title"),
            "nonce": nonce,
            "texts": texts.replace("<", "\\u003c"),
        }.items():
            page = page.replace("{{" + name + "}}", value)
        self._send(200, page.encode(), "text/html; charset=utf-8", nonce=nonce)

    def _send(self, status, body, kind="application/json", nonce=None, cookie=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        policy = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        if nonce:
            policy += (f"; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'"
                       "; connect-src 'self'; img-src 'self'")  # fmt: skip
        self.send_response(status)
        for name, value in (
            ("Content-Type", kind), ("Content-Length", str(len(body))), ("Set-Cookie", cookie),
            ("Content-Security-Policy", policy), ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
        ):  # fmt: skip
            if value:
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


def _who(plan, book):
    return i18n.listed(dict.fromkeys(book.names.get(key, key) for key in plan.keys))


def _same(a, b):
    return hmac.compare_digest(a.encode(), b.encode())


def _asset(name):
    return (files("we_ip_changer") / "web" / name).read_bytes()


def _language():
    try:
        return config.load().window_language
    except AppError:
        return config.Settings().window_language


class Host:
    """Starts, moves and stops the server so that it matches the settings."""

    def __init__(self, make_service=Service, emit=lambda key, **params: None):
        self.desk, self.emit = Desk(make_service), emit
        self._server = self._thread = self._wanted = None

    def sync(self, settings):
        wanted = settings.phone_port if settings.phone else None
        if wanted == self._wanted:
            return
        self._stop_server()
        self._wanted = wanted
        if wanted is None:
            return
        try:
            self._server = _Server((BIND, wanted), self.desk)
        except OSError:
            self.emit("phone_port_busy", port=wanted)
            return
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.1,), daemon=True)
        self._thread.start()
        self.emit("phone_ready", port=wanted)

    def _stop_server(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._thread.join()
            self._server = None

    def close(self):
        self.desk.stop(wait=True)
        self._stop_server()
        self._wanted = None
