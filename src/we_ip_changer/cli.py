"""Command line. Command dispatch adapted from huawei-wan-reconnect (MIT, (c) 2026 back1ply)."""

import argparse
import contextlib
import getpass
import json
import logging
import logging.handlers
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from we_ip_changer import (
    __version__, autostart, config, credentials, doctor, history, paths, phone, privacy,
    routers, shortcuts, updates, watcher,
)  # fmt: skip
from we_ip_changer.control import Control
from we_ip_changer.daily import clock_text
from we_ip_changer.devices import mac_key, unmarked
from we_ip_changer.errors import AppError
from we_ip_changer.i18n import set_language, text, when
from we_ip_changer.service import Service

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_UNCHANGED, EXIT_STOPPED = 0, 1, 2, 3, 130


def interactive():
    """True only when a person can answer. Windows reports NUL as a TTY, so stderr counts too."""
    return all(stream and stream.isatty() for stream in (sys.stdin, sys.stderr))


def confirm(key, yes, **params):
    if yes:
        return True
    if not interactive():
        raise AppError("needs_yes")
    if input(f"{text(key, **params)} [y/N] ").strip().lower() in ("y", "yes"):
        return True
    say("cancelled")
    return False


def say(key, **params):
    """Progress goes to stderr, so stdout holds only the result."""
    print(f"[{time.strftime('%H:%M:%S')}] {text(key, **params)}", file=sys.stderr, flush=True)


def show(document, lines, as_json):
    print(json.dumps(document, ensure_ascii=False) if as_json else "\n".join(lines))


def positive(value):
    number = int(value)
    if number < 1:
        raise ValueError
    return number


# --- commands: each has `add` options and returns an exit code -------------------------


def setup(args):
    if args.forget:
        print(text("forgotten" if credentials.forget() else "nothing_saved"))
        return EXIT_OK
    if not interactive():
        raise AppError("needs_terminal")
    model = routers.get(args.model)
    host, user = args.host or routers.address(model), args.user or model.default_user
    if not args.host and host != model.default_host and not confirm(
        "ask_host", False, host=host, usual=model.default_host
    ):
        return EXIT_ERROR
    print(text("setup_intro", title=model.title, host=host, user=user))
    Service(say).setup(host, user, getpass.getpass(text("password_prompt")), args.model)
    return EXIT_OK


def check(args):
    found = Service(say).health()
    show(found.to_dict(), [text(found.key, **found.params)], args.json)
    if found.gateway:
        say("gateway_elsewhere", gateway=found.gateway)
    return EXIT_OK if found.good else EXIT_ERROR


def status(args):
    found = Service(say).status()
    rows = [
        f"{'*' if c is found.active else ' '} {c.name:30} {c.status:14} {c.ipv4 or '-':16} {c.kind}"
        for c in (found.connections if args.all else found.shown)
    ]
    if found.hidden and not args.all:
        rows.append(f"  {text('connections_hidden', count=found.hidden)}")
    if found.public.warp:
        rows.append(text("warp_on"))
    rows.append(text("ip_now", ip=found.public.ip) if found.public.ip else text("ip_unconfirmed"))
    if found.active:
        rows.append(text(f"kind_{found.active.kind}"))
    show(found.to_dict(), rows, args.json)
    return EXIT_OK


def change_ip(args):
    def approve(connection):
        if args.dry_run:
            say("dry_run")
            return False
        return confirm("ask_change", args.yes)

    service = Service(say)
    service.countdown = _countdown
    outcome = service.change(args.wan, args.attempts, approve)
    if outcome is None:
        return EXIT_OK if args.dry_run else EXIT_ERROR
    line = text(outcome.reason, before=outcome.before, after=outcome.after)
    show(outcome.to_dict(), [line], args.json)
    return EXIT_OK if outcome.changed else EXIT_UNCHANGED


def _countdown(seconds):
    """On one line that keeps changing, and only for a person."""
    if sys.stderr and sys.stderr.isatty():
        shown = f"  {seconds // 60}:{seconds % 60:02}  (Ctrl+C)" if seconds else ""
        print(f"\r{shown:24}\r{shown}", end="", file=sys.stderr, flush=True)


def length(value):
    """90m, 2h, 1d12h or "open"."""
    if value == "open":
        return None
    found = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?", value)
    if not value or not found:
        raise ValueError
    days, hours, minutes = (int(n or 0) for n in found.groups())
    return timedelta(days=days, hours=hours, minutes=minutes)


def _device_rows(home):
    for row in home.rows:
        marks = [text("device_mine")] * row.mine + [text("device_protected")] * row.protected
        if row.cut:
            end = home.end(row.cut)
            marks.append(text("device_cut_until", time=when(end)) if end else text("device_cut_open"))
        if daily := home.hours(row):
            key = "device_resting" if row.resting else "device_daily"
            marks.append(text(key, start=clock_text(daily.start), end=clock_text(daily.end)))
        state = "*" if row.device.active else " "
        yield f"{state} {row.name:28} {row.device.port or '-':6} {row.device.ip or '-':16} {row.device.key}  {', '.join(marks)}"


