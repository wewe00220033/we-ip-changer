"""Every sentence the user sees lives in locales/<language>.json, under one key.

To add a language, add a file there; nothing else changes.
"""

import functools
import json
from importlib.resources import files

FALLBACK = "en"
_current = FALLBACK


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


def is_rtl():
    return catalog(_current)["_direction"] == "rtl"


def text(key, **params):
    # Events may carry an error as a parameter; it becomes text in the same language.
    template = catalog(_current).get(key) or catalog(FALLBACK).get(key) or key
    return template.format(**{k: str(v) for k, v in params.items()})
