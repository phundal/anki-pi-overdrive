# Trackside · Anki Overdrive on Mac

Use **Trackside.command** for a free drive and **Race.command** for the oval race. Try one wired DualShock 4 and a regular car first. Repeat with a truck before trying more drivers. Up to four drivers can claim separate vehicles.

**Before using the laptop** check About This Mac. For a 15-inch Mid 2015 MacBook Pro, check [Apple’s battery recall](https://support.apple.com/15-inch-macbook-pro-battery-recall). If the serial number is eligible, Apple says to stop using the Mac until the battery is serviced.

## Start here

1. Clone this repository or extract the ZIP into a writable folder. Keep all files together. The Mac needs Python 3.11. If it’s missing, use the macOS 64-bit universal2 installer on the [Python 3.11.9 release page](https://www.python.org/downloads/release/python-3119/). If you use that installer, run its **Install Certificates.command** once from Applications → Python 3.11.
2. Double-click **Demo.command**. The first launch downloads the pinned packages into a private `.venv` in this folder. The orange **SIMULATOR** indicator means the app uses simulated vehicles without scanning Bluetooth.
3. Wait for **Ready**. With the arrows released, press **Return**. Hold **Up** for throttle, **Down** to brake and tap **Left** or **Right** to change lanes while moving. **Space** stops everyone. Use **Backspace** to release a vehicle, **Up/Down** to select another and **Return** to connect. **Esc** quits.
4. Run **Trackside.command** for hardware mode. It opens in **BLUETOOTH LE** mode and waits for a scan. Connect the TV over HDMI and mirror the Mac display, then press **F** for full screen. See the [first drive checklist](docs/FIRST-DRIVE.md).

![Simulated car and three trucks in the drive test](docs/test-drive.png)

The screenshot shows illustrative vehicles and readings. Your garage is populated by the latest scan. The road shows the selected vehicle’s estimated lane. The number above the throttle bars comes from reported speed. The target is the speed requested by the controller.

## Start a race from the line

**Try it in simulation first.** Run `bash Demo.command --race --laps 1`. Press Return with the arrows released to start formation. The simulator handles lineup and confirmation. Hold Up after GO. For real controllers with simulated vehicles, add `--pads-only`.

![Four simulated drivers on the starting grid](docs/countdown.png)

For a physical test, first check that the **REPORTS** counter increases and the piece number changes while driving in **Trackside.command**. The position sensor is essential. Exit that window with Esc before opening **Race.command**.

1. Use the flat oval with the start/finish straight opposite a regular straight and two curves at each end. Stage the cars just before the stripe in separate lanes, facing the same direction. Leave room for trailers. Power Zones and jumps are unsupported.
2. Connect all controllers before anyone marks ready. Each connected pad occupies a player slot. Scan with Triangle, select with D-pad up/down and press Cross to connect. Confirm the light flash on the correct vehicle.
3. **Stand clear. The last ready press starts automatic movement.** Each driver releases both triggers and presses Cross to mark ready. A ready driver can press Cross again to withdraw while waiting. For one driver, the ready press starts movement immediately.
4. The cars find the stripe, run **one unscored formation lap**, slow on the approach and brake at the line. They hold their lanes. Starting elsewhere adds a roll to the stripe first. L2 during formation, Options or Space cancels the start for everyone.
5. Verify **all vehicles have stopped** before touching the track. Check each nose is at the stripe in its indicated lane. Align by hand if needed. Each physical driver presses Cross to confirm. A conflicting track reading blocks the countdown. If the lane or location cannot be verified, press Space and retry the drive test.
6. Keep both triggers released for **3 – 2 – 1**. At **GO**, use R2 to drive. The initial departure earns no lap. The first driver to complete the chosen number of circuits wins and all cars receive a stop request. Press Cross for a rematch, then ready up again for a fresh formation lap.

The default is five scored laps. Run `bash Race.command --laps 3` for three. The live grid is experimental. A stop request cannot guarantee a physical stop, especially after a radio disconnect. Finish order uses receipt time on the Mac, so review very close finishes.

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

**Validation** — A wired PS4 controller and Ground Shock responded on Apple Silicon. The first physical trial returned speed reports but no optical position reports. The startup logic now handles stale off-track status separately from fresh track loss. The change, automatic formation, line detection and scoring still need verification on the physical oval. Full race tests used simulated cars and trucks. The 2015 Intel Mac and TV remain untested. **Scan** currently finds vehicles. A full circuit map and smooth tracking are planned for later phases.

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
