# Changelog

## 0.18.1

Tested against a fake router. The clock of a real HG630 V2 was read before: it has no summer time.

- **Daily hours stay the same when the clocks change.** The router keeps them on its own clock, so 22:00 would have become 23:00 all summer. The program now remembers what was meant and writes them again, when it is open or by the watcher in the background, and back again in autumn. The Android app 0.13.1 does the same, and whoever is first is enough.
- Hours that the router cannot keep on its clock, such as 22:00 to 00:30 in summer, stay as they are, and the details of the device say so. New ones are refused with the reason, and “Periods, repeats” takes them.
- A clock that is wrong by some minutes or by many hours changes nothing.

## 0.18.0

Tested against a fake router and on Android in an emulator. The clock of a real HG630 V2 was read: it has no summer time, and the program allows for that.

- **Prayer times:** cut the internet around the prayers by itself, for devices, whole persons, everyone but you, or really everyone. The times are worked out on the computer, so nothing is asked on the internet. Cairo at first, with all 27 governorates, any other place by its coordinates, five ways of calculation, both ways for asr, and up to 30 minutes for each prayer to follow the mosque nearby. All 11,154 times that were compared with a public service differ by a minute at most.
- **Each prayer by itself:** so many minutes before the adhan, at it or after it, and back after so many minutes in all or so many after the adhan. Each device or person can have a plan of its own. Friday has its own cut instead of dhuhr, and taraweeh, qiyam, duha or any other can be added, also with a last day. Four usual ways need one press.
- **Like an alarm clock:** skip only the next one, only today, some days, or turn it off, and take each of these back. A cut that is on can be ended at once or made 10 minutes longer. Ending it skips this prayer only.
- **Late is fine:** when the computer was off at the beginning, it cuts for what is left. The router ends every cut by itself, also with the computer off.
- **A notice before each cut,** 2, 5 or 10 minutes earlier or never, with a button that skips it.
- **The same plans on the phone:** with the Android app 0.13.0 the two exchange them by themselves whenever both are on the Wi-Fi, after one yes on the phone. The computer gives the app a key that opens nothing but these plans, and that ends with a new pairing code.
- When the clocks go forward or back, a cut with a length still ends when it should.
- Several cuts that begin together need one login and as few rules on the router as possible.

## 0.17.0

A real HG630 V2 was only read, to make sure that it has no counter for a single device and to measure idle ones. Everything else was tested against a fake router only.

- **Devices that share a cable are no longer called quiet by mistake.** Activity is judged over a little more than a minute and not over the last seconds, so a video is not quiet between two of its portions. A device whose internet is cut is not counted among those that may be busy.
- **Access point:** mark a device that only connects others, such as a TP-Link on a cable. It is then not counted, and when one device is left on that cable, the program can say that it is the busy one, with its speed.
- **The last movement is remembered:** when several devices share a connection, each one says when that connection last moved, and that it may have been this device or another one. Nobody is guessed, as before.
- **Hours in the middle of the day:** the router alone refuses them, because it takes one period with internet for each day. Daily hours now explain this and offer to save them as a daily period, which this computer begins.
- **The same plans on the phone:** the Android app 0.12.0 can begin cuts too. The page for phones moves the plans in both directions, always after a yes. Whoever is first makes the cut, and the other one finds the device cut and does nothing. Random times are the same on both, and a plan that was stopped does not come back from an older copy.

## 0.16.0

The limit between quiet and busy was measured on a real HG630 V2, which was not changed. Everything else was tested against a fake router only.

