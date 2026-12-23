"""What the rest of the program needs from a router."""

from abc import ABC, abstractmethod


class Router(ABC):
    """One admin session. Methods raise `SessionExpired` when the login ended before the
    request was handled, `NoReply` when the outcome is unknown, `LoginRefused` or `AppError`."""

    model: str  # stable identifier, saved with the login
    title: str  # shown to the user
    default_host = "192.168.1.1"
    default_user = "admin"

    @abstractmethod
    def __init__(self, host, fingerprint=None, timeout=10): ...

    @property
    @abstractmethod
    def fingerprint(self):
        """Identifies the device last contacted, so a different one is noticed."""

    @abstractmethod
    def probe(self):
        """Check that this router answers as expected, without logging in."""

    @abstractmethod
    def login(self, user, password):
        """Must never retry a wrong password: routers lock after a few."""

    @abstractmethod
    def logout(self):
        """True once the session is over."""

    @abstractmethod
    def connections(self):
        """A list of `Connection`."""

    @abstractmethod
    def ppp_reset(self, wan_id): ...

    @abstractmethod
    def disconnect(self, wan_id): ...

    @abstractmethod
    def connect(self, wan_id): ...

    @abstractmethod
    def reboot(self): ...
