import getpass
import json

import pytest
from fake_router import PASSWORD

from we_ip_changer import cli, config, credentials, i18n

RESET = ("/api/ntwk/wan", "pppreset")


@pytest.fixture
def terminal(monkeypatch):
    """Pretend a person is typing; returns the answers they will give."""
    answers = []
    monkeypatch.setattr(cli, "interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: answers.pop(0))
    monkeypatch.setattr(getpass, "getpass", lambda prompt: answers.pop(0))
    return answers


def test_exit_codes_of_change_ip(fake, linked, capsys):
    fake.next_ips = ["9.8.7.6"]
    assert cli.main(["change-ip", "--yes", "--json"]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["after"] == "9.8.7.6"
    assert cli.main(["change-ip", "--yes", "--attempts", "1"]) == cli.EXIT_UNCHANGED
    fake.other_admin = True
    assert cli.main(["change-ip", "--yes"]) == cli.EXIT_ERROR


def test_nothing_happens_without_a_yes(fake, linked, terminal, monkeypatch, capsys):
    terminal += ["", "n"]
    assert cli.main(["change-ip"]) == cli.EXIT_ERROR
    assert cli.main(["reboot"]) == cli.EXIT_ERROR
    assert cli.main(["change-ip", "--dry-run"]) == cli.EXIT_OK
    monkeypatch.setattr(cli, "interactive", lambda: False)
    assert cli.main(["change-ip"]) == cli.EXIT_ERROR
    assert "--yes" in capsys.readouterr().err
    assert fake.count(*RESET) == fake.count("/api/service/reboot.cgi") == 0


def test_setup_and_forget(fake, terminal, capsys):
    terminal.append(PASSWORD)
    assert cli.main(["setup", "--host", fake.host]) == cli.EXIT_OK
    assert credentials.load().password == PASSWORD
    assert PASSWORD not in "".join(capsys.readouterr())
    assert cli.main(["setup", "--forget"]) == cli.EXIT_OK
    assert not credentials.exist()


def test_status_hides_secrets(fake, linked, capsys):
    for args in (["status"], ["status", "--json"]):
        assert cli.main(args) == cli.EXIT_OK
        shown = "".join(capsys.readouterr())
        assert "5.6.7.8" in shown
        assert "SECRET" not in shown and PASSWORD not in shown


def test_status_is_short_unless_everything_is_asked_for(fake, linked, capsys):
    closed = {"ConnectionType": "PPP_Routed", "ConnectionStatus": "PendingDisconnect", "IPv4Addr": ""}
    fake.extra_wans = [{"ID": f"x{i}", "Name": f"SPARE_{i}", **closed} for i in range(5)]
    cli.main(["status"])
    shown = capsys.readouterr().out
    assert shown.splitlines()[0].startswith("* INTERNET") and "SPARE" not in shown
    assert i18n.text("connections_hidden", count=5) in shown
    cli.main(["status", "--all"])
    assert capsys.readouterr().out.count("SPARE") == 5
    fake.stay_down = True
    cli.main(["status"])
    assert capsys.readouterr().out.count("SPARE") == 5  # nothing is active: everything matters


def test_config_commands(home, capsys):
    assert cli.main(["config", "attempts", "7"]) == cli.EXIT_OK
    assert config.load().attempts == 7
    assert cli.main(["config", "attempts", "700"]) == cli.EXIT_ERROR
    assert cli.main(["config", "nope"]) == cli.EXIT_ERROR
    assert cli.main(["config", "--json"]) == cli.EXIT_OK
    (home / "settings.json").write_text("{")
    assert cli.main(["config"]) == cli.EXIT_ERROR
    assert "--reset" in capsys.readouterr().err
    assert cli.main(["config", "--reset"]) == cli.EXIT_OK
    assert config.load() == config.Settings()


def test_arabic_everywhere(fake, linked, capsys):
    config.update({"terminal_language": "ar"})
    for args in (["status"], ["config"], ["history"], ["doctor"]):
        cli.main(args)
        assert any("؀" <= c <= "ۿ" for c in capsys.readouterr().out), args


@pytest.mark.parametrize("command", cli.COMMANDS)
def test_help_of_every_command(command, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main([command, "--help"])
    assert e.value.code == 0
    assert cli.main([]) == cli.EXIT_USAGE
