"""Every text used in the code exists in every language, and no text is left over."""

import re
import string
from pathlib import Path

import pytest

from we_ip_changer import autostart, cli, config, gui, gui_devices, gui_plans, gui_prayer, history, homenet, i18n, plans, prayer_plans, prayers
from we_ip_changer.reconnect import METHODS
from we_ip_changer.routers.huawei_hg630 import LOGIN_ERRORS

SOURCE = Path(i18n.__file__).parent
CODE = "\n".join(p.read_text(encoding="utf-8") for p in SOURCE.rglob("*.py"))
KEYS = set(i18n.catalog("en"))


def computed_keys():
    """Keys that the code puts together from parts."""
    yield from ("setting_" + name for name in config.FIELDS)
    yield from ("command_" + name for name in cli.COMMANDS)
    for _, options in cli.COMMANDS.values():
        yield from ("option_" + flag.strip("-") for flag, _ in options)
    events = history.CHANGED, history.UNCHANGED, history.SEEN, history.HEALED
    events += history.LINE_CUT, history.LINE_BACK
    yield from ("event_" + event for event in events)
    states = autostart.ON, autostart.OFF, autostart.STALE, autostart.BLOCKED, autostart.UNSUPPORTED
    yield from ("autostart_" + state for state in states)
    yield from ("kind_public", "kind_cgnat", "kind_private", "router_busy", "watcher_busy")
    yield from ("group_" + group for group in config.GROUPS)
    yield from ("choice_" + method for method in METHODS)
    yield from ("choice_" + name for name in gui_devices.FILTERS)
    yield from ("choice_" + name for what in ("live_seconds", "theme") for name in config.FIELDS[what].metadata["options"]())
    yield from (f"later_{minutes}" for minutes in gui_devices.LATER)
    yield from (f"short_{minutes}" for minutes in {*gui_plans.LENGTHS, *gui_plans.GAPS})
    yield from (f"repeat_{part}" for part in ("per", "times", "length", "gap", "order", "until"))
    yield from (f"repeat_per_{per}" for per in plans.ROUNDS)
    yield from (f"repeat_{part}" for part in ("order_random", "order_regular", "until_stopped", "until_round"))
    yield from (f"plan_repeat_{per}{end}" for per in plans.ROUNDS for end in ("", "_once"))
    yield from (key for key in KEYS if re.fullmatch(r"span_(minute|hour|day|month)_(\d+|few|many)", key))
    yield from (f"ui_watcher_{now}_{later}" for now in ("running", "stopped") for later in ("auto", "manual"))
    yield from ("hint_" + name for name in config.FIELDS if i18n.has("hint_" + name))
    yield from LOGIN_ERRORS.values()
    yield from (f"{who}_cut_{end}" for who in ("line", "others") for end in ("open", "until"))
    yield from (f"{what}_{end}" for what in ("wifi_open", "ask_wifi_open") for end in ("open", "until"))
    yield from ("column_" + name for name in gui_devices.COLUMNS)
    yield from (f"period_{days}" for days in gui.PERIODS)
    yield from (f"try_{result}" for result in history.TRIES)
    yield from (f"result_{result}" for result in ("changed", "same", "cgnat", "unconfirmed"))
    yield from ("city_" + name for name in prayers.CITIES)
    yield from ("method_" + name for name in prayers.METHODS)
    yield from ("prayer_" + name for name in (*prayers.NAMES, prayer_plans.FRIDAY, prayer_plans.NOW, *(slot.id for slot in gui_prayer.EXTRA)))
    yield from (f"prayer_{side}{sun}" for side in ("before", "at", "later") for sun in ("", "_sun"))
    yield from (f"prayer_{part}" for part in ("city", "method", "school", "summer", "notice", "who_others", "who_all", "others_note", "all_note"))
    yield from (f"prayer_sure_{kind}{end}" for kind in ("all", "guarded") for end in ("", "_again"))
    yield from (f"prayer_template_{name}" for name in ("long", "short", "friday", "ramadan"))
    yield from (f"prayer_days_{n}" for n in gui_prayer.HOLIDAYS)
    yield from (f"prayer_summer_{name}" for name in prayers.SUMMER)
    yield from (f"prayer_notice_{minutes}" for minutes in prayer_plans.NOTICES)
    yield from ("dns_" + name for name in homenet.PROTECTIVE)
    yield from (f"day_{day}" for day in range(7))
    yield from (f"signal_{level}" for level in range(4))
    yield from ("device_" + state for state in ("busy", "online", "quiet", "away"))
    yield from ("glance_" + kind for kind in ("busy", "among", "idle", "maybe", "on", "over", "here", "left", "last"))
    yield from ("unit_" + unit for unit in gui_devices.UNITS)
    yield from ("name_" + place for place in ("refused", "rule", "unseen", "soon", "shared"))
    yield from (f"length_{unit}_{number}" for unit, number in gui_devices.PRESETS + gui_devices.LONG)
    yield from (f"ask_cut{what}_{end}" for what in ("", "_others", "_these", "_line") for end in ("open", "until"))


def test_no_missing_and_no_unused_texts():
    literal = {key for key in KEYS if re.search(rf'"{re.escape(key)}"', CODE)}
    used = literal | set(computed_keys())
    assert used - KEYS == set()
    assert KEYS - used == {"_name"} - used
    calls = r'(?:text|emit|say|AppError|SessionExpired|_ask|_card)\(\s*(?:\w+, )?"(\w+)"'
    asked = {key for key in re.findall(calls, CODE) if not key.endswith("_")}
    assert asked - KEYS == set()


@pytest.mark.parametrize("language", i18n.languages())
def test_languages_match(language):
    def holes(template):
        return {name for _, name, _, _ in string.Formatter().parse(template) if name}

    texts = i18n.catalog(language)
    assert set(texts) == KEYS
    for key, template in texts.items():
        assert template.strip()
        assert holes(template) == holes(i18n.catalog("en")[key]), key
        assert "%" not in template, key  # argparse would try to fill it in


def test_unknown_language_and_key_fall_back():
    i18n.set_language("xx")
    assert i18n.text("cancelled") == "cancelled"
    assert i18n.text("no_such_key") == "no_such_key"
