# Extending WE IP Changer for Android

Each part has one job, and each kind of addition has one place.

## Current layout

- `core/` — pure Kotlin (no Android APIs), tested with JUnit against `core/src/fake/kotlin/weip/FakeRouter.kt`:
  - `Router.kt` — what every router model can do, and the list `ROUTERS`.
  - `HuaweiHG630.kt` — `Huawei HG630 V2` session (login, logout, connections, `pppReset`, `reboot`, pinned legacy TLS).
  - `Changer.kt` — workflows (`link`, `health`, `status`, `change`, `reboot`), the pauses between attempts, and `Limits`.
  - `Privacy.kt` — takes private values out of text that leaves the phone, and makes the link for a report.
  - `Events.kt` — the history: attempts, periods and CSV.
  - `Updates.kt` — finds and downloads newer releases (`android-v*`) and checks their size and SHA-256.
  - `PublicIp.kt` — consensus lookup from external IP services + WARP detection.
  - `Wan.kt` — selecting the active PPPoE connection and classifying Public / CGNAT / Private.
  - `Messages.kt` — typed `Text` enum mapped to localized strings.
  - `Json.kt`, `Net.kt`, `Pace.kt` — minimal JSON, HTTP interface, cancellable timing.
- `app/` — thin Android shell (Kotlin, no extra runtime dependencies):
  - `MainActivity.kt` — RTL/LTR dark UI, dialogs, paste sanitization, text sizing.
  - `Work.kt` / `WorkService.kt` — background execution + foreground service so pressing Home finishes safely and logs out.
  - `Installer.kt` — accepts an update only with the key in `.github/signer.sha256` and a higher `versionCode`, then hands it to Android's `PackageInstaller`, which asks the user.
  - `ChangeTile.kt` — the quick settings button. It opens the app, because Android may forbid work started behind it.
  - `Notices.kt` — notifications while the app is not on the screen.
  - `Vault.kt` / `Saved.kt` — Android Keystore encryption (no plaintext fallback), settings, history.
  - `WifiNet.kt` — binds every socket to Wi-Fi so drops cannot fall back to mobile data.
  - `Words.kt` + `res/values/strings.xml` + `res/values-ar/strings.xml` — every user-facing string (missing `Text` fails compilation).

## To add something

| To add | Do this |
|---|---|
| A router model | Implement `Router` (`Router.kt`) in a file of its own in `core/`, and add its `RouterModel` to `ROUTERS`. Its `id` is saved with the login, so it must never change. `Changer`, `Vault` and the tests need no change. While there is only one model, `openLink` in `MainActivity.kt` offers the first; with a second one, let the user choose there and pass it to `Work.link`. |
| A sentence | Add a name to `Text`, a line to `Words.kt`, and the words to both `strings.xml` files. |
| A job | Add a function to `Work.kt` that calls `start`. It then runs alone, survives another app being opened, and reports its result. |
| A setting | Add a property to `Settings` (`Saved.kt`) and an entry to `openSettings`. |

## Rules that protect the user

- Never send a wrong password twice: the router locks after three.
- Wait and try again only when the address did not change, never after a refused login.
- Copy or report text only through `cleaner()` in `Screen.kt`.
- Never repeat a reconnect command whose outcome is unknown (`NoReply`).
- Always log out: the router accepts one admin.
- Never call a change successful unless at least two outside sources agree on a different IP.
- Never install an update that is not signed with the permanent key, or without asking.
- Never fall back to plaintext if Android Keystore fails.
- Bind router and IP-check traffic to Wi-Fi only; never send credentials outside the home network.
- Never include real IPs, passwords, or signing keys in code, tests, docs, or screenshots.
- **Target platforms:** Android only in this branch (no Apple/iOS targets).

## Build and tests

GitHub Actions (`.github/workflows/android.yml`) runs every check on push to `android` and publishes `android-v*` releases signed with the permanent key:

```text
gradle :core:test                        # pure Kotlin tests against FakeRouter
gradle :app:assembleRelease              # release APK (permanent key on tags)
gradle :app:connectedReleaseAndroidTest  # Android API 26 and API 35 emulators
```

Releases are rejected by CI if the APK signature does not match `.github/signer.sha256`.
