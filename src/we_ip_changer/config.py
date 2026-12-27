"""User settings. Each one is declared once here; the CLI, the window and validation
are all built from this declaration."""

import json
from dataclasses import asdict, dataclass, field, fields, replace

from we_ip_changer import paths
from we_ip_changer.errors import AppError
from we_ip_changer.i18n import languages
from we_ip_changer.themes import THEMES
from we_ip_changer.reconnect import METHODS


def _setting(default, group, **rules):
    """One setting: its default, its page in the settings dialog, and the limits
    (`low` and `high`) or `options` that apply to it."""
    return field(default=default, metadata={"group": group, **rules})


@dataclass(frozen=True)
class Settings:
    method: str = _setting("ppp_reset", "change", options=lambda: tuple(METHODS))
    attempts: int = _setting(4, "change", low=1, high=10)
    offline_seconds: int = _setting(10, "change", low=0, high=300)
    ask_change: bool = _setting(True, "change")

    heal: bool = _setting(True, "watcher")
    heal_after: int = _setting(3, "watcher", low=1, high=60)
    heal_cooldown_minutes: int = _setting(10, "watcher", low=1, high=1440)
    watch_seconds: int = _setting(120, "watcher", low=30, high=3600)
    rotate_minutes: int = _setting(0, "watcher", low=0, high=10080)
    change_on_start: bool = _setting(False, "watcher")

    ip_votes: int = _setting(2, "address", low=2, high=10)
    ip_sources: tuple = _setting(
        (
            "https://api.ipify.org",
            "https://checkip.amazonaws.com",
            "https://ifconfig.me/ip",
            "https://www.cloudflare.com/cdn-cgi/trace",
        ),
        "address",
    )

    request_timeout: int = _setting(10, "limits", low=3, high=60)
    drop_timeout: int = _setting(30, "limits", low=5, high=300)
    reconnect_timeout: int = _setting(120, "limits", low=30, high=900)
    confirm_timeout: int = _setting(45, "limits", low=5, high=300)

    phone: bool = _setting(False, "phone")
    phone_port: int = _setting(8765, "phone", low=1024, high=65535)

    live: bool = _setting(True, "devices")
    live_seconds: str = _setting("15", "devices", options=lambda: ("10", "15", "30"))
    devices_shown: str = _setting("online", "devices", options=lambda: ("online", "all", "cut", "new"))
    full_window: bool = _setting(True, "interface")
    theme: str = _setting("navy", "interface", options=lambda: tuple(THEMES))
    text_size: int = _setting(100, "interface", low=50, high=200)
    window_language: str = _setting("ar", "interface", options=languages)
    terminal_language: str = _setting("en", "interface", options=languages)
    update_check: bool = _setting(True, "interface")
    history_limit: int = _setting(1000, "interface", low=10, high=100000)
    history_days: int = _setting(0, "interface", low=0, high=3650)


FIELDS = {f.name: f for f in fields(Settings)}
GROUPS = tuple(dict.fromkeys(f.metadata["group"] for f in FIELDS.values()))
TRUE, FALSE = ("true", "on", "yes", "1"), ("false", "off", "no", "0")


def allowed(name):
    """What a setting accepts, for help texts and error messages."""
    f = FIELDS[name]
    if "options" in f.metadata:
        return " | ".join(f.metadata["options"]())
    if "low" in f.metadata:
        return f"{f.metadata['low']}-{f.metadata['high']}"
    return "true | false" if isinstance(f.default, bool) else "https://...,https://..."


def parse(name, value):
    """Turn text or JSON into a valid value, or raise an AppError saying what is allowed."""
    if name not in FIELDS:
        raise AppError("setting_unknown", name=name)
    f = FIELDS[name]
    try:
        if isinstance(f.default, bool):
            word = str(value).strip().lower()
            if word not in TRUE + FALSE:
                raise ValueError
            return word in TRUE
        if isinstance(f.default, int):
            number = int(str(value).strip())
            if not f.metadata["low"] <= number <= f.metadata["high"]:
                raise ValueError
            return number
        if isinstance(f.default, tuple):
            items = value.split(",") if isinstance(value, str) else value
            items = tuple(dict.fromkeys(str(i).strip() for i in items if str(i).strip()))
            if not items or not all(i.startswith("https://") for i in items):
                raise ValueError
            return items
        if value not in f.metadata["options"]():
            raise ValueError
        return value
    except (ValueError, TypeError):
        raise AppError("setting_invalid", name=name, value=value, allowed=allowed(name)) from None


def _build(values):
    settings = replace(Settings(), **{k: parse(k, v) for k, v in values.items()})
    if settings.ip_votes > len(settings.ip_sources):
        raise AppError("votes_exceed_sources", votes=settings.ip_votes,
                       sources=len(settings.ip_sources))  # fmt: skip
    return settings


def stamp():
    """Changes whenever the settings file does. Cheap enough to ask every few seconds."""
    try:
        found = _path().stat()
    except OSError:
        return None
    # The time alone is not enough: two quick changes can carry the same one.
    return found.st_mtime_ns, found.st_size, found.st_ino


def _path():
    return paths.data_dir() / "settings.json"


def _stored():
    try:
        values = json.loads(_path().read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            raise ValueError
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise AppError("settings_damaged", path=_path()) from None
    # Settings from another version of the program are left out rather than fatal.
    return {k: v for k, v in values.items() if k in FIELDS}


def load():
    return _build(_stored())


def update(changes):
    """Save changed settings. Only values that differ from the defaults are stored."""
    settings = _build(_stored() | changes)
    values = {k: v for k, v in asdict(settings).items() if v != FIELDS[k].default}
    paths.write_atomic(_path(), json.dumps(values, indent=2).encode())
    return settings


def reset():
    _path().unlink(missing_ok=True)
    return Settings()
