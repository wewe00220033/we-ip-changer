import logging
import sys

import pytest
from fake_router import PASSWORD

from we_ip_changer import cli, history, household, i18n, paths, privacy, problem

MAC = "00:00:5E:00:53:07"


@pytest.fixture(autouse=True)
def no_names(monkeypatch):
    monkeypatch.setattr(privacy, "_names", set())


@pytest.mark.parametrize("private", [
    "41.1.1.9", "100.68.1.2", "8.8.8.8", MAC, MAC.lower(), MAC.replace(":", "-"), MAC.replace(":", ""),
    "2001:db8::1:7", "2001:0db8:0000:0000:0000:0000:0000:0001",
])  # fmt: skip
@pytest.mark.parametrize("around", ["{}", "الـ IP العام: {}", "({})", "a={}, b", "{} ← 1", "from {}."])
def test_addresses_never_survive(private, around):
    cleaned = privacy.clean(around.format(private))
    assert private not in cleaned and "[" in cleaned


@pytest.mark.parametrize("harmless", [
    "[12:34:56]  attempt 1 of 4", "2026-03-02 20:00:00", "version 0.9.0", "192.168.1.1", "10.0.0.138", "127.0.0.1:8765",
    "INTERNET_TR069_R_PTM2", "0.0.0.0", "HTTP 404", "30 seconds",
])  # fmt: skip
def test_what_helps_stays(harmless):
    assert privacy.clean(harmless) == harmless


def test_the_same_address_keeps_its_number():
    text = privacy.clean("41.1.1.1 -> 41.2.2.2, then 41.1.1.1")
    assert text == "[IP-1] -> [IP-2], then [IP-1]"


def test_password_names_and_folders(linked, home):
    household.rename([MAC], "Mona")
    privacy.learn(["Mona's TV", "", None, "x"])
    shown = privacy.clean(f"{PASSWORD} | Mona's TV | Mona | Monalisa | x | {paths.data_dir()} | {str(home)!r}")
    assert shown == "[password] | [device] | [device] | Monalisa | x | [data] | '[data]'"


def test_names_are_learned_from_the_router(fake, linked, pace):
    from we_ip_changer.control import Control
    from we_ip_changer.service import Service

    Control(Service(pace=pace)).look()
    assert privacy.clean("desktop and tv") == "[device] and [device]"


def test_a_traceback_in_the_log_is_clean(linked):
    try:
        raise ValueError(f"41.9.9.9 {MAC} {PASSWORD}")
    except ValueError:
        record = logging.LogRecord("x", logging.ERROR, "", 0, "failed at 41.9.9.9", (), sys.exc_info())
    line = privacy.LogFormatter("%(message)s").format(record)
    assert line.startswith("failed at [IP-1]") and "Traceback" in line
    assert not any(private in line for private in ("41.9.9.9", MAC, PASSWORD))


def test_the_log_of_the_watcher_is_clean_also_an_old_one(linked, home, monkeypatch):
    home.mkdir(exist_ok=True)
    for name in ("watcher.log", "watcher.log.1"):
        (home / name).write_text(f"old line 41.7.7.7 {MAC}\n", encoding="utf-8")

    class Watcher:
        def __init__(self, service, emit):
            self.emit = emit

        def run(self):
            self.emit("watch_ip_changed", before="41.1.1.1", after="41.2.2.2")

    monkeypatch.setattr(cli.watcher, "Watcher", Watcher)
    assert cli.main(["watch"]) == 0
    text = (home / "watcher.log").read_text(encoding="utf-8")
    assert "old line [IP-1] [MAC]" in text and "[IP-1] -> [IP-2]" in text
    assert "41." not in text + (home / "watcher.log.1").read_text(encoding="utf-8")


def test_a_long_report_keeps_the_newest_steps():
    i18n.set_language("ar")
    body = problem.report([f"[10:00:{n:02}]  خطوة رقم {n} على 41.1.1.{n}" for n in range(60)], "Huawei HG630 V2")
    link = problem.link(body)
    assert len(link) < 6200 and "10%3A00%3A59" in link and "10%3A00%3A00" not in link
    assert "41.1.1" not in link and "%60%60%60%0A" == link[-12:]


def test_history_is_kept_as_long_as_wanted(home):
    history.add(history.SEEN, None, "41.1.1.1", 1000)
    path = history._path()
    path.write_text(path.read_text().replace(history.read()[0]["time"][:10], "2020-01-01"))
    history.add(history.SEEN, None, "41.1.1.2", 1000)
    assert len(history.read()) == 2, "0 days means without a limit"
    history.add(history.SEEN, None, "41.1.1.3", 1000, days=30)
    assert [e["after"] for e in history.read()] == ["41.1.1.2", "41.1.1.3"]


def test_history_of_the_command_line(linked, tmp_path, capsys):
    history.add(history.UNCHANGED, "41.1.1.1", "41.1.1.1", 1000, tries=("same", "same"))
    history.add(history.CHANGED, "41.1.1.1", "41.1.1.2", 1000, tries=("same", "changed"))
    assert cli.main(["history"]) == 0
    shown = capsys.readouterr().out
    assert "same address, changed" in shown and i18n.text("history_totals", tried=2, changed=1, unchanged=1) in shown
    file = tmp_path / "h.csv"
    assert cli.main(["history", "--csv", str(file), "--days", "1"]) == 0
    assert file.read_bytes().startswith(b"\xef\xbb\xbftime,event") and "41.1.1.2" in file.read_text("utf-8-sig")


def test_quick_check_of_the_command_line(fake, linked, capsys):
    assert cli.main(["check"]) == 0
    assert "All good" in capsys.readouterr().out
    fake.asleep = 1
    assert cli.main(["check", "--json"]) == 1
    assert '"router": false' in capsys.readouterr().out
