<p align="center">
  <img src="docs/cover.png" alt="QQPet-Steward: the app icon and wordmark over a warm QQ Pet room background" width="100%">
</p>

<h1 align="center">QQPet-Steward</h1>

<p align="center">Automates QQ Pet on an Android phone, with native macOS / Windows apps and a phone-friendly web dashboard.</p>

<p align="center"><a href="README.md">中文</a></p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white"></a>
  <a href="https://github.com/openatx/uiautomator2"><img alt="uiautomator2" src="https://img.shields.io/badge/uiautomator2-3.2+-2C8EBB"></a>
  <a href="https://github.com/RapidAI/RapidOCR"><img alt="RapidOCR" src="https://img.shields.io/badge/OCR-RapidOCR-FF6F00"></a>
  <a href="https://react.dev/"><img alt="React 18" src="https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black"></a>
  <a href="https://tauri.app/"><img alt="Tauri 2" src="https://img.shields.io/badge/Tauri-2-24C8DB?logo=tauri&logoColor=white"></a>
  <a href="https://developer.android.com/tools/adb"><img alt="Android / adb" src="https://img.shields.io/badge/Android-adb-3DDC84?logo=android&logoColor=white"></a>
  <a href="https://github.com/mps233/QQPet-Steward/blob/main/LICENSE"><img alt="License: GPL-3.0" src="https://img.shields.io/github/license/mps233/QQPet-Steward"></a>
  <a href="https://github.com/mps233/QQPet-Steward/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/mps233/QQPet-Steward"></a>
</p>

## Overview

