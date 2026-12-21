# Trackside · Anki Overdrive on Mac

Double-click **Trackside.command** to open the Home menu. Choose **Race**, **Free drive**, [**Calibration**](#collect-calibration-data) or [**Reports**](#analyze-a-saved-drive). All four share one window. Up to four drivers can claim separate vehicles.

![Trackside Home menu with the Race setup open](docs/home.png)

Use the mouse, or navigate with the arrows or D-pad. **Return** or **Cross** moves through settings and activates the selected button. Use **Left / Right** to adjust a setting and **Esc** or **Circle** to back out of a submenu. **F** toggles full screen. Home and Reports work offline.

During a session, click **Home**, press **Esc** or use **Share** on the controller. Trackside requests a stop, releases the vehicles and closes the log. The next session starts with a fresh garage and map. Always verify the cars have stopped before touching them. Click **Quit** on Home to close Trackside.

**Before using the laptop** check About This Mac. For a 15-inch Mid 2015 MacBook Pro, check [Apple’s battery recall](https://support.apple.com/15-inch-macbook-pro-battery-recall). If the serial number is eligible, Apple says to stop using the Mac until the battery is serviced.

## Start here

1. Clone this repository or extract the ZIP into a writable folder. Keep all files together. The Mac needs Python 3.11. If it’s missing, use the macOS 64-bit universal2 installer on the [Python 3.11.9 release page](https://www.python.org/downloads/release/python-3119/). If you use that installer, run its **Install Certificates.command** once from Applications → Python 3.11.
2. Double-click **Trackside.command**. The first launch downloads the pinned packages into a private `.venv` in this folder. Choose **Free drive → Simulator → Keyboard P1 → Open free drive**. Look for the orange **SIMULATOR** indicator.
3. Wait for **Ready**. With the arrows released, press **Return**. Hold **Up** for throttle, **Down** to brake and tap **Left** or **Right** to change lanes while moving. **Space** stops everyone. Use **Backspace** to release a vehicle, **Up/Down** to select another and **Return** to connect. **Esc** returns Home.
4. Plug in a wired DualShock 4. Choose **Free drive → Real cars → Open free drive**. Check for **BLUETOOTH LE**. Press **Triangle** or **S** to scan. Connect the TV over HDMI and mirror the Mac display, then press **F** for full screen. See the [first drive checklist](docs/FIRST-DRIVE.md).

![Simulated car and three trucks in the drive test](docs/test-drive.png)

The screenshot shows illustrative vehicles and readings. Your garage is populated by the latest scan. The road shows the selected vehicle’s estimated lane. The number above the throttle bars comes from reported speed. The target is the speed requested by the controller.

## Collect calibration data

On Home, choose **Calibration**, select **Real cars** or **Simulator** and click **Open calibration**. Each session has its own recording.

![Calibration settings for simulated Big Bang](docs/calibration-settings.png)

1. Set **Laps per car** (1–20) and **Speed** (200–300 mm/s). Drag the sliders or use the − and + buttons for single steps. **Restore defaults** selects five laps at 300 mm/s.
2. Place one car before the stripe. Click **Find cars**, select it in the garage and click **Connect P1**. Confirm its lights. Connecting leaves the motors disarmed.
3. Click **Review run**. Check the settings, vehicles and starting positions. **Back** lets you edit them. Clear the track. **Start run** sends the movement request to every connected car. The first complete solo circuit maps the track and counts toward the target.
4. Click **Mark P1** or tap **1** each time the car returns to the stripe. Skip the initial departure. Your observations are independent of the detector.
5. Each vehicle receives a stop request at its target. **Stop** or **Space** requests a stop for everyone. Verify a physical stop before touching a car. **New test** keeps your settings for another trial. Click **Home** to export the analysis, then open **Reports** to read it.

![Simulated Big Bang on a three-lap calibration run](docs/calibration.png)

The [calibration guide](docs/CALIBRATION.md) covers multiple cars, controller buttons, timing limits, repeatable trials and interpreting the exported data.

## Start a race from the line

**Try the whole sequence without Bluetooth.** Choose **Race → Simulator**, set **Scored laps** to 1, select **Keyboard P1** and click **Open race lobby**. Wait for Ready, press **T**, then **Return** to send the simulated car around the track. Once the map appears and the car stops, press **Return** again to start formation. The simulator confirms the grid. Hold Up after GO. For real controllers with simulated vehicles, select **Controllers only** and follow the pad controls below.

![Four simulated drivers on the starting grid](docs/countdown.png)

For a hardware test, first verify that **REPORTS** increases and the piece number changes in **Free drive**. Press **Esc** to return Home. Choose **Race → Real cars**, set **Scored laps** and click **Open race lobby**. Try one lap with a single car first.

1. Build a flat loop with one start/finish straight. Start with one straight opposite it and two curves at each end. Use ordinary straights and curves only. Leave out Power Zones, jumps, crossings and bridges.
2. **Find vehicles with Triangle.** Connect the USB controllers, wake the vehicles and scan once. Select the scout with D-pad up/down, press Cross (X) to connect and verify the lights. Wait for Ready. Every connected controller needs a vehicle before formation.
3. **Map with Square, then Cross.** Place only the scout on the start straight a little before the stripe, facing from code 34 toward 33. Release both triggers. Square opens setup. **Cross starts automatic movement.** Keep clear during the low-speed scan. The map builds one tile at a time. The scout requests a stop on returning to the stripe. Check the displayed layout and direction. If needed, restage and rescan. The last good map stays in memory until you leave the session or successfully replace it. Rescan after changing the layout.
4. **Start formation with Cross.** Once stopped, place all entrants just before the stripe in separate lanes facing the same direction. Leave room for trailers. Connect remaining vehicles. Each player releases both triggers and presses Cross to mark ready. Press again to withdraw while waiting. **The last ready press starts automatic movement immediately**, including in a one-player race.
5. Cars make **one unscored formation lap** in their current lanes. Each slows on approach and requests a stop at the stripe. Verify all vehicles have physically stopped before touching the track. Align each nose at the stripe in its indicated lane by hand if needed. Each driver presses Cross to confirm. Conflicting lane or position evidence blocks the countdown. If it persists, press Space, check placement and repeat formation.
6. Keep both triggers released for **3 – 2 – 1**. Use R2 at **GO**. The initial departure earns zero laps. The first verified finisher triggers a stop request for everyone. An unresolved final crossing puts the race in **Review**. Cross after a win returns to the lobby for another formation lap.

**Options or Space requests a stop for everyone.** L2 also cancels scanning and formation. During racing L2 brakes only your own vehicle. A stop request cannot guarantee a physical stop after a radio disconnect. Watch all vehicles and wait for them to stop.

![Simulated five-lap race on a measured six-piece oval](docs/race-map.png)

The numbers locate players on the map. Gray markers during driving indicate the last known position. Movement between codes is estimated for display. Each lap requires the ordered course and evidence at the line. Recovered laps use extra sensor evidence when a printed code is missing. Finish timing depends on Bluetooth delivery, so check close results against the log.

## Analyze a saved drive

Choose **Reports → Real cars → View reports** for hardware or **Reports → Simulator → View reports** for practice. Trackside opens the latest session with a vehicle claim, including unsuccessful attempts. Use **Older** and **Newer** to browse all sessions, including empty lobbies. Use **Page up / Page down** to read long reports. Select **Track map** when available to see the reconstructed circuit and crossing evidence.

For a separate image or data export, substitute the actual CSV filename and a new output name.

```sh
./Trackside.command --report logs/trial.csv --map-output logs/trial-map.png
./Trackside.command --report logs/trial.csv --analysis-output logs/trial-analysis
```

Reports run offline. The text includes all vehicles, the ordered track, elapsed line and confirmation times, and crossings held for review. The PNG shows the vehicle with the most supported circuits. A free-drive capture needs a complete clean circuit starting at the start straight to establish its map. Scan and formation stops are listed separately. Practice circuits are shown separately from any race result.

## Controls

| Action | DualShock 4 | Keyboard |
| --- | --- | --- |
| Find nearby vehicles | Triangle | S |
| Set up a track scan in Race | Square, then Cross to move | T, then Return in demo |
| Select an available vehicle | D-pad up / down | Up / Down in demo |
| Connect and flash lights | Cross | Return in demo |
| Enable driving after Ready | Cross with triggers released | Return with arrows released in demo |
| Accelerate / brake | R2 / L2 | Up / Down in demo |
| Change one lane | Tap D-pad left / right | Left / Right in demo |
| Stop and disarm all | Options | Space |
| Release this vehicle | Circle | Backspace in demo |
| Return Home during a session | Share | Esc |
| Full screen | | F |

Click a player card to inspect that driver. Each pad always controls its own vehicle, even when a different card is selected. Scan again after everyone releases their vehicle. Two vehicles with the same name have distinct local device IDs. The last six characters appear in the garage while unclaimed. A flash helps identify the selected model. Unknown models may appear as **Overdrive**.

## What this build covers

- BLE discovery, firmware handshake, requested light flash, battery voltage, measured speed, position report count, piece ID and lane estimate. Live scans show nearby devices only. A persistent registry of your 11 vehicles is a later step.
- R2 uses a 7% dead zone and a **500 mm/s** target limit for first tests. L2 above the dead zone requests zero speed with stronger deceleration and takes priority over R2. Release R2 before lifting L2 to stay stopped.
- A lane change needs forward motion and a recent optical reading on a supported piece. Wait for the car to settle between taps. Unsupported pieces, missing direction data and track edges inhibit changes.
- One connection at a time during setup, then up to four simultaneous control sessions. One pad per vehicle. Unplugging an assigned controller, losing focus, losing a link, a stalled input loop or missing position updates under throttle requests a stop for reachable vehicles.
- Each driving session creates a timestamped CSV under `logs/`. Hardware logs start with `drive-` and simulations with `demo-`. **Reports** summarizes firmware, voltage, report gaps, speed writes, lane requests and disconnects. A completed write shows what the Mac sent. Confirm the physical response by observation.

**Validation** — A wired DualShock 4 and Ground Shock responded on Apple Silicon. A later Big Bang recording on firmware 11866 provided optical and wheel reports for a six-piece oval. Its replay exercises missed readings and repeated IDs. Automated race trials used simulated vehicles. The physical stopping distance, full race, truck calibration, four concurrent links and 2015 Intel Mac with TV still need hands-on trials.

## Terminal options

From the extracted project folder, use any of the following. The launcher installs dependencies on first run.

```sh
./Trackside.command
./Trackside.command --drive
./Trackside.command --demo
./Trackside.command --demo --pads-only
./Trackside.command --race --laps 3
./Trackside.command --calibrate --demo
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
