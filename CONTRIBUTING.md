# Extending WE IP Changer for Android

Each part has one job, and each kind of addition has one place.

## Current layout

- `core/` — pure Kotlin (no Android APIs), tested with JUnit against `core/src/fake/kotlin/weip/FakeRouter.kt`:
  - `HuaweiHG630.kt` — `Huawei HG630 V2` session (login, logout, connections, `pppReset`, `reboot`, pinned legacy TLS).
  - `Changer.kt` — workflows (`link`, `status`, `change`, `reboot`) and `Limits`.
  - `PublicIp.kt` — consensus lookup from external IP services + WARP detection.
  - `Wan.kt` — selecting the active PPPoE connection and classifying Public / CGNAT / Private.
  - `Messages.kt` — typed `Text` enum mapped to localized strings.
  - `Json.kt`, `Net.kt`, `Pace.kt` — minimal JSON, HTTP interface, cancellable timing.
- `app/` — thin Android shell (Kotlin, no extra runtime dependencies):
  - `MainActivity.kt` — RTL/LTR dark UI, dialogs, paste sanitization, text sizing.
  - `Work.kt` / `WorkService.kt` — background execution + foreground service so pressing Home finishes safely and logs out.
  - `Vault.kt` / `Saved.kt` — Android Keystore encryption (no plaintext fallback), settings, history.
  - `WifiNet.kt` — binds every socket to Wi-Fi so drops cannot fall back to mobile data.
  - `Words.kt` + `res/values/strings.xml` + `res/values-ar/strings.xml` — every user-facing string (missing `Text` fails compilation).

## Planned extension points

- **Router models (`Router` interface):** `Changer.kt` currently instantiates `HuaweiHG630` directly. Extract a `Router` interface (matching Windows `routers/base.py`: `fingerprint`, `login`, `logout`, `connections`, `pppReset`, `reboot`) plus a registry before adding any second router model.
- **In-app updates:** Check GitHub Releases (`android-v*`) sparingly, verify the downloaded APK signer matches `.github/signer.sha256` before launching Android's installer (`FileProvider` + `REQUEST_INSTALL_PACKAGES`).

## Rules that protect the user

- Never send a wrong password twice: the router locks after three.
- Never repeat a reconnect command whose outcome is unknown (`NoReply`).
- Always log out: the router accepts one admin.
- Never call a change successful unless at least two outside sources agree on a different IP.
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