QQPet-Steward connects to an Android phone or emulator over adb and uses uiautomator2 + RapidOCR to automate QQ Pet study, work, adventures, care, and friend interactions. The native macOS and Windows apps bundle the full runtime out of the box, and any phone on the same LAN can pair via QR code for remote control. Scenarios and OCR foundations derive from [qq-pet-copilot](https://github.com/490720818/qq-pet-copilot) (GPL-3.0); see [MAC-PORT.md](MAC-PORT.md) for all differences.

## Screenshots

The dashboard in the current build (interface is Chinese-only):

<img src="docs/screens/overview-adventure.png" alt="Left: overview page; right: adventure journal page" width="100%">

*Left: Overview — profile card, today's stats, task list and run controls. Right: Adventure journal — earnings chart, jelly stat badges and built-in adventure settings tab.*

<img src="docs/screens/school-work.png" alt="Left: study settings page; right: work settings page" width="100%">

*Left: Study settings — stage-aware course tiers, hidden-career course strategy, quotas and items. Right: Work settings — job selection strategy, refresh policy, friend hiring and live run status.*

<img src="docs/screens/career-logs.png" alt="Left: career tree page; right: earnings page" width="100%">

*Left: Career tree — attribute values, unlocked tiers and star ratings. Right: Earnings — per-session study and work rewards.*

<img src="docs/screens/notifications-settings.png" alt="Left: notifications page; right: settings page" width="100%">

*Left: Notifications — delivery channels such as Feishu and Telegram. Right: Settings — study/work visual configs, care, system and phone remote entries.*

## Features

- **Study and work** — adapts to the new Pet Academy and Career Town: stage-aware course/job selection, orange/red card refreshes, priority friend hiring and auto-managed employed sessions, plus items, Morning Hourglass boosts, and ad bonuses.
- **Adventure and dailies** — back-to-back adventures with reward charts (and optional bad-weather recall), on-demand feeding/washing, visits, spark petting, PK, friend care, cross-background gift bags (with double-coin sharing), and daily gifts/shares.
- **Queue scheduling and anti-risk** — per-task switches, priority order, and deferred settlement for long activities; Quiet Hours, randomized intervals, tiered recovery, and automatic fail-stop alerts on suspected-plugin restriction popups.
- **Visual dashboard and remote control** — Overview, Adventure Journal, Study/Work visual configs, Career Tree, Logs & Earnings, and Live view, with static/animated room themes and LAN phone QR pairing.
- **Notifications and Telegram bot** — Desktop, Feishu, Telegram, and OnePush alerts & daily reports, plus allowlisted Telegram commands to inspect status, edit settings, and start/stop the scheduler.

## Quick start

### Prerequisites

- **Computer:** macOS 26+ (Apple Silicon) or Windows x64.
- **Device:** an Android phone or emulator reachable over adb, with QQ logged in and the pet feature enabled.

### Desktop app

Download the latest build from [Releases](https://github.com/mps233/QQPet-Steward/releases/latest) (bundles Python, adb, and OCR models; both platforms check for in-app updates via `latest.json`):

- **macOS:** download `*_macos_arm64.dmg` or `.zip` and move to Applications.
- **Windows:** download `*_windows_x64-setup.exe` (installs per-user, installs WebView2 if missing, stays in the tray when closed) or the portable `*-native.zip`.

> Note: macOS builds are ad-hoc signed and Windows builds are unsigned, so the OS may prompt on first launch. Every release includes `SHA256SUMS.txt`.

### Usage

1. Open the app and finish the four-step onboarding (connect device, confirm home screen, choose tasks).
2. Press **Start** in the right rail (only one scheduler runs per machine).
3. **Phone remote:** open **Settings → Phone remote** and scan the one-time QR code (valid for 5 minutes; revocable anytime).
4. **Telegram control:** configure Bot Token and allowed Chat IDs under **Settings → Connection & Bot** for `/status`, `/get`, `/set`, `/run`, `/halt`, `/pause`, `/resume`, and `/log`.

<details>
<summary>Run from source & build desktop apps</summary>

**Prerequisites:** Python 3.13 and Android `platform-tools` (macOS and Windows supported; Linux unverified).

```bash
# macOS from source (recommended: launchd-managed on port 8787)
brew install android-platform-tools
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp config.example.yaml config.yaml   # set adb.path to "" on macOS
./tools/launchd/install.sh
```

- First visit to a source-hosted dashboard requires the token in `runs/dashboard_access.token`; use `./run.sh` for terminal-only debugging (do not run alongside the dashboard scheduler).
- Windows from source: create `.venv` with `py -3.13 -m venv .venv`, install `requirements.txt`, and run `dashboard.py --port 8787` / `scenarios\runner.py`.

**Build desktop apps** (outputs in `desktop/macos/target/release/bundle/macos/` and `dist/`; see [desktop/macos/README.md](desktop/macos/README.md) and [desktop/windows/README.md](desktop/windows/README.md)):

```bash
# macOS
desktop/macos/scripts/build-macos.sh
```

```powershell
# Windows
.venv\Scripts\python.exe desktop\windows\build_native.py
```

</details>

## Configuration & game notes

Most settings can be edited directly in the dashboard (changes apply on the next round; adb and scheduler engine changes need a restart). Packaged apps store data in `~/Library/Application Support/QQPetCopilot` (macOS) or `%LOCALAPPDATA%\QQPetCopilot` (Windows); override with `QQPET_DATA_DIR`.

Two game mechanics to keep in mind:

- **Care medals require manual care:** one-click care does not count toward medals; set `care.method` / `friend_care.method` to `ocr检测`.
- **Study/work fatigue tiers:** rewards drop to 25% after 8 combined hours and 10% after 12 hours (Morning Hourglass boosts do not count toward the 8-hour cap); Settings provides a combined stop point that switches over to adventures.

<details>
<summary>Common config keys (full reference in config.example.yaml)</summary>

| Setting | Purpose |
| --- | --- |
| `adb.path` / `adb.device_serial` | adb path and device serial (can be empty with one device on PATH) |
| `control.method` | `injectInputEvent` (default on phones) or `minitouch` (faster on emulators) |
| `school.*` | attribute, short/long tier, course strategy (reward vs. completion), daily cap |
| `work.*` | location, smart strategy or fixed 10m/45m/2h/4h duration, refresh policy, friend hiring |
| `items.*` | daily study/work item caps and Morning Hourglass auto-boost threshold |
| `schedule.*` | quotas, stop points, coin threshold, Quiet Hours, and randomized delays |
| `adventure.*` / `employed.*` | adventure cap, batch size, window and type; employed auto-management |
| `gift_bag.*` / `daily_share.*` | gift-bag interval & double-coin share; daily share for coins & recipient |
| `visit.*` / `touch.*` / `pk.*` | daily visits, spark petting duration, and PK rules |
| `care.*` / `friend_care.*` | care thresholds, method, and friend-care targets |
| `tasks.*` / `recover.method` | task order, retry backoff, and recovery method (avoid device reboot if screen-locked) |
| `notify.*` / `tgbot.*` | alert/report channels and Telegram remote control |

</details>

## Project structure

```text
scenarios/   scheduler, task queue and game scenarios
src/         device control, OCR, locators, config, progress and notifications
web/         React dashboard (built to web/dist)
dashboard.py local HTTP server and API
desktop/     macOS and Windows native app packaging
tools/       calibration helpers, asset fetchers and launchd scripts
tests/       unit tests
```

## Acknowledgements & disclaimer

Built on [qq-pet-copilot](https://github.com/490720818/qq-pet-copilot), [uiautomator2](https://github.com/openatx/uiautomator2), [RapidOCR](https://github.com/RapidAI/RapidOCR), [minitouch](https://github.com/DeviceFarmer/minitouch), and [qqpet-module-opener](https://github.com/yikehuang/qqpet-module-opener).

Licensed under [GPL-3.0](LICENSE) for learning and research in automation and OCR. Automated play may violate the game's terms of service; use at your own risk. QQ Pet and its assets belong to Tencent; this project is not affiliated with Tencent.