def _show_home(home, as_json=False):
    rows = list(_device_rows(home))
    if home.all_cut:
        end = home.end(home.cut)
        rows.append(text("line_cut_until", time=when(end)) if end else text("line_cut_open"))
    show(home.to_dict(), rows or [text("devices_none")], as_json)
    for name in home.left_out:
        say("device_left_out", name=name)
    return EXIT_OK


def devices(args):
    return _show_home(Control(Service(say)).look(), args.json)


def _find(home, wanted):
    """One device by its name or address."""
    wanted = unmarked(wanted).strip()
    found = [r for r in home.rows if r.name.casefold() == wanted.casefold() or r.device.key == mac_key(wanted)]
    if not found or any(r.device.key not in found[0].mates for r in found):
        raise AppError("device_unknown" if not found else "device_several", name=wanted)
    return found[0]


def _agree_to_cut(key, args, **params):
    if args.length is None:
        return confirm(key + "_open", args.yes, **params)
    if key == "ask_cut" and args.length > Control.MAX_CUT:
        return confirm("ask_cut_long", args.yes, time=when(datetime.now() + args.length), **params)
    return confirm(key + "_until", args.yes, time=when(datetime.now() + args.length), **params)


def cut(args):
    control = Control(Service(say))
    if args.target == "all":
        if not _agree_to_cut("ask_cut_line", args):
            return EXIT_ERROR
        return _show_home(control.cut_all(args.length))
    if args.target == "others":
        if not _agree_to_cut("ask_cut_others", args):
            return EXIT_ERROR
        return _show_home(control.cut_others(args.length))
    row = _find(control.look(), args.target)
    if row.guarded and not args.sure:
        raise AppError("device_guarded", name=row.name)
    if not _agree_to_cut("ask_cut", args, name=row.name):
        return EXIT_ERROR
    return _show_home(control.cut(row.mates, args.length, sure=args.sure))


def restore(args):
    control = Control(Service(say))
    if args.target == "all":
        return _show_home(control.restore_all())
    if args.target == "others":
        return _show_home(control.restore_others())
    return _show_home(control.restore(_find(control.look(), args.target).mates))


def router_report(args):
    print("\n".join(text(key, **params) for key, params in Control(Service(say)).report()))
    return EXIT_OK


def reboot(args):
    if not confirm("ask_reboot", args.yes):
        return EXIT_ERROR
    Service(say).reboot()
    return EXIT_OK


def watch(args):
    if args.stop:
        print(text("watch_stopping" if watcher.request_stop() else "check_watcher_off"))
        return EXIT_OK
    log = logging.getLogger("we_ip_changer")
    log.setLevel(logging.INFO)
    paths.data_dir().mkdir(parents=True, exist_ok=True)
    for old in paths.data_dir().glob("watcher.log*"):
        with contextlib.suppress(OSError):  # open in another program: the next start does it
            privacy.clean_file(old)
    handlers = [logging.handlers.RotatingFileHandler(
        paths.data_dir() / "watcher.log", maxBytes=512_000, backupCount=2, encoding="utf-8"
    )]  # fmt: skip
    if sys.stderr:  # there is no console when Windows starts it
        handlers.append(logging.StreamHandler())
    for handler in handlers:
        handler.setFormatter(privacy.LogFormatter("%(asctime)s %(message)s"))
        log.addHandler(handler)

    def emit(key, **params):
        log.info(text(key, **params))

    try:
        watcher.Watcher(Service(emit), emit).run()
    finally:
        for handler in handlers:
            log.removeHandler(handler)
            handler.close()
    return EXIT_OK


def autostart_(args):
    if args.action != "status":
        {"on": autostart.enable, "off": autostart.disable}[args.action]()
    print(text(f"autostart_{autostart.state()}"))
    return EXIT_OK


def shortcut(args):
    if args.action == "on":
        shortcuts.create()
        print(text("shortcut_made"))
    else:
        shortcuts.remove()
        print(text("shortcut_removed"))
    return EXIT_OK


def phone_(args):
    if args.action in ("on", "off"):
        config.update({"phone": args.action == "on"})
    if args.action == "new-code":
        phone.renew()
    settings = config.load()
    if args.action == "on" and not watcher.is_running():
        autostart.start_now()
    if not settings.phone:
        print(text("phone_off"))
        return EXIT_OK
    print(text("phone_open", url=phone.url(settings) or text("phone_no_network")))
    print(text("phone_code", code=phone.access().shown_code))
    print(text("phone_note"))
    return EXIT_OK


def config_(args):
    if args.reset:
        settings = config.reset()
    elif args.name and args.value is not None:
        settings = config.update({args.name: args.value})
    else:
        settings = config.load()
    names = [args.name] if args.name else list(config.FIELDS)
    if args.name and args.name not in config.FIELDS:
        raise AppError("setting_unknown", name=args.name)
    values = {name: getattr(settings, name) for name in names}
    rows = []
    for name, value in values.items():
        shown = ",".join(value) if isinstance(value, tuple) else str(value)
        rows += [f"{name} = {shown}", f"    {text('setting_' + name)} ({config.allowed(name)})"]
    show(values, rows, args.json)
    return EXIT_OK


