# WE IP Changer for Android

[العربية](README.md)

Changes the public IP of a WE (Telecom Egypt) line from a phone on the home Wi-Fi, **with the computer switched off**. It talks to the router (Huawei HG630 V2) directly, asks it to dial its PPPoE connection again without a restart, and then checks with outside services that the IP really changed. It also shows the devices at home and can cut the internet of any of them.

The Windows program is on the [main branch](https://github.com/wewe00220033/we-ip-changer).

<img src="docs/en-1-start.png" width="24%" alt="Start"> <img src="docs/en-2-link.png" width="24%" alt="Link router"> <img src="docs/en-4-changing.png" width="24%" alt="Changing"> <img src="docs/en-5-changed.png" width="24%" alt="Changed">

The pictures come from the app's tests, and the addresses in them are examples.

**No Telnet, no ads, no account, and the router password never leaves your home.**

📖 **Full guide, in Arabic:** [what it can and cannot do, step by step, problems and emergencies](https://github.com/wewe00220033/we-ip-changer/blob/main/docs/GUIDE.md).

## Install

1. On the phone, open the [releases page](https://github.com/wewe00220033/we-ip-changer/releases) and download `we-ip-changer.apk`. It needs Android 8 or later.
2. Open the file. Android asks you to allow installing from the browser, because the app is not from a store.
   - **If Google Play Protect says something:** that is normal for every APK from outside the store, and no code can take it away. Tap **Scan app**, or **More details** and then **Install anyway**.
   - Only make sure that it comes from this releases page. All of the code is open, and each permission is explained under [Security](#security).
3. Connect the phone to your home Wi-Fi.
4. Tap **Link router** and type or paste the password from the router's sticker.
5. Tap **Change IP**. The internet drops for a moment for the whole home.

From 0.1.1 on, releases are signed with a permanent key and install over the older copy. If you have 0.1.0, remove it first and link the router again, because it had a temporary key.

**Updates:** from 0.1.2 on, the app looks for a new version once a day when you open it and shows a button at the top. Tap it and agree in Android's window; the password stays saved. To look yourself: **Settings**, then **Check for updates**. The first time, Android asks you to let this app install. Only from 0.1.1 to 0.1.2, download the APK yourself and install it over the old one.

## What it does

- Success means that at least two outside services agree on a new IP. If WE gives the same one again, the app says that the address did not change and tries again after 30 seconds, 1 minute and 3 minutes, with a countdown that **Stop** ends.
- **Quick check** says in one sentence where the problem is: the router, the line, or a cut of your own.
- If the router is not at its usual address, the app offers the one that the Wi-Fi names, and you decide.
- Every connection goes through Wi-Fi. When the internet drops, the phone cannot move to mobile data and mistake its address there for a new one.
- It tells you about CGNAT, and when WE gives the same IP again.
- If you open another app in the middle, it finishes and logs out of the router.
- If you are in another app and allowed notifications, one tells you the result.
- **Quick settings button:** pull down the notifications, edit the buttons and add **Change IP**. A tap opens the app, which asks and then starts the change. To skip the question: **Settings**, then **Ask before changing the IP**.
- **History** has the number of attempts and the result of each, a choice of period, **Save as CSV** (that file has your real addresses) and **Copy without addresses**. **Settings** has how long to keep it.
- **Report a problem** opens a prepared page on GitHub with the last steps, without the password, the public IP, MAC addresses and names of devices. You read it and send it yourself.
- Text size from 50% to 150%, and 1 to 10 attempts for a change (4 unless you choose). The link to the code: **Settings**, then **About and GitHub**.
- **Restart router** is a separate button that asks first. Like cutting the whole home and clearing the history, it needs a long press. The app never restarts the router by itself.

## Devices, and cutting the internet

> **Status:** tested against a pretend router and on Android in an emulator. From a real phone with a real HG630 V2, cutting one device for 5 minutes worked, and so did **Cut everyone else**. Start with one unimportant device, for 5 minutes.

<img src="docs/en-d3-devices.png" width="24%" alt="Devices"> <img src="docs/en-d5-which.png" width="24%" alt="The whole person or one link"> <img src="docs/en-d7-ask.png" width="24%" alt="The question before a cut"> <img src="docs/en-d45-last.png" width="24%" alt="When each device was last here"> <img src="docs/en-d45-last-report.png" width="24%" alt="The report about one device"> <img src="docs/en-e1-later.png" width="24%" alt="A cut that begins later"> <img src="docs/en-e3-two.png" width="24%" alt="Several periods a day"> <img src="docs/en-e3-repeat.png" width="24%" alt="Repeated or random cuts"> <img src="docs/en-g-8-cut.png" width="24%" alt="Prayer times"> <img src="docs/en-g-5-result.png" width="24%" alt="A new plan"> <img src="docs/en-g-9-stop.png" width="24%" alt="Stopping it like an alarm">

Tap **Devices**, and then any device:

- **Cut internet** for one minute to a month (30 days), or until you restore it. The Wi-Fi stays connected, and the router ends the cut on time by itself, even while the phone is off. Open Devices within a week, so that the app can delete the rule from the router. The router cannot count more than six days, so for a longer cut open Devices once in its last six days. The app says so before the cut.
- **The list refreshes by itself** every 15 seconds (10 or 30 in the settings), only while you look at it. It stops when you leave it, while a question is open and during any action. The switch at the top turns it off.
- **A cut that begins later:** **Cut the internet** first asks when it should begin: now, in 5 or 15 minutes, in an hour, or at another time up to 6 days ahead.
- **Periods, repeats:** up to 6 periods a day, by day or by night, on the days that you choose. Or several times in an hour or a day, regularly or at random. Each plan has **Stop it now** beside it.
- **These need the phone to be at home on the Wi-Fi when a cut begins**, also with the screen off. When it is out, it tries again now and then and only cuts what is left. Once a cut has begun, the router ends it by itself. It cannot work from outside, because the router can only be reached from inside the home. Without plans, **nothing runs in the background**.
- **The same plans on the computer:** open **Control from a phone** of the Windows program (0.17.0 or later) in the phone's browser and move them. For the other direction tap **Send the plans to the computer**. Whoever is first makes the cut; the other finds the device cut and does nothing.
- **Prayer times:** a button above the list. The internet stops by itself around the adhan, for a device, a person, everyone but you, or really everyone. The times are worked out on the phone without the internet (Cairo, the other governorates, or any place), and each prayer has its own beginning and end. Skip only the next one, only today, or end a cut in the middle. A notice before each cut has a button that skips it. The phone must be on your home Wi-Fi when a cut begins, and the router ends it. To wake up in time the app uses an Android alarm without a sound, so you may see the sign of an alarm. With the Windows program (0.18.0 or later) the two exchange these plans by themselves after one yes from you.
- **Same person:** when somebody has several devices, or joins sometimes on the router's Wi-Fi and sometimes through a second access point, link them on one card. A cut then asks: everything, or only one link?
- **Guest for a while:** online for as long as you choose, and then the router stops it by itself.
- **Cut everyone else** first shows the names of those who stay online. **Names travel by themselves:** what you type here is kept on the router and shows on the computer, and the other way round (app 0.9.0 and program 0.14.0 or later). **Only protection is kept on each device separately.** To take it from the computer, open the Windows program's page, **Control from a phone**, in the phone's browser and tap **Move devices and plans to the app**. Or protect your computer here by hand.
- **Cut everyone and me** is the same with this phone included. The router ends it on time, and the same button ends it earlier while you are on your home Wi-Fi. It does not touch the line itself.
- **Protection:** this phone and protected devices need two more confirmations.
- **Add a device** by its MAC address without the router's page, and remove it from the list. **No name** shows the devices that you have not recognised yet.
- **Allow on Wi-Fi** is there when WLAN Access on the router's page is set to allow only specific computers. This phone and protected devices stay on it.
- **Open Wi-Fi to all**, at the bottom of the same screen, is for a guest whose address you do not know yet. Everybody who has the password may join. Tap **Allow on Wi-Fi** for the guest, then **Listed devices only** to go back. The app refuses that while this phone or a protected device is on the router's Wi-Fi without being on the list, and names everyone else who would lose the Wi-Fi. The router has no timer for this: the phone only reminds you at the time you chose, perhaps some minutes late, while the Windows program can go back by itself. Tried on a real router: opened, and back.
- **New devices:** an address that was never seen before is named until you tap **I know them**. Nothing is cut by itself, and the app only looks while you open Devices.
- **Daily hours:** no internet every night for a device, or for all devices of a person, such as 22:00 to 06:00, on every day or on days that you choose. The router does this by itself while the phone is off. The hours must pass or touch midnight, because the router takes one period with internet for each day. For hours in the middle of the day, such as 10:00 to 11:00, the app explains this and offers **Save as a period**, which the phone begins.
- **Safe DNS**, at the bottom of the screen, stops adult and harmful sites for the whole home, and goes back to what was there before. Not a complete lock: a browser with Secure DNS, or a VPN, gets around it.
- **Guest Wi-Fi**, at the bottom of the screen: only on and off, and never on without a password or with old protection (WEP).
- **Who uses the internet now?** Ten seconds after the list opens, the app counts again by itself and says **busy now** or **online, quiet**. The router counts for each connection (all of the Wi-Fi, and each cable port), **not for each device**, and the app does not guess: when several devices share a busy connection, it says **shared activity on the Wi-Fi** with their number and picks nobody. **Usage** shows each connection now, in the last minutes and in the last hours, from the times that you opened the list. Tap a device for the strength of its Wi-Fi signal and when it was last seen busy or online.
- **Access point:** when there is one on a cable (such as a TP-Link), open it and tap **Access point**. It is then not counted, and when only one device is left on that cable, the app can say that it is the busy one. With more of them it says that their line moved, and picks nobody.
- **When was it here?** Under each device is when it was last busy, how long it has been online or how long it has been off, such as "active 5 minutes ago", with a colour and a picture for each unit. Tap a device and then **Device report** for when it joined and left, and for how long. This comes from the router's own log, which is only read when you open Devices. The log only has the router's own Wi-Fi and its last 200 lines. What is not known is shown as **nobody saw**.
- **This phone (you):** a card above the list has the name of this phone and the IP and MAC address that the router sees, with a button to copy each. If the router does not list that address, it says so and makes up no MAC.
- **Colours:** the card of a person is all blue, Wi-Fi pink, cable copper, online white, busy now lime. Protected is green, a cut red, daily hours violet, a guest or a new device yellow, and away a quiet grey. This phone is magenta with a yellow sign and always the first, also inside the card of a person. Every label also says it in words. The settings have three themes for the app itself: dark blue, calm charcoal and dark green.
- 0.6.0 was tried on a real phone with a real router and works. The counters of 0.7.0 and the log of 0.8.0 were read from a real router by the computer, and are not confirmed from a real phone yet. A cut that begins later, new in 0.12.0, was tried on a real phone with a real router and works. Everything else that is new in 0.11.0 and 0.12.0, the prayer times of 0.13.0 and the guest Wi-Fi have been **tested against a pretend router only** so far.
- **Random MAC:** a phone that changes its address escapes a cut. The list marks such devices.
- Rules made on the router's own page are never touched. The app's own rules are the same as those of the Windows program, so you can cut here and restore there.

## Security

- Get the app only from the [releases page](https://github.com/wewe00220033/we-ip-changer/releases) here. It is in no store, and has no subscription and no web pages inside.
- The password is encrypted with a key that never leaves Android Keystore. If encrypting fails, nothing is saved.
- The router gets a hash, made the way its own login page makes it, and not the password itself.
- Linking saves the fingerprint of the router's certificate. If another device answers later, nothing is sent to it. Linking itself trusts the device that answers, so do it on your own network.
- A wrong password is tried once, because the router locks after three. A saved password that is refused is deleted.
- The password is never sent to an address outside the home network.
- No ads and no tracking. To learn the public IP it asks ipify, AWS, ifconfig.me and Cloudflare. Once a day it asks GitHub for a new version.
- An update must be signed with the project's permanent key and be newer than your copy, or the app refuses it before Android sees it. Nothing is installed without your agreement.
- **Permissions:** internet and network state, to talk to the router over the Wi-Fi. Notifications, to say how something ended. Installing, for updates that you agree to. Alarms, staying awake for some seconds and starting after a restart, only for the plans that you make. There is no permission for contacts, files, location or the camera.

## Tested on

- The router code: tests against a pretend router that behaves like the HG630 V2.
- The whole app: Android 8 and Android 15 in an emulator, on every change.
- **Real phone with a real router:** with 0.3.0, one device was cut for 5 minutes. **Cut everyone and me** (back by itself after 10 minutes, and earlier with the button) and **Open Wi-Fi to all** with the way back to **Listed devices only** worked on the same router, and later **Cut everyone else** did too. Guests and changes to the Wi-Fi list were tried on a real router from the Windows program, and are not confirmed from a phone yet. Moving names and **Same person** from the computer (0.5.0) worked on a real phone. 0.6.0 worked as well, except for the guest Wi-Fi, which was not turned on. What is new in 0.4 was tested against a pretend router only. Before that, `android-v0.1.1` was tested on a real Android phone with a `Huawei HG630 V2` and the computer switched off: linking with an encrypted saved password, status check (no CGNAT), and changing the public IP succeeded on attempt 1 of 3 in under a minute.

## For developers

Nothing has to be installed: GitHub Actions builds and tests every change on the `android` branch. To do it locally you need JDK 17, Gradle 8.10 and Android SDK 35.

```
gradle :core:test                        # the router code, without Android
gradle :app:assembleRelease              # the APK
gradle :app:connectedReleaseAndroidTest  # on an emulator or a phone
```

- `core/`: everything that is not Android: the router, the checks and the steps of a change.
- `app/`: the screen, the encryption and the Wi-Fi.
- For a release: raise `versionCode` and `versionName`, and push a tag such as `android-v0.1.2`.
- For a permanent signing key: make one with `tools/make_key.py`, put its fingerprint in `.github/signer.sha256`, and add `ANDROID_KEYSTORE_BASE64` and `ANDROID_KEYSTORE_PASSWORD` to the repository's secrets. A release signed with any other key is refused.

[MIT](LICENSE) licence. The rules for choosing the connection are adapted from [huawei-wan-reconnect](licenses/huawei-wan-reconnect-LICENSE.txt).
