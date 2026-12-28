# WE IP Changer

[العربية](README.md)

Changes the public IP of a WE (Telecom Egypt) line through a **Huawei HG630 V2** router, without a reboot, and reports success only after confirming that the IP really changed.

![The window](docs/window-en.png)

> **Status:** tried on a real Huawei HG630 V2 and WE line: the IP changed at the first attempt, in 28 seconds, without a reboot. That was one run, and yours may take longer or shorter.

**No Telnet, no ads, no account, and the router password never leaves your home.**

📖 **Full guide, in Arabic:** [what it can and cannot do, step by step, problems, emergencies and a checklist for a safer router](docs/GUIDE.md).

## Start

You need [Python](https://www.python.org/downloads/) 3.10 or newer. There are no other dependencies.

1. Download `we-ip-changer.zip` from the [newest release](https://github.com/wewe00220033/we-ip-changer/releases/latest), unpack it, and double-click `we-ip.pyw`.
2. Choose **Link router** and type the password of the router's web page. If you are not sure of it, don't guess: three mistakes lock the router for a few minutes.
3. Choose **Change IP**. The internet drops briefly for the whole home; Wi-Fi stays up.

- **Icon:** choose **Desktop icon** to get `WE IP Changer` on the desktop and in the Start menu. If you move the project folder, make it again from the new place.
- **Text size:** use **A+** and **A-** at the top, or `Ctrl` with `+`, `-` or the mouse wheel. `Ctrl+0` brings back the normal size.
- **Full size:** the window opens maximised. **Settings** can turn that off.
- **Quick check:** one sentence that says where the problem is: the router, the line, or a cut of your own. It works before the router is linked, too.
- **History:** every run with its number of attempts and the result of each. Choose a period, save it as CSV (that file has your real addresses), or copy it without addresses.
- **Report a problem** opens a prepared page on GitHub with the last steps, without the password, the public IP, MAC addresses and names of devices. You read it and send it yourself.
- **The question before a change** can be turned off in **Settings**, which also show the version and the link to GitHub.
- **With Windows:** turn on **Start the watcher automatically with Windows**.
- **Updates:** press **Check for updates**. If there is a new version, the program asks, installs it and opens again. The password, the settings and the history stay as they are, and the replaced files are kept in `previous-version`. With a version older than 0.5.0, download the new one yourself once and move your `data` folder into it.

## From a phone

<img src="docs/phone-en.jpg" width="240" alt="The page on a phone">

1. In the program, choose **Control from a phone** and turn it on. If Windows asks about the firewall, choose **Allow**.
2. Point the phone's camera at the QR code, or open the address in its browser. Then type the code once.

The phone must be on the same Wi-Fi and the computer must be on. To have the page back after a restart, start the watcher with Windows.

On an Android phone, **Move devices and plans to the app** on the same page gives the [Android app](https://github.com/wewe00220033/we-ip-changer/tree/android) the names of your devices which are protected, and the planned cuts, and the app can send its plans back. The app shows what will change before it saves. Names and protection were tried on a real phone.

**Computer switched off?** There is a [separate Android app](https://github.com/wewe00220033/we-ip-changer/tree/android) that talks to the router directly. Release `android-v0.1.1` was tested on a real Android phone with a `Huawei HG630 V2` and succeeded on the first attempt.

## Devices, and cutting the internet

> **Status:** tried on a real Huawei HG630 V2: a 5-minute cut stopped the internet and it came back by itself on time, once for a device on the router's own Wi-Fi and once for one behind a second access point on a `LAN` port. **Cut everyone else**, **Cut everyone and me**, a guest, and adding to and removing from the Wi-Fi allow list have worked there too. **Cut everyone and me** came back by itself after 10 minutes, and earlier with the button. Start with **Check the router**, then one unimportant device.

![The devices](docs/devices-en.png)

<img src="docs/prayer-en.png" width="520" alt="Prayer times">

**Devices** lists everything at home with its name, IP and MAC address. You can name a device, copy its addresses and protect it.

- **Cutting a device** stops its internet and leaves its Wi-Fi connected. Choose from one minute to a month (30 days), or until you restore it. The router cannot count more than six days, so for a longer cut open the program or the phone app once in its last six days.
- **The list refreshes by itself** every 15 seconds (or 10, or 30), only while it is open. A switch above it turns this off.
- **Cuts for later, periods and repeats (with the computer on, or the phone at home):** begin a cut in 5 minutes, in an hour or at any time, give a device up to six periods in a day, or repeat a cut regularly or at random times. The watcher begins each cut and gives the router its end, so the internet comes back even when the computer is turned off in the middle. Moved to the Android app (0.12.0 or later), they also begin while the computer is off. One list shows all of them and stops them. Repeats are not possible for this computer and protected devices.
- **Prayer times:** the internet stops by itself around the adhan, for a device, a person, everyone but you, or really everyone. The times are worked out on your computer without the internet (Cairo, the other 26 governorates, or any place). Each prayer has its own minutes before the adhan and its own end. Skip only the next one, only today, or end a cut in the middle, just like an alarm clock. With the Android app (0.13.0 or later) both exchange these plans by themselves. [The guide](docs/GUIDE.md#prayer) has the steps, in Arabic.
- **Who brings it back?** A timed cut is a time rule inside the router, so it ends on time even when the computer is off or you are away. The rule repeats every week, so open the program, or let the watcher run, within a week to have it deleted.
- **Cut everyone else** covers the devices known at that moment, except this computer and the protected ones. Devices that join later are not cut, and the program names them.
- **Cut everyone and me** is the same for every device that the router knows, this computer included. The router ends it on time, and the same button ends it earlier, from inside the home and without a reset.
- **Protection:** your own and protected devices need two more confirmations.
- **One card for each person:** somebody may have several devices, or join once on the router's Wi-Fi and once through a second access point on a `LAN` port. Choose one row, press **Same person**, and pick the other or type its MAC address. They share one card, which shows how the person is connected now. A cut then asks: everything, or only one link? Everything includes what is away, so nobody escapes to the other access point.
- **Guest for a while:** online for as long as you choose. After that the router stops the internet by itself, up to a minute late, even while the computer is off. Open the program within a week, so that it can make the cut permanent.
- **Adding and removing:** add a device by its MAC address without the router's page, even before it has ever joined, and cut it in advance. Removing takes it off the list, and it shows as new if it comes back.
- **Allow on Wi-Fi:** when WLAN Access on the router's page is set to allow only specific computers, this puts a device on that list, and **Keep off Wi-Fi** takes it off. This computer and protected devices stay on it. It is about the router's own Wi-Fi, not a second access point.
- **Open Wi-Fi to all:** for a guest whose address you do not know yet. Everybody who has the password may join, for as long as you choose, and the windows keep saying so. Press **Allow on Wi-Fi** for the guest, then **Listed devices only** to go back. The program refuses that while this computer or a protected device is on the router's Wi-Fi without being on the list, and names everyone else who would lose the Wi-Fi. The router has no timer for this, so going back on time needs the program or the watcher to be running; if the computer was off, it happens when the program is next opened. Tried on a real router: opened, and back to the listed devices.
- **A long list?** At first it shows only the devices that are online, and any that are cut. **All**, **Cut** and **No name** above the list show the others, and the choice is remembered. **No name** has the devices that you have not recognised yet.
- **New devices:** an address that was never seen before is named until you press **I know them**. Nothing is cut by itself.
- **Daily hours:** no internet for a device, or for all devices of a person, every night, such as 22:00 to 06:00, on every day or on days that you choose. The router does this by itself while the computer is off. It takes one period with internet for each day, so the hours without it must pass or touch midnight. For hours in the middle of the day the program explains this and offers to save them as a daily period.
- **Safe DNS:** stops adult and harmful sites for the whole home, with Cloudflare, AdGuard or OpenDNS, and goes back to what was there before. Not a complete lock: a browser with Secure DNS, or a VPN, gets around it.
- **Guest Wi-Fi:** only on and off. Without a password, or with old protection (WEP), the program refuses to turn it on and says how to set it on the router's page.
- **Who uses the internet now?** Ten seconds after the list opens, the program counts again by itself and says **busy now** or **online, quiet**. The router counts for each connection (all of the Wi-Fi, and each `LAN` port), **not for each device**, and the program does not guess: when several devices share a busy connection, it says **shared activity on the Wi-Fi** and picks nobody. Mark an access point as **Access point**, so that it is not counted. **Usage** shows each connection now, in the last minutes and in the last hours, from the times that you opened the list. Choose a device for the strength of its Wi-Fi signal and when it was last seen busy or online.
- **When was it here?** Beside each device is when it was last busy, how long it has been online or how long it has been off, such as "active 5 minutes ago", with a colour and a picture for each unit. **Device report** shows when it joined and left, and for how long. This comes from the router's own log, which is only read when you open the list, so nothing runs in the background. The log only has the router's own Wi-Fi and its last 200 lines. What is not known is shown as **nobody saw**.
- **This computer (you):** a strip above the list has the name, IP and MAC address of the computer that you sit at, with a button to copy each. If the router does not list that address, it says so and makes up no MAC.
- **Colours and pictures:** the card of a person is blue, Wi-Fi has pink waves, cable a copper plug, and busy now lime bars. A cut is soft red, daily hours are violet, protected devices are green, guests and new ones amber. Your own is magenta with a yellow sign and always the first, also inside the card of a person. Each state is also written in words. The settings have three themes for the program itself: dark blue, calm charcoal and dark green.
- 0.11.0 was tried on a real HG630 V2 and works, and the counters of 0.12.0 and the log of 0.13.0 were read from the same router. The names of 0.14.0 travelled between the computer and a real phone through the same router, in both directions. A cut that begins later, from the phone with Android 0.12.0, was tried on a real phone with a real router and works. Everything else that is new in 0.16.0 and 0.17.0, the prayer times of 0.18.0 and the guest Wi-Fi have been **tested against a fake router only** so far.
- **Random MAC:** a phone can change its address and escape a cut. The list marks such devices.
- The router allows a cut device one minute a day, at 4 am. Rules made on the router's own page are never touched.

## Other systems

The commands, the watcher and the phone page also run on Linux: `python3 we-ip.pyw setup`. The window needs `tkinter`. The password is not encrypted there; it is kept in a file that only your account can read. Starting with the system works on Windows only. On Android, use the phone page or the app above; running the program itself inside Termux has not been tried.

## The watcher

- Checks the internet every two minutes. After three failures in a row it reconnects, and it waits 10 minutes between attempts. It leaves a working connection alone.
- Records every change of the public IP.
- Leaves the line alone while this computer's internet is cut on purpose, and deletes ended cuts from the router.
- Changes the IP on a schedule or when it starts, if you turn that on in the settings. The internet then drops briefly. Both are off by default.

## Commands

| Command | What it does |
|---|---|
| `we-ip setup` | save the router password, encrypted |
| `we-ip check` | a quick check in one sentence, without a login |
| `we-ip status` | show the active connection, the IP and whether you are behind CGNAT; `--all` adds the inactive connections |
| `we-ip change-ip` | change the IP |
| `we-ip doctor` | check that everything is in order |
| `we-ip autostart on` | start the watcher with Windows |
| `we-ip shortcut on` | put the program's icon on the desktop and in the Start menu |
| `we-ip phone on` | allow control from a phone, and show the address and code |
| `we-ip watch` | run the watcher now |
| `we-ip config` | show or change settings |
| `we-ip history` | show past IP changes; `--days 7` for a period, `--csv file.csv` to save them |
| `we-ip devices` | list the devices at home and what is cut |
| `we-ip cut <device> 2h` | cut a device; `others` or `all` instead of a device, `open` instead of a length |
| `we-ip restore <device>` | restore the internet |
| `we-ip router-report` | show how the router answers, changing nothing |
| `we-ip reboot` | restart the router |
| `we-ip update` | install the newest version. Add `--check` to only be told about it |

From the project folder, type `.\we-ip.bat` instead of `we-ip`, or run `pip install .` to have the command everywhere.

`change-ip` exits with `0` when the IP changed, `3` when it stayed the same and `1` on an error, so it can serve as a JDownloader reconnect script: `we-ip.bat change-ip --yes`.

## If the IP does not change

WE may hand back the same IP. The program says that the address did not change and tries again after 30 seconds, 1 minute and 3 minutes; you can stop it. If it stays the same, try later, or use the second method, which stays offline longer. It is still experimental:

```powershell
.\we-ip.bat config method redial
.\we-ip.bat config offline_seconds 30
```

## Security

- Get the program only from the [releases page](https://github.com/wewe00220033/we-ip-changer/releases) here. It is in no store, and has no ads, no subscription and no web pages inside the app.
- On Windows the password is encrypted with DPAPI and can only be read by your Windows account. If encryption fails, it is not saved at all.
- The router receives a hash, as its own web page sends, never the password. It is only ever sent to an address on your home network.
- The router's certificate is remembered during setup. If another device answers in its place, nothing is sent.
- A saved password that the router rejects is deleted at once, so it cannot lock you out.
- The phone page is off by default, answers the home network only, and locks for a minute after five wrong codes. It never shows or asks for the router password. It is plain HTTP, so use it on a network you trust.
- To learn your public IP, the program asks four public services such as `ipify`. You can change them in the settings. Once a day it asks GitHub for a new version, which the settings can turn off. Nothing else leaves your computer.
- An update comes only from this project's page on GitHub, its SHA-256 sum must match, and it must run on your computer before any file is replaced. That catches a damaged file, but it is not a signature: it is as safe as the project's GitHub account.

## Known limits

- Only the `Huawei HG630 V2` is supported so far. [Adding a model](CONTRIBUTING.md) takes one file.
- The router accepts one admin at a time, so close its web page while using the program.

## Credits and license

[MIT](LICENSE). Parts are adapted from [huawei-wan-reconnect](https://github.com/back1ply/huawei-wan-reconnect) and [we-quota-monitor](https://github.com/asstt765/we-quota-monitor), both MIT; their licenses are in `licenses`. This is an independent project, not affiliated with WE or Huawei.
