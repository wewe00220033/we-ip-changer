"""Every sentence the user sees lives in locales/<language>.json, under one key.

To add a language, add a file there; nothing else changes.
"""

import contextlib
import functools
import json
from contextvars import ContextVar
from datetime import datetime
from importlib.resources import files

FALLBACK = "en"
_current = FALLBACK
_here = ContextVar("language", default=None)  # for one thread, while it writes for somebody else


def languages():
    folder = files("we_ip_changer") / "locales"
    return tuple(sorted(f.name[:-5] for f in folder.iterdir() if f.name.endswith(".json")))


@functools.cache
def catalog(language):
    source = files("we_ip_changer") / "locales" / f"{language}.json"
    return json.loads(source.read_text(encoding="utf-8"))


def language_name(language):
    return catalog(language)["_name"]


def set_language(language):
    global _current
    _current = language if language in languages() else FALLBACK


@contextlib.contextmanager
def speaking(language):
    """Another language in here, and only for this thread."""
    before = _here.set(language)
    try:
        yield
    finally:
        _here.reset(before)


def is_rtl():
    return catalog(_here.get() or _current)["_direction"] == "rtl"


def listed(items):
    """The sign after the comma keeps names in Latin letters in the order of the other words."""
    return ("،\u200f " if is_rtl() else ", ").join(items)


def has(key):
    return key in catalog(FALLBACK)


def text(key, **params):
    return translate(_here.get() or _current, key, **params)


def translate(language, key, **params):
    template = catalog(language).get(key) or catalog(FALLBACK).get(key) or key
    return template.format(**{k: _shown(language, v) for k, v in params.items()})


def _shown(language, value):
    """Events may carry an AppError; it becomes text in the same language."""
    if hasattr(value, "code") and hasattr(value, "params"):
        return translate(language, value.code, **value.params)
    return str(value)


def when(moment, now=None):
    """A moment the way people say it: today and tomorrow by name, later ones with the date."""
    days = (moment.date() - (now or datetime.now()).date()).days
    key = {0: "time_today", 1: "time_tomorrow"}.get(days, "time_date")
    return text(key, time=f"{moment:%H:%M}", date=f"{moment:%d/%m}")