- **The list refreshes by itself** every 15 seconds while it is open, so whoever joins, leaves or begins to use the internet shows without a button. A switch above the list turns it off, and the settings have 10, 15 or 30 seconds. It stops when the list is closed, while a question is open and during any action, and a button that you press always comes first. The router takes one login at a time, so each look logs in for about 3 seconds and out again. A password that the router refuses is not tried again.
- **Light use counts:** a device is busy from about 3.5 kB in a second, and no longer from 8. What this computer moved itself is taken off more exactly, so a phone with a small video is seen while the computer downloads.
- **Shared activity:** when several devices share a busy connection, each one says so, for example "shared activity on the Wi-Fi". Nobody is guessed, as before.
- **Last activity in words:** "active 5 minutes ago" or "online for 2 hours and a half".
- **Cut now or later:** in 5 minutes, 15 minutes, an hour or any other time.
- **Longer cuts,** up to 30 days for a device or a person. The router can only count six days, so the program, its watcher or the Android app has to be opened once in the last six days of the cut. The question before the cut says so. Then the router ends it by itself.
- **Several periods in a day** for a device or a person, up to six, on every day or on days that you choose, also in the middle of the day.
- **Repeated cuts:** so many times in an hour or a day, regular or at random times, each for as long as you choose and with at least five minutes between them, for this round only or until you stop them. This computer and protected devices cannot have them.
- Cuts for later, periods and repeats are started by the watcher, so **the computer must be on** when they begin. Each one is given to the router with its end, so the internet comes back on time even when the computer is turned off in the middle. One list shows all of them, each with a button that stops it at once.
- **Three themes:** dark blue as before, calm charcoal and dark green. The colours that say something are the same in all of them.
- **No stop after hundreds of dialogs:** with Python 3.10 to 3.13 every dialog left its icon in memory, and Windows would have stopped the program after about 370 of them. The icon is now loaded once.
- Update the Android app to 0.11.0. An older one shows a long cut correctly, but cannot tell the router its end.

## 0.15.0

Tested against a fake router only.

- **This computer (you):** a strip above the list of devices shows the name, the connection, and the IP and MAC address of the computer that you sit at, each with a button to copy it. Nothing has to be chosen first.
- The MAC address is the one that the router lists for the address in use. While the router does not list it, the strip shows the IP address alone and says so. It never shows the MAC of another network card.
- **Your own card is easy to find:** this computer, and everything that belongs to the same person, is magenta with a yellow sign that nothing else has. Before, a person with this computer was almost as blue as any other person. It keeps this colour when it is cut, and is the first in the list as before.
- With large text, the state of a person with several devices is no longer cut off while other columns have room.
- Closing the list of devices during work can no longer hold that work up.
- Update the Android app to 0.10.0 for the same there.

## 0.14.0

What the router accepts as a name was tried on one device of a real HG630 V2, which got its old name back. The new version itself was tested against a fake router. After the release its owner tried it with a real phone on that router, and names travelled in both directions.

- **Names travel by themselves:** the name that you give a device is kept on the router, so this program and the Android app (0.9.0 or later) show the same names, in both directions and without the QR code. Both read them when the list of devices is opened or refreshed. Nothing runs in the background, and the other one may be off.
- The router takes only letters from A to Z, digits and hyphens, at most 64, and no name twice. So on its own page a name has an ending such as `-weip1`, and an Arabic name is a code of letters and digits. An Arabic name can have 35 letters. A longer one stays on this computer, and the program says so.
- While a device is in a cut or has daily hours, its new name waits, because the router keeps both in one place. What the program sent is read back, and a device says where its name is.
- **Protection** stays on each device separately, and a name from the router never ends it. The page for phones still moves it to the app.
- When both programs already had different names for a device, the first one to be opened after the update decides.
- Update the Android app to 0.9.0 for the same there.

## 0.13.0

The router's log was read from a real HG630 V2, which was not changed. Everything else was tested against a fake router.

- **How long ago, in the list:** a new column says when a device was last busy, how long it has been online or how long it has been off, such as `5m`, `2h` or `3d`. Seconds, minutes, hours, days and months each have a colour and a picture.
- **Device report:** when a device joined and left the router's Wi-Fi, for how long, the total of each of the last seven days, and what its connection carried. A double click opens it too. It comes from the log that the router keeps by itself, which is only read when you open the list. Nothing runs in the background.
- What the log does not have is said and not guessed: it only knows the router's own Wi-Fi and its last 200 lines. A time without a log is **nobody saw**, and a device on a cable or a second access point only has the times when the list was open. What was read is kept for 31 days in `data/presence.json` on this computer.
- Speeds, sizes, times and the signal have the same short English units in both languages, and the minus of `-37 dBm` is in front.
- Two devices that you have both named or protected are no longer said to be perhaps the same one. Phones of one model have the same name on the router.
- Update the Android app to 0.8.0 for the same there.

