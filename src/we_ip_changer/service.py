"""Everything the program can do, independent of how it is shown.

The command line, the window and the watcher all call this class, so they behave the same.
"""

import contextlib
from dataclasses import asdict, dataclass

from we_ip_changer import (
    config, credentials, history, locks, network, publicip, routers, vault,
)  # fmt: skip
from we_ip_changer.errors import AppError, LoginRefused, NoReply, SessionExpired
from we_ip_changer.pace import Pace
from we_ip_changer.reconnect import METHODS
from we_ip_changer.wan import pick

MAX_RELOGINS = 2


@dataclass(frozen=True)
class Outcome:
    changed: bool
    before: str
    after: str | None
    attempts: int
    reason: str  # a text key: why it did or did not work

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Status:
    connections: list
    public: publicip.PublicIP

    @property
    def active(self):
        return next((c for c in self.connections if c.online and c.carries_internet), None)

    @property
    def shown(self):
        """What matters to the user, the active connection first. Everything when none is active."""
        if not self.active:
            return self.connections
        others = [c for c in self.connections if c.online and c is not self.active]
        return [self.active, *others]

    @property
    def hidden(self):
        return len(self.connections) - len(self.shown)

    def to_dict(self):
        return {"public_ip": self.public.ip, "warp": self.public.warp,
                "connections": [c.to_dict() for c in self.connections]}  # fmt: skip


class Session:
    """A logged-in router, always logged out at the end, even after an error or Ctrl+C."""

    def __init__(self, router, login, emit):
        self._router, self._login, self._emit = router, login, emit
        self._relogins = MAX_RELOGINS

    def __enter__(self):
        try:
            self._sign_in()
        except BaseException:
            self._close()  # the login may have worked just before the failure
            raise
        return self

    def __exit__(self, *exc):
        self._close()

    def _sign_in(self):
        try:
            self._router.login(self._login.user, self._login.password)
        except LoginRefused as e:
            if e.wrong_password:
                # Trying it again on the next run would soon lock the router.
                credentials.forget()
                raise AppError("saved_password_wrong") from None
            raise

    def _close(self):
        if not (self._router.logout() or self._router.logout()):
            self._emit("logout_unconfirmed")

    def do(self, action):
        """Run `action(router)`. If the login had ended, log in and run it again."""
        while True:
            try:
                return action(self._router)
            except SessionExpired:
                if self._relogins <= 0:
                    raise
                self._relogins -= 1
                self._emit("session_renewed")
                self._sign_in()


