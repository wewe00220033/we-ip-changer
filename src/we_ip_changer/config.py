"""User settings. Each one is declared once here; the CLI, the window and validation
are all built from this declaration."""

import json
from dataclasses import asdict, dataclass, field, fields, replace

from we_ip_changer import paths
from we_ip_changer.errors import AppError
from we_ip_changer.i18n import languages
from we_ip_changer.reconnect import METHODS


def _number(default, low, high):
    return field(default=default, metadata={"low": low, "high": high})


def _choice(default, options):
    return field(default=default, metadata={"options": options})


@dataclass(frozen=True)
class Settings:
    # Changing the IP
    method: str = _choice("ppp_reset", lambda: tuple(METHODS))
    attempts: int = _number(3, 1, 10)
    attempt_pause: int = _number(10, 0, 600)
    offline_seconds: int = _number(10, 0, 300)
    # Time limits, in seconds
    request_timeout: int = _number(10, 3, 60)
    drop_timeout: int = _number(30, 5, 300)
    reconnect_timeout: int = _number(120, 30, 900)
    confirm_timeout: int = _number(45, 5, 300)
    # Public IP
    ip_votes: int = _number(2, 2, 10)
    ip_sources: tuple = (
        "https://api.ipify.org",
        "https://checkip.amazonaws.com",
        "https://ifconfig.me/ip",
        "https://www.cloudflare.com/cdn-cgi/trace",
    )
    # Background watcher
    watch_seconds: int = _number(120, 30, 3600)
    heal: bool = True
    heal_after: int = _number(3, 1, 60)
    heal_cooldown_minutes: int = _number(10, 1, 1440)
    rotate_minutes: int = _number(0, 0, 10080)
    change_on_start: bool = False
    # Interface
    window_language: str = _choice("ar", languages)
    terminal_language: str = _choice("en", languages)
    history_limit: int = _number(1000, 10, 100000)


FIELDS = {f.name: f for f in fields(Settings)}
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
