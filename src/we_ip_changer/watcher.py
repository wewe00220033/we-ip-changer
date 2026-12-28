"""Background loop: notices IP changes, brings the internet back, changes the IP on schedule, and
ends the cuts that have reached their time."""

import logging
import time

from we_ip_changer import config, credentials, history, household, locks, paths, phone, plans, prayer_plans
from we_ip_changer.control import Control
from we_ip_changer.errors import AppError, Cancelled

STOP_CHECK_SECONDS = 2
CUT_SETTLES_SECONDS = 90  # after a cut, before "online" means that it was undone
log = logging.getLogger("we_ip_changer")


def _stop_file():
    return paths.data_dir() / "watcher.stop"


def is_running():
    return locks.is_held(locks.WATCHER)


def request_stop():
    """Ask a running watcher to finish. It never needs to be killed."""
    if not is_running():
        return False
    paths.write_atomic(_stop_file(), b"")
    return True


def finish_stopping(seconds=6):
    """Wait for a watcher that was asked to stop. True when none is running; False when one
    stays, in which case its stop request is withdrawn."""
    deadline = time.monotonic() + seconds
    while is_running():
        if not _stop_file().exists() or time.monotonic() > deadline:
            _stop_file().unlink(missing_ok=True)
            return False
        time.sleep(0.2)
    return True


class Watcher:
    def __init__(self, service, emit):
        self.service, self.emit, self.pace = service, emit, service.pace
        self.settings = config.Settings()
        self.failures = 0
        self.last_ip = history.last_ip()
        self.last_heal = None
        self.last_catch_up = None
        self.last_rotate = self.pace.now()
        self.start_change_done = False
        self.phone = phone.Host(emit=emit)
        self.plans = plans.Runner(Control(service), self.pace.clock, emit)
        self.prayers = prayer_plans.Runner(Control(service), emit, self._announce)
        service.countdown = self._stop_waiting
        self._phone_stamp = object()  # differs from every real one, so the first look counts

    def run(self):
        with locks.hold(locks.WATCHER):
            _stop_file().unlink(missing_ok=True)
            self.emit("watch_started")
            try:
                while self._rest():
                    self.step()
            except Cancelled:
                pass
            finally:
                self.phone.close()
                _stop_file().unlink(missing_ok=True)
                self.emit("watch_stopped")

    def _rest(self):
        """Sleep in short pieces so that a stop request is noticed. False means stop."""
        until = self.pace.now() + self.settings.watch_seconds
        while self.pace.now() < until:
            if _stop_file().exists():
                return False
            self._follow_phone_setting()
            self._guarded(self._follow_plans)
            self._guarded(self._follow_prayers)
            self.pace.sleep(STOP_CHECK_SECONDS)
        return True

    @staticmethod
    def _stop_waiting(seconds):
        """The pause between two attempts takes minutes, and a stop request cannot wait for it."""
        if seconds and _stop_file().exists():
            raise Cancelled

    def _follow_phone_setting(self):
        """The switch in the window should not have to wait for the next round."""
        if (stamp := config.stamp()) != self._phone_stamp:
            self._phone_stamp = stamp
            try:
                self.phone.sync(config.load())
            except AppError as e:
                self.emit("watch_problem", problem=e)

    def _follow_plans(self):
        """These begin on the minute, and not once in a round."""
        if credentials.exist():
            self.plans.tick()

    def _follow_prayers(self):
        if credentials.exist():
            self.prayers.tick()

    def _announce(self, document, soon):
        """In a small window of its own, because this program has none."""
        self.emit("prayer_soon", minutes=document.notice)
        paths.launch("prayer-notice", *(f"{plan.id}/{cut.parts[0].key}" for plan, cut in soon))

    def step(self):
        """One round."""
        self._guarded(self._whole_step)

    def _whole_step(self):
        try:
            self.settings = config.load()  # edits take effect without a restart
        except AppError as e:
            self.emit("watch_problem", problem=e)  # keep the last good settings
        self._end_cuts()
        self._round()

    def _guarded(self, part):
        """Nothing that goes wrong in it may end the watcher."""
        try:
            part()
        except Cancelled:
            raise
        except AppError as e:
            self.emit("watch_problem", problem=e)
        except Exception as e:
            log.exception("unexpected error in the watcher")
            self.emit("watch_problem", problem=repr(e))

    def _cooling(self, last):
        """Was this tried a short while ago? Every try is a login and maybe an interruption."""
        return last is not None and self.pace.now() - last < self.settings.heal_cooldown_minutes * 60

    def _end_cuts(self):
        """A problem here must not keep the rest of the round from running."""
        control = Control(self.service)
        if control.is_due() and not self._cooling(self.last_catch_up):
            self.last_catch_up = self.pace.now()
            try:
                control.catch_up()
            except Cancelled:
                raise
            except AppError as e:
                self.emit("watch_problem", problem=e)

    def _cut_on_purpose(self, online):
        """The user cut this computer's internet, so there is nothing to repair."""
        since = household.cuts().own_since
        if since and online and self.pace.clock() - since > CUT_SETTLES_SECONDS:
            household.note_own(None)  # brought back from somewhere else
            return False
        return bool(since)

    def _round(self):
        s = self.settings
        found = self.service.public_ip(s, s.ip_sources[: s.ip_votes])
        if not found.ip:
            found = self.service.public_ip(s)
        if self._cut_on_purpose(found.online):
            self.failures = 0
            return None
        if not found.online:
            return self._offline()
        if self.failures:
            self.emit("watch_online")
        self.failures = 0
        if found.ip and not found.warp:
            self._note(found.ip)
        now = self.pace.now()
        due = s.rotate_minutes and now - self.last_rotate >= s.rotate_minutes * 60
        first = s.change_on_start and not self.start_change_done
        if due or first:
            # Marked before trying, so a failure waits for its next turn instead of repeating.
            self.last_rotate, self.start_change_done = now, True
            self.emit("watch_rotating")
            outcome = self.service.change()
            self.emit(outcome.reason, before=outcome.before, after=outcome.after)
            self.last_ip = outcome.after or self.last_ip

    def _note(self, ip):
        if ip != self.last_ip and ip == history.last_ip():
            self.last_ip = ip  # changed from the window or the command line, already noted
        if self.last_ip and ip != self.last_ip:
            self.emit("watch_ip_changed", before=self.last_ip, after=ip)
        if ip != self.last_ip:
            history.add(history.SEEN, self.last_ip, ip, self.settings.history_limit)
            self.last_ip = ip

    def _cut_from_elsewhere(self):
        """The phone app can cut this computer too, and only the router knows about that."""
        try:
            Control(self.service).look(send=False)
        except AppError:
            return False  # nothing is known, so it is repaired as before
        return bool(household.cuts().own_since)

    def _offline(self):
        s = self.settings
        self.failures += 1
        if self.failures == 1:
            self.emit("watch_offline")
        if s.heal and self.failures >= s.heal_after and not self._cooling(self.last_heal):
            self.last_heal = self.pace.now()
            if self._cut_from_elsewhere():
                self.emit("watch_cut_elsewhere")
                self.failures = 0
                return
            self.emit("watch_healing")
            self.service.heal()
