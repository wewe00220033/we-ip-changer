"""One JSON line per IP event, newest last."""

import json
import time

from we_ip_changer import paths

CHANGED, UNCHANGED, SEEN, HEALED = "changed", "unchanged", "seen", "healed"
LINE_CUT, LINE_BACK = "line_cut", "line_back"  # written by 0.6 and 0.7.0


def _path():
    return paths.data_dir() / "history.jsonl"


def read(limit=None):
    """Past events, skipping any line that a crash or an edit has damaged."""
    try:
        lines = _path().read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return []
    events = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and {"time", "event", "before", "after"} <= event.keys():
            events.append(event)
    return events[-limit:] if limit else events


def add(event, before, after, limit):
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event,
             "before": before, "after": after}  # fmt: skip
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Appending lets the window and the watcher write at the same time without losing lines.
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    events = read()
    if len(events) > limit + limit // 5:
        paths.write_atomic(path, "".join(json.dumps(e) + "\n" for e in events[-limit:]).encode())


def clear():
    paths.write_atomic(_path(), b"")


def last_ip():
    return next((e["after"] for e in reversed(read()) if e["after"]), None)