## 0.12.0

The new counters were read from a real HG630 V2, which was not changed. Everything else was tested against a fake router.

- **Who uses the internet now:** the list says **busy now** or **online, quiet** about ten seconds after it opens. The router has no counter for a single device, only one for all of the Wi-Fi and one for each cable port. So a device is only called busy or quiet where that follows: everybody on a quiet connection is quiet, and on a busy one it must be the only device left after what this computer moved itself. Otherwise the program says how many devices share the connection, and does not guess.
- **Usage:** what each connection carried now, in the last minutes and in the last hours. The numbers go back to the times that you opened the list during the last day, and are kept in `data/traffic.json` on this computer.
- A chosen device shows the strength of its signal on the router's own Wi-Fi, and when it was last seen busy and online.
- **Colours and pictures:** the card of a person is a clear blue, and small pictures show Wi-Fi, cable, a person with several devices and who is busy.
- Update the Android app to 0.7.0 for the same there.

## 0.11.1

- Protected devices are green in the list. They had the same light blue as your own device.
- 0.11.0 was tried on a real HG630 V2, and its owner confirms that it works. The guest Wi-Fi has not been turned on there yet, because its protection is still WEP.

## 0.11.0

Tested against a fake router only. On a real HG630 V2 the settings were read, and nothing was changed.

- **Daily hours:** no internet for a device, or for all devices of a person, from 22:00 to 06:00 for example, on every day or on chosen ones. The router keeps them by itself with the computer off. A cut goes first and the hours go on after it; **Restore** ends the cut and leaves the hours. The router takes one period with internet for each day, so hours in the middle of a day are refused with the reason.
- **Safe DNS** for the whole home: Cloudflare for Families, AdGuard Family or OpenDNS FamilyShield. The new server is asked a question first, the old setting is kept to go back to, and the result is read back. The WE line and its login are not touched.
- **Guest Wi-Fi:** turn the router's second network on and off. It is not turned on without a password or with WEP, and its name and password never change here.
- **Colours** in the list of devices that are easier to read, with every state in words as well, and with where each device comes in: Wi-Fi or cable.
- Update the Android app to 0.6.0 as well. Older versions take a rule with daily hours for one made on the router's page, and leave it alone.
- Confirmed on a real phone since 0.10.0: moving names, protected devices and who has several devices to the app.

## 0.10.1

Tested against a fake router only.

- After an update the program opened again as it should, but the old window also showed an error, `TclError('invalid command name ".!frame.!text"')`. The update itself was complete. **It appears one last time while updating to this version,** because the old version is still the one that closes; press OK.
- Closing the program while it asks something, or closing a dialog while a button is held or the list of devices waits, no longer causes an error of the same kind.

## 0.10.0

Tested against a fake router and in Android's emulator only.

- **Move names and protection to the app:** a new button on the page of **Control from a phone**, on Android. It opens the app (0.5.0 or later), which shows what will change and saves after a yes. The app gets your names, who has several devices, and the protected devices with this computer among them. It only adds, and nothing changes on the router. The list goes from the page straight to the app on the same phone, not through the internet.

## 0.9.1

Tested against a fake router only.

- An address or a name that was copied from an Arabic chat or page works although it carries signs that nobody sees. In a name they made a second person out of the same one. This concerns the command line; the window already removed them when pasting. `we-ip cut` also takes a MAC address in any spelling.
- **Devices (new: 1)** no longer stays on the button when the list has nothing new to show: after the router has forgotten the new device, or when the new one is this computer with another address. A device that left before you saw the notice is announced again when it returns.
- The notice about a new device says when it may be one that you know with a new address, because the router gives both the same name. Nothing is linked or cut by itself.

## 0.9.0

Tested against a fake router only, apart from looking at a real one without changing it.