def history_(args):
    events = history.recent(args.days)
    if args.csv:
        history.save_csv(Path(args.csv), events, lambda event: text("event_" + event))
        print(text("history_saved", count=len(events), path=args.csv))
        return EXIT_OK
    totals = history.totals(events)
    rows = [
        f"{e['time']}  {text('event_' + e['event']):34} {e['before'] or '-'} -> {e['after'] or '-'}"
        + (f"  ({history.explain(e)})" if history.tries(e) else "")
        for e in events[-args.limit:]
    ]
    if totals["tried"]:
        rows.append(text("history_totals", **totals))
    show(events[-args.limit:], rows or [text("history_empty")], args.json)
    return EXIT_OK


def doctor_(args):
    worst = EXIT_OK
    for level, key, params in doctor.run(Service(say)):
        print(f"[{level.upper():4}] {text(key, **params)}")
        if level == doctor.FAIL:
            worst = EXIT_ERROR
    return worst


def update(args):
    release = updates.find()
    if not release:
        print(text("update_none", version=__version__))
        return EXIT_OK
    print(text("update_available", version=release.version, now=__version__))
    if args.check:
        return EXIT_OK
    if not confirm("ask_update", args.yes, version=release.version):
        return EXIT_ERROR
    updates.install(release, say)
    return EXIT_OK


def gui(args):
    from we_ip_changer.gui import main as run_window

    return run_window()


def prayer_notice(args):
    from we_ip_changer.gui_prayer import announce

    return announce(args.cut)


# name: (function, options). Help texts are the locale keys "command_<name>".
_JSON = ("--json", {"action": "store_true"})
_YES = ("--yes", {"action": "store_true"})
COMMANDS = {
    "gui": (gui, ()),
    "setup": (setup, (
        ("--host", {}), ("--user", {}),
        ("--model", {"choices": lambda: tuple(routers.available()), "default": routers.DEFAULT}),
        ("--forget", {"action": "store_true"}),
    )),
    "check": (check, (_JSON,)),
    "status": (status, (("--all", {"action": "store_true"}), _JSON)),
    "change-ip": (change_ip, (
        ("--attempts", {"type": lambda v: config.parse("attempts", v)}), ("--wan", {}),
        ("--dry-run", {"action": "store_true"}), _YES, _JSON,
    )),
    "devices": (devices, (_JSON,)),
    "cut": (cut, (
        ("target", {}), ("length", {"type": length}), ("--sure", {"action": "store_true"}), _YES,
    )),
    "restore": (restore, (("target", {}),)),
    "router-report": (router_report, ()),
    "reboot": (reboot, (_YES,)),
    "watch": (watch, (("--stop", {"action": "store_true"}),)),
    "autostart": (autostart_, (("action", {"choices": ("on", "off", "status")}),)),
    "shortcut": (shortcut, (("action", {"choices": ("on", "off")}),)),
    "phone": (phone_, (
        ("action", {"nargs": "?", "choices": ("on", "off", "show", "new-code"), "default": "show"}),
    )),
    "config": (config_, (
        ("name", {"nargs": "?"}), ("value", {"nargs": "?"}),
        ("--reset", {"action": "store_true"}), _JSON,
    )),
    "history": (history_, (
        ("--limit", {"type": positive, "default": 20}), ("--days", {"type": positive, "default": 0}),
        ("--csv", {"metavar": "FILE"}), _JSON,
    )),
    "doctor": (doctor_, ()),
    "prayer-notice": (prayer_notice, (("cut", {"nargs": "+"}),)),
    "update": (update, (("--check", {"action": "store_true"}), _YES)),
}  # fmt: skip


def build_parser():
    parser = argparse.ArgumentParser(prog="we-ip", description=text("app_description"))
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    for name, (function, options) in COMMANDS.items():
        summary = text("command_" + name)
        sub = commands.add_parser(name, help=summary, description=summary)
        sub.set_defaults(function=function)
        for flag, extra in options:
            extra = {k: v() if k == "choices" and callable(v) else v for k, v in extra.items()}
            sub.add_argument(flag, help=text("option_" + flag.strip("-")), **extra)
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        set_language(config.load().terminal_language)
    except AppError:
        pass  # the command itself will report damaged settings, or repair them
    parser = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        parser.print_help()
        return EXIT_USAGE
    try:
        args = parser.parse_args(argv)
        return args.function(args)
    except AppError as e:
        print(text("error", problem=e), file=sys.stderr)
        return EXIT_ERROR
    except OSError as e:  # full disk, no permission and the like
        print(text("unexpected", problem=e), file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(text("cancelled"), file=sys.stderr)
        return EXIT_STOPPED
