# Extending the program

Each part has one job, and each kind of addition has one place.

| To add | Do this |
|---|---|
| A router model | Subclass `Router` (`routers/base.py`) in a new file in `routers/`, then list it in `routers/__init__.py`. To control single devices too, write its optional methods, from `devices` on. A separate package can register one through the entry point group `we_ip_changer.routers`. |
| A way to reconnect | Write a function in `reconnect.py`, add it to `METHODS`, and name it with a `choice_<method>` text. |
| A setting | Add one line to `Settings` in `config.py`, and a `setting_<name>` text. An optional `hint_<name>` text explains it in the dialog. The command line, the settings dialog and validation pick it up. |
| A self-check | Write a function in `doctor.py` and add it to `CHECKS`. |
| A language | Add `locales/<language>.json`. |
| A button on the phone | Write a function in `phone.py`, add it to `ACTIONS`, and call it with `press` in `web/phone.html`. |
| A command | Write a function in `cli.py` and add it to `COMMANDS`. |

Every sentence shown to the user is a key in `locales/*.json`. A test fails if a key is missing, unused, or has different placeholders between languages.

## How the parts fit

```
cli.py   gui.py   phone.py   watcher.py      four ways to use it
        \    |      |     /
       service.py                 what the program does
      /     |     \
routers/ reconnect.py publicip.py   the router, the method, the proof
```

`control.py` cuts and restores the internet of devices, through `service.py`. `devices.py` turns a length into a router rule, `household.py` remembers names, protected devices and what is cut, and `gui_devices.py` is the dialog.

The watcher hosts the page for phones (`phone.py`, `web/phone.html`). `network` knows the home network and `vault` protects saved secrets. `config`, `credentials`, `history`, `locks` and `paths` handle files; `pace` handles waiting and cancelling. `updates` replaces the program with a newer release. `privacy` takes the password, public addresses, MAC addresses and names out of everything that is copied, reported or logged, and `problem` makes the report for GitHub.

## Rules that protect the user

- Never send a wrong password twice: the router locks after three.
- Wait and try again only when the address did not change, never after a refused login.
- Never write a log, or copy text for somebody else, that did not go through `privacy`.
- Never repeat a reconnect command whose outcome is unknown (`NoReply`).
- Always log out: the router accepts one admin.
- Never call a change successful unless several sources agree on a different IP.
- Never change or delete a router rule whose name does not start with `weip-`.
- Never change the mode of a Wi-Fi list, and never write one that was not fully understood: the router replaces the whole list at once, and a wrong one locks everybody out.
- Never cut this computer or a protected device without `sure=True`, and never cut everyone else without knowing which device this computer is.
- Never use the router's Wi-Fi access list: a mistake there locks everyone out.
- Never let the page for phones show or ask for the router password, and never answer an address outside the home network.
- Never store or print the PPPoE user name and password that the router reports.

## Releases

Raise `__version__` in `src/we_ip_changer/__init__.py`, describe the version in `CHANGELOG.md`, and push a tag such as `v0.5.0`. GitHub runs the tests and then publishes `we-ip-changer.zip` and `SHA256SUMS.txt`. Every installed copy offers that release, so a tag is final: fix a mistake with a new version.

## Tests

```powershell
python -m pip install -e ".[dev]"
python -m pytest
```

The tests run against `tests/fake_router.py`, a local HTTPS server that follows the real router's rules. They never touch a real router or the internet. They need OpenSSL, which comes with Git for Windows.
