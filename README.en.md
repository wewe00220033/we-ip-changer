# WE IP Changer for Android

[العربية](README.md)

Changes the public IP of a WE (Telecom Egypt) line from a phone on the home Wi-Fi, **with the computer switched off**. It talks to the router (Huawei HG630 V2) directly, asks it to dial its PPPoE connection again without a restart, and then checks with outside services that the IP really changed.

The Windows program is on the [main branch](https://github.com/wewe00220033/we-ip-changer).

<img src="docs/en-1-start.png" width="24%" alt="Start"> <img src="docs/en-2-link.png" width="24%" alt="Link router"> <img src="docs/en-4-changing.png" width="24%" alt="Changing"> <img src="docs/en-5-changed.png" width="24%" alt="Changed">

The pictures come from the app's tests, and the addresses in them are examples.

## Install

1. On the phone, open the [releases page](https://github.com/wewe00220033/we-ip-changer/releases) and download `we-ip-changer.apk`. It needs Android 8 or later.
2. Open the file. Android asks you to allow installing from the browser, because the app is not from a store.
3. Connect the phone to your home Wi-Fi.
4. Tap **Link router** and type or paste the password from the router's sticker.
5. Tap **Change IP**. The internet drops for a moment for the whole home.

From 0.1.1 on, releases are signed with a permanent key and install over the older copy. If you have 0.1.0, remove it first and link the router again, because it had a temporary key.

**Updates:** from 0.1.2 on, the app looks for a new version once a day when you open it and shows a button at the top. Tap it and agree in Android's window; the password stays saved. To look yourself: **Settings**, then **Check for updates**. The first time, Android asks you to let this app install. Only from 0.1.1 to 0.1.2, download the APK yourself and install it over the old one.

## What it does

- Up to three attempts. Success means that at least two outside services agree on a new IP.
- Every connection goes through Wi-Fi. When the internet drops, the phone cannot move to mobile data and mistake its address there for a new one.
- It tells you about CGNAT, and when WE gives the same IP again.
- If you open another app in the middle, it finishes and logs out of the router.
- If you are in another app and allowed notifications, one tells you the result.
- **Quick settings button:** pull down the notifications, edit the buttons and add **Change IP**. A tap opens the app, which asks and then starts the change. To skip the question: **Settings**, then **Ask before changing the IP**.
- **Copy IP** is under the address; **Copy** and **Clear history** are in the history. **Copy the steps** is under the last job, to send it when something goes wrong. These copies contain your IP.
- Text size from 50% to 150%, and 1 to 10 attempts for a change (3 unless you choose). The link to the code: **Settings**, then **About and GitHub**.
- **Restart router** is a separate button that asks first. The app never restarts the router by itself.

## Security

- The password is encrypted with a key that never leaves Android Keystore. If encrypting fails, nothing is saved.
- The router gets a hash, made the way its own login page makes it, and not the password itself.
- Linking saves the fingerprint of the router's certificate. If another device answers later, nothing is sent to it. Linking itself trusts the device that answers, so do it on your own network.
- A wrong password is tried once, because the router locks after three. A saved password that is refused is deleted.
- The password is never sent to an address outside the home network.
- No ads and no tracking. To learn the public IP it asks ipify, AWS, ifconfig.me and Cloudflare. Once a day it asks GitHub for a new version.
- An update must be signed with the project's permanent key and be newer than your copy, or the app refuses it before Android sees it. Nothing is installed without your agreement.

## Tested on

- The router code: tests against a pretend router that behaves like the HG630 V2.
- The whole app: Android 8 and Android 15 in an emulator, on every change.
- **Real phone with a real router:** the additions of 0.1.2 have not been tried there yet. `android-v0.1.1` was tested on a real Android phone with a `Huawei HG630 V2` and the computer switched off: linking with an encrypted saved password, status check (no CGNAT), and changing the public IP succeeded on attempt 1 of 3 in under a minute.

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
