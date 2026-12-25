"""One JSON line per IP event, newest last."""

import csv
import io
import json
import time
from datetime import datetime, timedelta

from we_ip_changer import paths
from we_ip_changer.i18n import listed, text

CHANGED, UNCHANGED, SEEN, HEALED = "changed", "unchanged", "seen", "healed"
TRIES = "changed", "same", "cgnat", "unconfirmed", "failed"
LINE_CUT, LINE_BACK = "line_cut", "line_back"  # written by 0.6 and 0.7.0


WHEN = "%Y-%m-%d %H:%M:%S"
CSV_COLUMNS = "time", "event", "before", "after", "attempts", "result", "each_attempt"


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


def _since(events, days, now=None):
    """Events of the last `days` days, today included. 0 means all of them."""
    if not days:
        return events
    first = f"{(now or datetime.now()) - timedelta(days=days - 1):%Y-%m-%d}"
    return [e for e in events if str(e["time"]) >= first]


def recent(days, now=None):
    return _since(read(), days, now)


def add(event, before, after, limit, days=0, tries=()):
    """`tries` has one word for each reconnect: changed, same, cgnat, unconfirmed or failed."""
    entry = {"time": time.strftime(WHEN), "event": event, "before": before, "after": after}
    if tries:
        entry["tries"] = list(tries)
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Appending lets the window and the watcher write at the same time without losing lines.
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    events = read()
    kept = _since(events, days)
    if len(kept) > limit + limit // 5:
        kept = kept[-limit:]
    if len(kept) < len(events):
        paths.write_atomic(path, "".join(json.dumps(e) + "\n" for e in kept).encode())


def tries(event):
    """The result of each reconnect. Empty for events from before 0.9.0."""
    found = event.get("tries")
    return [str(one) for one in found] if isinstance(found, list) else []


def explain(event):
    """The attempts in words, such as "3 attempts: same IP, same IP, changed"."""
    each = tries(event)
    known = [text("try_" + one) if one in TRIES else one for one in each]
    return text("history_tries", count=len(each), results=listed(known)) if each else ""


def totals(events):
    """How often the program tried to change the address, and how it ended."""
    ours = [e["event"] for e in events if e["event"] in (CHANGED, UNCHANGED)]
    return {"tried": len(ours), "changed": ours.count(CHANGED), "unchanged": ours.count(UNCHANGED)}


def as_csv(events, label=str):
    """For a spreadsheet. `label` turns the name of an event into text."""
    out = io.StringIO(newline="")
    rows = csv.writer(out)
    rows.writerow(CSV_COLUMNS)
    for e in events:
        each = tries(e)
        rows.writerow((e["time"], label(e["event"]), e["before"] or "", e["after"] or "",
                       len(each) or "", each[-1] if each else "", " ".join(each)))  # fmt: skip
    return out.getvalue()


def save_csv(path, events, label=str):
    # The mark at the start is how Excel knows that this is not in an old Arabic code page.
    paths.write_atomic(path, as_csv(events, label).encode("utf-8-sig"))


def clear():
    paths.write_atomic(_path(), b"")


def last_ip():
    return next((e["after"] for e in reversed(read()) if e["after"]), None)
