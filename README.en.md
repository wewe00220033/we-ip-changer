# WE IP Changer

[العربية](README.md)

Changes the public IP of a WE (Telecom Egypt) line through a **Huawei HG630 V2** router, without a reboot, and reports success only after confirming that the IP really changed.

![The window](docs/window-en.png)

> **Status:** fully tested against a simulated router. Logging in and changing the IP on a real line have not been tested yet.

## Start

You need [Python](https://www.python.org/downloads/) 3.10 or newer. There are no other dependencies.

1. Download the project and double-click `we-ip.pyw`.
2. Choose **Link router** and type the password of the router's web page. If you are not sure of it, don't guess: three mistakes lock the router for a few minutes.
3. Choose **Change IP**. The internet drops briefly for the whole home; Wi-Fi stays up.

To have it run by itself, tick **Start the watcher with Windows**.

## From a phone

<img src="docs/phone-en.jpg" width="240" alt="The page on a phone">

1. In the program, choose **Control from a phone** and turn it on. If Windows asks about the firewall, choose **Allow**.
2. Open the address it shows in the phone's browser and type the code once.

The phone must be on the same Wi-Fi and the computer must be on. To have the page back after a restart, start the watcher with Windows.

## Other systems

The commands, the watcher and the phone page also run on Linux and macOS: `python3 we-ip.pyw setup`. The window needs `tkinter`, and is not verified on macOS. The password is not encrypted there; it is kept in a file that only your account can read. Starting with the system works on Windows only. It may run on Android inside Termux, but that has not been tried.

## The watcher

- Tries to bring the internet back when it goes down.
- Records every change of the public IP.
- Changes the IP on a schedule, if you set `rotate_minutes`. This is off by default.

## Commands

| Command | What it does |
|---|---|
| `we-ip setup` | save the router password, encrypted |
| `we-ip status` | show the connection, the IP and whether you are behind CGNAT |
| `we-ip change-ip` | change the IP |
| `we-ip doctor` | check that everything is in order |
| `we-ip autostart on` | start the watcher with Windows |
| `we-ip phone on` | allow control from a phone, and show the address and code |
| `we-ip watch` | run the watcher now |
| `we-ip config` | show or change settings |
| `we-ip history` | show past IP changes |
| `we-ip reboot` | restart the router |

From the project folder, type `.\we-ip.bat` instead of `we-ip`, or run `pip install .` to have the command everywhere.

`change-ip` exits with `0` when the IP changed, `3` when it stayed the same and `1` on an error, so it can serve as a JDownloader reconnect script: `we-ip.bat change-ip --yes`.

## If the IP does not change

WE may hand back the same IP. Wait a few minutes and try again, or use the second method, which stays offline longer. It is still experimental:

```powershell
.\we-ip.bat config method redial
.\we-ip.bat config offline_seconds 30
```

## Security

- On Windows the password is encrypted with DPAPI and can only be read by your Windows account. If encryption fails, it is not saved at all.
- The router receives a hash, as its own web page sends, never the password. It is only ever sent to an address on your home network.
- The router's certificate is remembered during setup. If another device answers in its place, nothing is sent.
- A saved password that the router rejects is deleted at once, so it cannot lock you out.
- The phone page is off by default, answers the home network only, and locks for a minute after five wrong codes. It never shows or asks for the router password. It is plain HTTP, so use it on a network you trust.
- To learn your public IP, the program asks four public services such as `ipify`. You can change them in the settings. Nothing else leaves your computer.

## Known limits

- Only the `Huawei HG630 V2` is supported so far. [Adding a model](CONTRIBUTING.md) takes one file.
- The router accepts one admin at a time, so close its web page while using the program.

## Credits and license

[MIT](LICENSE). Parts are adapted from [huawei-wan-reconnect](https://github.com/back1ply/huawei-wan-reconnect) and [we-quota-monitor](https://github.com/asstt765/we-quota-monitor), both MIT; their licenses are in `licenses`. This is an independent project, not affiliated with WE or Huawei.