- **Private by default:** copied steps, the copied history and the watcher's log no longer contain the password, the public IP, MAC addresses, names of devices or your Windows user name. Logs from older versions are cleaned too. The same address keeps the same number, such as `[IP-1]`, so a change can still be followed.
- **Report a problem** prepares an issue on GitHub with the cleaned steps. The program sends nothing itself.
- **The address did not change** is now a clear result of its own. The next attempt waits 30 seconds, then 1 minute, then 3 minutes, with a countdown and **Stop**, and the router is logged out meanwhile. There are 4 attempts instead of 3. A refused password is still never tried again. The setting `attempt_pause` is gone.
- A line that stays down after an attempt gets one connect command before the program gives up.
- **Quick check** says in one sentence what is wrong, also before a router is linked. New command: `we-ip check`.
- Restarting the router, clearing the history and cutting the whole home need a long press, after a question that says what stops and when it returns. A restart waits until the router answers again.
- If the router is not at its usual address, linking offers the one that the network names, and waits for your yes.
- **History:** the number of attempts and the result of each, a choice of period, saving as CSV, and a setting for how many days to keep.
- **New devices** are named until you press **I know them**. Nothing is cut by itself.
- The guide has a checklist for a safer router, answers about public and local addresses, PPPoE, DHCP and CGNAT, and what we found about CVE-2020-37220.
- Not built: a speed limit for each device. The pages for it do not exist on the firmware `C105B025`.
- Confirmed on a real router since 0.8.0: **Cut everyone else** from the Android app.

## 0.8.0

- **Open Wi-Fi to all**, for a router that lets in only the devices on its list: a guest joins with the password, shows up in the list, and **Allow on Wi-Fi** adds them. **Listed devices only** goes back. Both ask first.
- Choose how long it stays open. The router has no timer for this, so the program or the watcher ends it while the computer is on, or as soon as the program is next opened.
- It never goes back while this computer or a protected device is on the router's Wi-Fi without being on the list. Everyone else who would lose the Wi-Fi is named first.
- The list is kept on this computer before a change, read back after it, and restored if the router lost it. As long as the Wi-Fi is open, both windows say so.
- The third mode of the router, which keeps certain devices out, is shown and never changed.
- Tried on a real router after the release: opened, and back to the listed devices.

## 0.7.2

- Fixed: when the phone app cut this computer, the watcher took it for a broken line and kept reconnecting it. It now asks the router first.
- **Cut everyone and me** warns when it ends the time of guests, as **Cut everyone else** does.

## 0.7.1

Tried on a real HG630 V2: cutting everyone else, and a guest, both ended by the router itself.

- Fixed: **Cut everyone and me** did not last. It disconnected the line, and a router that is set to "always online" dialled again within a minute while the program still showed a cut. It is now a time rule for every device that the router knows, this computer included. The router ends it on time by itself, even while the computer is off.
- Fixed: the watcher could take a cut of this computer alone for a broken line and reconnect it.
- `devices --json` has `all_cut` in place of `line`.

## 0.7.0

Cutting a device behind a second access point on a `LAN` port has now worked on a real HG630 V2. What is new here was tested against a fake router only.

- **One card for each person** with all devices and links, and how the person is connected now. **Same device** is now **Same person**, and also takes a typed MAC address.
- A cut of somebody with several devices asks: all of them, or only one? All of them includes those that are away.
- **Guest for a while**: internet until a time that you choose. The router ends it by itself.
- **Add a device** by its MAC or IP address, even before it has joined, and **Remove** it from the list.
- **Allow on Wi-Fi** and **Keep off Wi-Fi** change the router's own allow list (WLAN Access), if that is in use. Its mode is never changed, this computer and protected devices are never taken off, the old list is kept in `wifi-lists.json`, and it is put back when the router does something else.
- **No name** shows the devices that you have not named yet.
- Renaming a device renames everything of that person. **Unlink** parts one device.

## 0.6.1

- The list of devices starts with those that are online and those that are cut. **All** and **Cut** show the rest, and the choice is remembered (`devices_shown`).
- **Same device** links two rows without typing a name, and **Unlink** parts them.
- The hint that two rows may be one device also compares what the devices call themselves. Two that are online at the same time are never taken for one.
- The question before a cut of everyone else says how many devices it is for, with those that the list hides.
- The devices dialog is as large as the maximised window.
- Several Wi-Fi networks are told apart by their number, and an unknown kind of connection is no longer called Wi-Fi.

## 0.6.0

