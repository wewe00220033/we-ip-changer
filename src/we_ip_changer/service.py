"""Everything the program can do, independent of how it is shown.

The command line, the window and the watcher all call this class, so they behave the same.
"""

import contextlib
from dataclasses import asdict, dataclass

from we_ip_changer import (
    config, credentials, history, household, locks, network, publicip, routers, vault,
)  # fmt: skip
from we_ip_changer.errors import AppError, Cancelled, LoginRefused, NoReply, SessionExpired
from we_ip_changer.pace import Pace
from we_ip_changer.reconnect import METHODS
from we_ip_changer.wan import pick

MAX_RELOGINS = 2
# Seconds of quiet after an attempt that did not change the address, longer each time: WE often
# keeps an address for the same line for a while. The last one repeats.
PAUSES = (30, 60, 180)
REBOOT_DROP, REBOOT_BACK = 60, 420
# The open list of devices reads the router every few seconds, here and on a phone, and each time
# takes about three. So whoever finds the router taken waits a moment.
TURN_SECONDS, TURN_PAUSE = 8, 0.5
OTHERS_TRIES, OTHERS_PAUSE = 3, 2.5


@dataclass(frozen=True)
class Outcome:
    changed: bool
    before: str
    after: str | None
    attempts: int
    reason: str  # a text key: why it did or did not work
    tries: tuple = ()  # one word for each attempt, as in the history

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Health:
    """What can be told without a login, in one sentence."""

    host: str
    router: bool
    public: publicip.PublicIP
    gateway: str | None  # where the system sees a router, when `host` is somewhere else
    cut: bool = False  # this computer's internet was cut on purpose

    @property
    def key(self):
        if self.public.warp:
            return "warp_on"
        if self.public.online:
            if not self.router:
                return "health_no_router"
            return "health_good" if self.public.ip else "health_unsure"
        if self.cut:
            return "health_cut"
        return "health_no_internet" if self.router else "health_nothing"

    @property
    def good(self):
        return self.key == "health_good"

    @property
    def params(self):
        return {"ip": self.public.ip, "host": self.host}

    def to_dict(self):
        return {"router": self.router, "internet": self.public.online, "public_ip": self.public.ip,
                "warp": self.public.warp, "result": self.key}  # fmt: skip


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

    def __init__(self, router, login, emit, pace, patient=True):
        self._router, self._login, self._emit = router, login, emit
        self._pace, self._patient = pace, patient
        self._relogins = MAX_RELOGINS
        self.usage = None  # what goes through the network, once it was counted in this session
        self.presence = None  # who was here when, once the router's log was read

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
        """Only "somebody else is logged in" is tried again. A wrong password never is."""
        for left in reversed(range(OTHERS_TRIES if self._patient else 1)):
            try:
                return self._router.login(self._login.user, self._login.password)
            except LoginRefused as e:
                if e.wrong_password:
                    # Trying it again on the next run would soon lock the router.
                    credentials.forget()
                    raise AppError("saved_password_wrong") from None
                if e.code != "login_duplicate" or not left:
                    raise
            self._pace.sleep(OTHERS_PAUSE)
        return None

    def _close(self):
        if not (self._router.logout() or self._router.logout()):
            self._emit("logout_unconfirmed")

    @property
    def router_id(self):
        """Tells two routers apart."""
        return self._login.fingerprint or self._login.host

    def do(self, action, renew=True):
        """Run `action(router)`. If the login had ended, log in and run it again, unless it is
        not worth that."""
        while True:
            try:
                return action(self._router)
            except SessionExpired:
                if self._relogins <= 0 or not renew:
                    raise
                self._relogins -= 1
                self._emit("session_renewed")
                self._sign_in()


