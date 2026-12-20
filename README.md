# Trackside · Anki Overdrive drive test

Phase 1 of the MacBook race console. Use one wired DualShock 4 and a regular car on the flat oval first. Repeat with one truck before trying more drivers. Up to four players can claim separate vehicles for the next hardware trial.

**Before using the laptop** check About This Mac. For a 15-inch Mid 2015 MacBook Pro, check [Apple’s battery recall](https://support.apple.com/15-inch-macbook-pro-battery-recall). If the serial number is eligible, Apple says to stop using the Mac until the battery is serviced.

## Start here

1. Clone this repository or extract the ZIP into a writable folder. Keep all files together. The Mac needs Python 3.11. If it’s missing, use the macOS 64-bit universal2 installer on the [Python 3.11.9 release page](https://www.python.org/downloads/release/python-3119/). If you use that installer, run its **Install Certificates.command** once from Applications → Python 3.11.
2. Double-click **Demo.command**. The first launch downloads the pinned packages into a private `.venv` in this folder. The orange **SIMULATOR** indicator means the app uses simulated vehicles without scanning Bluetooth.
3. Wait for **Ready**. With the arrows released, press **Return**. Hold **Up** for throttle, **Down** to brake and tap **Left** or **Right** to change lanes while moving. **Space** stops everyone. Use **Backspace** to release a vehicle, **Up/Down** to select another and **Return** to connect. **Esc** quits.
4. Run **Trackside.command** for hardware mode. It opens in **BLUETOOTH LE** mode and waits for a scan. Connect the TV over HDMI and mirror the Mac display, then press **F** for full screen. See the [first drive checklist](docs/FIRST-DRIVE.md).

![Simulated car and three trucks in the drive test](docs/test-drive.png)

The screenshot shows illustrative vehicles and readings. Your garage is populated by the latest scan. The road shows the selected vehicle’s estimated lane. The number above the throttle bars comes from reported speed. The target is the speed requested by the controller.

## Controls

| Action | DualShock 4 | Keyboard |
| --- | --- | --- |
| Find nearby vehicles | Triangle | S |
| Select an available vehicle | D-pad up / down | Up / Down in demo |
| Connect and flash lights | Cross | Return in demo |
| Enable driving after Ready | Cross with triggers released | Return with arrows released in demo |
| Accelerate / brake | R2 / L2 | Up / Down in demo |
| Change one lane | Tap D-pad left / right | Left / Right in demo |
| Stop and disarm all | Options | Space |
| Release this vehicle | Circle | Backspace in demo |
| Full screen / exit | | F / Esc |

Click a player card to inspect that driver. Each pad always controls its own vehicle, even when a different card is selected. Scan again after everyone releases their vehicle. Two vehicles with the same name have distinct local device IDs. The last six characters appear in the garage while unclaimed. A flash helps identify the selected model. Unknown models may appear as **Overdrive**.

## What this build covers

- BLE discovery, firmware handshake, requested light flash, battery voltage, measured speed, position report count, piece ID and lane estimate. Live scans show nearby devices only. A persistent registry of your 11 vehicles is a later step.
- R2 uses a 7% dead zone and a **500 mm/s** target limit for first tests. L2 above the dead zone requests zero speed with stronger deceleration and takes priority over R2. Release R2 before lifting L2 to stay stopped.
- A lane change needs forward motion and a recent optical reading on a supported piece. Wait for the car to settle between taps. Unsupported pieces, missing direction data and track edges inhibit changes.
- One connection at a time during setup, then up to four simultaneous control sessions. One pad per vehicle. Unplugging an assigned controller, losing focus, losing a link, a stalled input loop or missing position updates under throttle requests a stop for reachable vehicles.
- Each live session creates a timestamped CSV under `logs/`. Open **Last Report.command** after quitting to see the last hardware run. It summarizes firmware, voltage, report gaps, speed writes, lane requests and disconnects. A completed write shows what the Mac sent. Confirm the physical response by observation.

**Limits** — The software and simulated devices were tested on Apple Silicon. The 2015 Intel Mac, physical USB pads, cars, trucks and TV still need validation. **Scan** currently finds vehicles. Track reconstruction, automatic lineup, smooth full-circuit tracking, lap counting, winner selection and wireless controller testing are planned for later phases.

## Terminal options

From the extracted project folder, use any of the following. The launcher installs dependencies on first run.

```sh
./Demo.command
./Demo.command --pads-only
./Trackside.command --scan
./Trackside.command --display 1 --fullscreen
./Trackside.command --report logs/drive-YYYYMMDD-HHMMSS-ffffff.csv
```

Use `--pads-only` to try up to four gamepads against simulated vehicles. The default demo reserves player 1 for the keyboard. The scan-only command lists nearby candidates without connecting. Screen 0 is the main display. For a separate HDMI desktop, try screen 1. For a specific report, substitute an actual filename from `logs/`. Use `--log my-trial.csv` to choose a new log path, including in simulation. Files are never overwritten.

Manual installation and automated checks use Python 3.11. All tests use simulated vehicles, a headless display and no Bluetooth scanning.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -v
.venv/bin/python -m overdrive --demo
```

Read the [technical references](REFERENCES.md) for protocol assumptions and compatibility details.
