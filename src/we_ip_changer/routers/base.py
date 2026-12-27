"""What the rest of the program needs from a router."""

from abc import ABC, abstractmethod

from we_ip_changer.errors import AppError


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

    # --- devices at home: only for models that can cut a single device ----------------

    def devices(self):
        """A list of `Device`: those online now and those the router remembers."""
        raise AppError("devices_unsupported", title=self.title)

    def clock(self):
        """The router's `Clock`, which its rules follow."""
        raise AppError("devices_unsupported", title=self.title)

    def rules(self):
        """Every `Rule` about allowed times, also those that somebody else made."""
        raise AppError("devices_unsupported", title=self.title)

    def save_rule(self, rule):
        """Add a rule, or replace the one with the same `id`."""
        raise AppError("devices_unsupported", title=self.title)

    def remove_rule(self, rule_id):
        raise AppError("devices_unsupported", title=self.title)

    def save_label(self, device, label):
        """Write this in `Device.label` and leave everything else about the device as it is."""
        raise AppError("devices_unsupported", title=self.title)

    def traffic(self):
        """What each way into the home has carried so far: {"LAN1": (bytes to the devices, bytes
        from them, packets to, packets from), "WIFI": ...}. Empty for a model that does not count."""
        return {}

    def log(self):
        """Who joined and left the router's own Wi-Fi: (its time, address or None for a line about
        something else, whether it joined), the oldest first. None where that is not known."""
        return None

    def wifi_lists(self):
        """A `WifiList` for each Wi-Fi network, where the model has them."""
        return []

    def save_wifi_list(self, changed):
        raise AppError("devices_unsupported", title=self.title)

    def guest_wifi(self):
        """The `GuestWifi`, or None where there is none."""
        raise AppError("devices_unsupported", title=self.title)

    def save_guest_wifi(self, changed):
        raise AppError("devices_unsupported", title=self.title)

    def home_dns(self):
        """The `HomeDns`."""
        raise AppError("devices_unsupported", title=self.title)

    def save_home_dns(self, changed):
        raise AppError("devices_unsupported", title=self.title)

    def raw_replies(self):
        """{what was asked: the undecoded answer, or an AppError}, to see how a router differs.
        Only reads."""
        raise AppError("devices_unsupported", title=self.title)