class Service:
    """`emit(key, **params)` receives progress, as text keys that any interface can show.
    `countdown(seconds)` is called every second while the next attempt waits, and with 0 in the
    end. It may raise `Cancelled`."""

    def __init__(self, emit=lambda key, **params: None, pace=None):
        self.emit = emit
        self.pace = pace or Pace()
        self.countdown = lambda seconds: None

    # --- reading -------------------------------------------------------------------

    def public_ip(self, settings=None, sources=None):
        s = settings or config.load()
        return publicip.lookup(sources or s.ip_sources, s.ip_votes, s.request_timeout)

    @contextlib.contextmanager
    def session(self, settings, patient=True):
        login = credentials.load()
        router = routers.get(login.model)(login.host, login.fingerprint, settings.request_timeout)
        with (locks.hold(locks.ROUTER, self._waiting(patient)),
              Session(router, login, self.emit, self.pace, patient) as session):  # fmt: skip
            yield session

    def _waiting(self, patient=True):
        """For `locks.hold`: wait a moment for whoever has the router."""
        until = self.pace.now() + (TURN_SECONDS if patient else 0)

        def wait():
            if self.pace.now() >= until:
                return False
            self.pace.sleep(TURN_PAUSE)
            return True

        return wait

    def status(self, public=None):
        settings = config.load()
        with self.session(settings) as session:
            connections = session.do(lambda r: r.connections())
        return Status(connections, public or self.public_ip(settings))

    def health(self):
        """Does the router answer, does the internet work, and what is the address? Without a
        login, so it can be asked as often as somebody likes."""
        settings, model, saved = config.load(), routers.get(routers.DEFAULT), None
        with contextlib.suppress(AppError):
            saved = credentials.load()
        host = saved.host if saved else routers.address(model)
        router = routers.get(saved.model if saved else routers.DEFAULT)(
            host, saved.fingerprint if saved else None, settings.request_timeout
        )
        try:
            router.probe()
            answers = True
        except NoReply:
            answers = False
        gateway = None if answers else network.gateway()
        return Health(host, answers, self.public_ip(settings),
                      gateway if gateway != host else None, bool(household.cuts().own_since))  # fmt: skip

    # --- setup ---------------------------------------------------------------------

    def setup(self, host, user, password, model=routers.DEFAULT):
        """Try the login once and save it only if it works."""
        if not password:
            raise AppError("password_empty")
        if not network.is_home(host):  # the login must never leave the house
            raise AppError("host_not_local", host=host)
        router = routers.get(model)(host, None, config.load().request_timeout)
        with locks.hold(locks.ROUTER, self._waiting()):
            try:
                router.login(user, password)
            finally:
                router.logout()
        credentials.save(credentials.Credentials(model, host, user, password, router.fingerprint))
        self.emit("setup_done" if vault.encrypts() else "setup_done_plain")

    # --- changing ------------------------------------------------------------------

    def change(self, wan=None, attempts=None, approve=lambda connection: True):
        """Dial until the public IP is proven to be different. None when not approved.

        Only an address that did not change is tried again. A refused login ends everything at
        once, because three wrong passwords lock the router."""
        settings = config.load()
        total = attempts or settings.attempts
        credentials.load()  # a missing setup should be reported first, not after the checks
        self.emit("checking_ip")
        before = self._confirmed_ip(settings, 0)
        if not before:
            raise AppError("ip_unknown_before")
        self.emit("ip_now", ip=before)
        tries, outcome = [], None
        try:
            for number in range(1, total + 1):
                if tries:
                    try:
                        self._cool_down(number, total)
                    except Cancelled:
                        break  # the attempts so far still have a result
                # Logged out during the pause, so that the router's own page stays free.
                with self.session(settings) as session:
                    target = pick(session.do(lambda r: r.connections()), wan)
                    if not tries:
                        self.emit("target", name=target.name, ip=target.ipv4)
                        if not approve(target):
                            return None
                    self.emit("attempt", number=number, total=total)
                    outcome = self._attempt(session, settings, target, before, tries)
                if outcome.changed:
                    break
        finally:
            if tries:
                event = history.CHANGED if tries[-1] == "changed" else history.UNCHANGED
                after = outcome.after if outcome and tries[-1] != "failed" else None
                history.add(event, before, after, settings.history_limit, settings.history_days, tries)
        return outcome

    def _cool_down(self, number, total):
        seconds = PAUSES[min(number - 2, len(PAUSES) - 1)]
        self.emit("cooling_down", seconds=seconds, number=number, total=total)
        try:
            for left in range(seconds, 0, -1):
                self.countdown(left)
                self.pace.sleep(1)
        finally:
            with contextlib.suppress(Cancelled):
                self.countdown(0)

    def _attempt(self, session, settings, target, before, tries):
        """One reconnect, judged by the public address and not by what the router says."""
        self.pace.sleep(0)  # a Stop from before this point leaves the internet alone
        tries.append("failed")  # until the address is known
        now = self.redial(session, settings, target)
        self.emit("checking_ip")
        after = self._confirmed_ip(settings, settings.confirm_timeout)
        if not after:
            result = "unconfirmed"
        elif after != before:
            result = "changed"
        else:
            result = "cgnat" if now.kind == "cgnat" and now.ipv4 != target.ipv4 else "same"
        tries[-1] = result
        if result != "changed":
            self.emit("ip_same" if after else "ip_unconfirmed", ip=after)
        return Outcome(result == "changed", before, after, len(tries), "result_" + result, tuple(tries))

    def redial(self, session, settings, connection):
        """One reconnect with the chosen method. Returns the connection once it is back."""
        METHODS[settings.method](session, connection.id, settings, self.emit, self.pace)
        dropped = self.wait(
            session, connection.id, settings.drop_timeout, 1,
            lambda c: not c.online or c.ipv4 != connection.ipv4,
        )  # fmt: skip
        self.emit("dropped" if dropped else "drop_not_seen")
        back = self.wait(session, connection.id, settings.reconnect_timeout, 2, lambda c: c.online)
        if not back:
            back = self._bring_back(session, settings, connection)
        self.emit("back_online", ip=back.ipv4)
        return back

    def _bring_back(self, session, settings, connection):
        """The line stayed down after our command, so undo it: send Connect once ourselves."""
        self.emit("bringing_back")
        with contextlib.suppress(NoReply):
            session.do(lambda r: r.connect(connection.id))
        back = self.wait(session, connection.id, settings.reconnect_timeout, 2, lambda c: c.online)
        if not back:
            raise AppError("did_not_come_back", seconds=2 * settings.reconnect_timeout)
        return back

    def wait(self, session, wan_id, seconds, every, done):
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
        history.add(history.HEALED, None, None, settings.history_limit, settings.history_days)
        return back

    def reboot(self):
        """Restart the router, and wait until it answers again."""
        settings = config.load()
        login = credentials.load()
        with self.session(settings) as session:
            try:
                session.do(lambda r: r.reboot())
            except NoReply:
                pass  # it often restarts before answering
        self.emit("rebooting")
        router = routers.get(login.model)(login.host, login.fingerprint, settings.request_timeout)
        if not self._answers(router, REBOOT_DROP, False):
            return self.emit("reboot_unseen")
        if not self._answers(router, REBOOT_BACK, True):
            raise AppError("reboot_not_back", minutes=REBOOT_BACK // 60)
        return self.emit("reboot_done")

    def _answers(self, router, seconds, wanted):
        """Wait until the login page opens, or no longer does. Nothing is sent to it."""
        deadline = self.pace.now() + seconds
        while self.pace.now() < deadline:
            self.pace.sleep(3)
            try:
                router.probe()
                now = True
            except NoReply:
                now = False
            except AppError:
                continue  # half started
            if now == wanted:
                return True
        return False