Tried once on a real HG630 V2: a timed cut of one Wi-Fi device, which ended by itself with the program closed. Devices on a cable, "everyone else" and the whole line were tested against a fake router only.

- **Devices**: a list of everything at home with IP and MAC address, your own names, copying, and a mark on this computer and on random MAC addresses.
- Cut the internet of one device, for a time or until you restore it. The router ends a timed cut by itself, even while the computer is off. Wi-Fi stays connected.
- Cut everyone except this computer and the protected devices, or the line of the whole home.
- Rows with the same name are one device: cut, restored and protected together. The list shows whether a device comes in by Wi-Fi or through a cable port, and points out rows that look alike.
- The window opens at full size (`full_window` turns that off).
- Protected devices and this computer need two more confirmations.
- The watcher does not repair a line that you cut, brings it back on time, and deletes ended rules from the router.
- **Check the router** reads how the router answers without changing anything. Its report contains no address, name or password.
- New commands: `devices`, `cut`, `restore` and `router-report`.
- Fixed: a word could move to the wrong end of a long Arabic line.

## 0.5.1

- The questions before an action have buttons in colours: green goes on, red restarts the router or deletes, and Cancel is what Enter and Escape mean.
- `ask_change` turns off the question before a change of the IP in the window.
- **History** opens in a window of its own with every event, and can be copied or cleared. The steps on the screen can be copied from there too, to send them when something goes wrong.
- The settings show the version and the link to GitHub, to open or to copy.
- Text can be as small as 50%.
- Fixed: closing the phone dialog right after copying could show an error message.

## 0.5.0

- Updates from inside the program: a button in the window, or `we-ip update`. It downloads the newest release, checks its SHA-256 sum, tries it, and only then replaces the program's files. The saved password, the settings and the history are not touched, and the replaced files stay in `previous-version`.
- A copy made with git moves forward to the release instead, and only when none of its files were changed.
- Once a day the window looks for a new version and marks the button. `we-ip config update_check off` turns that off.
- Releases on GitHub now have a file to download.

## 0.4.2

- Fixed: **Stop** pressed during the first check of the IP still interrupted the internet once.

## 0.4.1

- Phone dialog: buttons to copy the link and the code, a QR code for the phone's camera, and both texts can be selected.
- Text size from the keyboard and the mouse: `Ctrl` with `+`, `-`, `0` or the wheel, also on the number pad and with an Arabic keyboard.
- The window tells apart whether the watcher is running now and whether it starts by itself with Windows.

## 0.4.0

- Tried for the first time on a real Huawei HG630 V2 and WE line: the IP changed at the first attempt, in 28 seconds, without a reboot.
- Bigger text everywhere, with A+ and A- buttons and a `text_size` setting.
- Copy and paste work with an Arabic keyboard too. Every field has a right-click menu, and the password has a Paste button. Spaces at the ends, line breaks and invisible characters are left out of what is pasted.
- An icon for the program, on the desktop and in the Start menu: a button in the window, or `we-ip shortcut on`.
- The window shows that the router is linked and the password is saved.
- The window explains what the watcher does with your settings, and which options interrupt the internet.
- `status` and **Check** show the active connection first and only count the inactive ones. `we-ip status --all` lists them all.
- Fixed: an Arabic log line got mixed up when the pointer was over it, and the full stop of a long text was on the wrong side.
- Fixed: the window could open partly below the screen.

## 0.3.0

- Control from a phone: a page on the home network, protected by a code. Off by default.
- The command line and the watcher also run on Linux. The password is encrypted on Windows only; elsewhere it is in a file that only its owner can read.
- The router's address is found automatically.
- The window lets you choose the router model when more than one is installed.

- Window: one highlighted next step, unusable buttons look unusable, nothing is cut off in a small window, and the newest log line always stays visible.
- Settings are split into pages, and a mistake opens the page it is on.
- The password can be shown while typing it.
- Dark title bar and an icon.

## 0.2.0

- Window in Arabic and English.
- Watcher that restores the internet, records IP changes and can change the IP on a schedule.
- Start with Windows.
- Settings, history and self-check commands.
- Second reconnect method, `redial` (experimental).

## 0.1.0

- Command line: `setup`, `status`, `change-ip`, `reboot`.