class Service:
    """`emit(key, **params)` receives progress, as text keys that any interface can show."""

    def __init__(self, emit=lambda key, **params: None, pace=None):
        self.emit = emit
        self.pace = pace or Pace()

    # --- reading -------------------------------------------------------------------

    def public_ip(self, settings=None, sources=None):
        s = settings or config.load()
        return publicip.lookup(sources or s.ip_sources, s.ip_votes, s.request_timeout)

    @contextlib.contextmanager
    def session(self, settings):
        login = credentials.load()
        router = routers.get(login.model)(login.host, login.fingerprint, settings.request_timeout)
        with locks.hold(locks.ROUTER), Session(router, login, self.emit) as session:
            yield session

    def status(self):
        settings = config.load()
        with self.session(settings) as session:
            connections = session.do(lambda r: r.connections())
        return Status(connections, self.public_ip(settings))

    # --- setup ---------------------------------------------------------------------

    def setup(self, host, user, password, model=routers.DEFAULT):
        """Try the login once and save it only if it works."""
        if not password:
            raise AppError("password_empty")
        if not network.is_home(host):  # the login must never leave the house
            raise AppError("host_not_local", host=host)
        router = routers.get(model)(host, None, config.load().request_timeout)
        with locks.hold(locks.ROUTER):
            try:
                router.login(user, password)
            finally:
                router.logout()
        credentials.save(credentials.Credentials(model, host, user, password, router.fingerprint))
        self.emit("setup_done" if vault.encrypts() else "setup_done_plain")

    # --- changing ------------------------------------------------------------------

    def change(self, wan=None, attempts=None, approve=lambda connection: True):
        """Dial until the public IP is proven to be different. None when not approved."""
        settings = config.load()
        attempts = attempts or settings.attempts
        credentials.load()  # a missing setup should be reported first, not after the checks
        self.emit("checking_ip")
        before = self._confirmed_ip(settings, 0)
        if not before:
            raise AppError("ip_unknown_before")
        self.emit("ip_now", ip=before)
        with self.session(settings) as session:
            target = pick(session.do(lambda r: r.connections()), wan)
            self.emit("target", name=target.name, ip=target.ipv4)
            if not approve(target):
                return None
            outcome = self._change(session, settings, target, before, attempts)
        event = history.CHANGED if outcome.changed else history.UNCHANGED
        history.add(event, before, outcome.after, settings.history_limit)
        return outcome

    def _change(self, session, settings, target, before, attempts):
        now, after = target, None
        for attempt in range(1, attempts + 1):
            self.emit("attempt", number=attempt, total=attempts)
            now = self.redial(session, settings, now)
            self.emit("checking_ip")
            after = self._confirmed_ip(settings, settings.confirm_timeout)
            if after and after != before:
                return Outcome(True, before, after, attempt, "result_changed")
            self.emit("ip_same" if after else "ip_unconfirmed", ip=after)
            if attempt < attempts:
                self.pace.sleep(settings.attempt_pause)
        if not after:
            reason = "result_unconfirmed"
        elif now.kind == "cgnat" and now.ipv4 != target.ipv4:
            reason = "result_cgnat"
        else:
            reason = "result_same"
        return Outcome(False, before, after, attempts, reason)

    def redial(self, session, settings, connection):
        """One reconnect with the chosen method. Returns the connection once it is back."""
        self.pace.sleep(0)  # a Stop from before this point leaves the internet alone
        METHODS[settings.method](session, connection.id, settings, self.emit, self.pace)
        dropped = self._wait(
            session, connection.id, settings.drop_timeout, 1,
            lambda c: not c.online or c.ipv4 != connection.ipv4,
        )  # fmt: skip
        self.emit("dropped" if dropped else "drop_not_seen")
        back = self._wait(session, connection.id, settings.reconnect_timeout, 2, lambda c: c.online)
        if not back:
            raise AppError("did_not_come_back", seconds=settings.reconnect_timeout)
        self.emit("back_online", ip=back.ipv4)
        return back

    def _wait(self, session, wan_id, seconds, every, done):
        deadline = self.pace.now() + seconds
        while self.pace.now() < deadline:
            self.pace.sleep(every)
            try:
                connections = session.do(lambda r: r.connections())
            except NoReply:
                continue  # busy redialing
            current = next((c for c in connections if c.id == wan_id), None)
            if current and done(current):
                return current
        return None

    def _confirmed_ip(self, settings, seconds):
        deadline = self.pace.now() + seconds
        while True:
            found = self.public_ip(settings)
            if found.warp:
                raise AppError("warp_on")
            if found.ip or self.pace.now() >= deadline:
                return found.ip
            self.pace.sleep(3)

    def heal(self):
        """The internet is down: dial again, unless the phone line itself is down."""
        settings = config.load()
        with self.session(settings) as session:
            target = pick(session.do(lambda r: r.connections()), online=False)
            if not target.link_up:
                raise AppError("line_down")
            back = self.redial(session, settings, target)
        history.add(history.HEALED, None, None, settings.history_limit)
        return back

    def reboot(self):
        with self.session(config.load()) as session:
            try:
                session.do(lambda r: r.reboot())
            except NoReply:
                pass  # it often restarts before answering
        self.emit("rebooting")
