# Trackside · Anki Overdrive on Mac

Double-click **Trackside.command** to open the Home menu. Choose **Race**, **Free drive**, [**Calibration**](#collect-calibration-data) or [**Reports**](#analyze-a-saved-drive). All four share one window. Up to four drivers can claim separate vehicles.

![Trackside Home menu with the Race setup open](docs/home.png)

Use the mouse, or navigate with the arrows or D-pad. **Return** or **Cross** moves through settings and activates the selected button. Use **Left / Right** to adjust a setting and **Esc** or **Circle** to back out of a submenu. **F** toggles full screen. Home and Reports work offline.

During a session, click **Home**, press **Esc** or use **Share** on the controller. Trackside requests a stop, releases the vehicles and closes the log. The next session starts with a fresh garage. Race and Calibration share a saved track across restarts. Always verify the cars have stopped before touching them. Click **Quit** on Home to close Trackside.

**Before using the laptop** check About This Mac. For a 15-inch Mid 2015 MacBook Pro, check [Apple’s battery recall](https://support.apple.com/15-inch-macbook-pro-battery-recall). If the serial number is eligible, Apple says to stop using the Mac until the battery is serviced.

## Start here

1. Clone this repository or extract the ZIP into a writable folder. Keep all files together. The Mac needs Python 3.11. If it’s missing, use the macOS 64-bit universal2 installer on the [Python 3.11.9 release page](https://www.python.org/downloads/release/python-3119/). If you use that installer, run its **Install Certificates.command** once from Applications → Python 3.11.
2. Double-click **Trackside.command**. The first launch downloads the pinned packages into a private `.venv` in this folder. Choose **Free drive → Simulator → Keyboard P1 → Open free drive**. Look for the orange **SIMULATOR** indicator.
3. Wait for **Ready**. With the arrows released, press **Return**. Hold **Up** for throttle, **Down** to brake and tap **Left** or **Right** to change lanes while moving. **Space** stops everyone. Use **Backspace** to release a vehicle, **Up/Down** to select another and **Return** to connect. **Esc** returns Home.
4. Plug in a wired DualShock 4. Choose **Free drive → Real cars → Open free drive**. Check for **BLUETOOTH LE**. Press **Triangle** or **S** to scan. Connect the TV over HDMI and mirror the Mac display, then press **F** for full screen. See the [first drive checklist](docs/FIRST-DRIVE.md).

![Simulated car and three trucks in the drive test](docs/test-drive.png)

The screenshot shows illustrative vehicles and readings. Your garage is populated by the latest scan. The road shows the selected vehicle’s estimated lane. The number above the throttle bars comes from reported speed. **Target** shows the current request and the selected limit.

## Choose a driving speed

On **Home → Free drive** or **Home → Race**, choose **Top speed (mm/s)** before opening the session. Click a number or use D-pad left/right. The setting applies to all drivers, including keyboard practice. It carries between these modes until you quit Trackside.

| Full R2 target | Compared with the original limit | Suggested use |
| --- | --- | --- |
| 500 mm/s | Original | First test, unfamiliar vehicle or frequent track losses |
| **650 mm/s** | **30% higher** | **Default** for driving and racing |
| 800 mm/s | 60% higher | Try one car after checking turns and braking at 650 |

The acceleration request scales with the selected limit. L2 braking strength stays the same, so allow more stopping room at higher speeds. Scanning, automatic lineup and calibration still use at most 300 mm/s. Slow recovery still caps the target at 180 mm/s.

After a run, open **Reports** to compare each car's median reported speed with the full throttle target. The comparison uses position reports received while that target was requested, including readings as the car accelerates. Short bursts can give low medians. If you see sliding or missed codes, go back to Home and select a lower speed.

## Collect calibration data

On Home, choose **Calibration**, select **Real cars** or **Simulator** and click **Open calibration**. Each session has its own recording.

![Calibration settings for simulated Big Bang](docs/calibration-settings.png)

1. Set **Laps per car** (1–20) and **Speed** (200–300 mm/s). Drag the sliders or use the − and + buttons for single steps. **Restore defaults** selects five laps at 300 mm/s.
2. Place one car before the stripe. Click **Find cars**, select it in the garage and click **Connect P1**. Confirm its lights. Connecting leaves the motors disarmed.
3. Click **Review run**. Check the settings, vehicles and starting positions. **Back** lets you edit them. Clear the track. **Start run** sends the movement request to every connected car. The first complete solo circuit counts toward the target and learns the track if there is no saved map.
4. Click **Mark P1** or tap **1** each time the car returns to the stripe. Skip the initial departure. Your observations are independent of the detector.
5. Each vehicle receives a stop request at its target. **Stop** or **Space** requests a stop for everyone. Verify a physical stop before touching a car. **New test** keeps your settings for another trial. Click **Home** to export the analysis, then open **Reports** to read it.

![Simulated Big Bang on a three-lap calibration run](docs/calibration.png)

The [calibration guide](docs/CALIBRATION.md) covers multiple cars, controller buttons, timing limits, repeatable trials and interpreting the exported data.

## Start a race from the line

Choose **Race → Real cars** or **Race → Simulator**, set **Scored laps**, choose the start method and click **Open race lobby**. For a first practice race, choose **Simulator**, **Keyboard P1** and one scored lap.

![Race lobby with one shared map and the two start methods](docs/lineup-settings.png)

### One scout for the whole grid

1. Set up a flat loop with one start straight and ordinary straights and curves. Omit jumps, Power Zones, crossings and bridges. Try one car first.
2. Press **Triangle** or **S** to find nearby vehicles. Select a car with the D-pad and press **Cross** to connect. Wait for Ready. The keyboard simulator connects its first vehicle automatically.
3. Check the map in the lobby. If it matches your track and direction, skip the scan. Otherwise, put only the scout on the start straight a little before the stripe, facing from code 34 toward 33. Press **Square** or **T** to set up the scan. **Cross** or **Return** starts automatic movement. Keep clear until the scout stops. Check the layout and direction.
4. Trackside saves a verified map for every driver, including drivers who join later. It survives rematches, Home and app restarts in the same installation. To replace it after a layout or direction change, use **Rescan track** or **Square** with one connected scout and confirm again. A failed or cancelled scan keeps the last good map. The simulator and real cars use separate maps in the local `.trackside/` folder.

### Line up and start

Choose a start method in the Race menu or in the lobby before anyone is ready. Use the on-screen buttons, **L1** or **L** to switch in the lobby.

| Method | Placement and movement |
| --- | --- |
| **Quick Lineup** (default) | Place vehicles in separate lanes on the mapped loop, facing the scan direction. Give each one room to approach the stripe. A vehicle already reporting the stripe holds for a visual check. |
| **Formation Lap** | Place every vehicle just before the stripe in its own lane. Everyone drives one unscored circuit and brakes on the final approach. |

![Quick Lineup with one simulated car holding and three approaching the stripe](docs/quick-lineup.png)

1. Connect one vehicle per player. Leave enough room for truck trailers. Check that all lanes are clear. Release both triggers. Each driver presses **Cross** to mark ready. Press again to withdraw while waiting. **The last ready press starts automatic lineup**, including for a single player. Use **Return** in keyboard practice.
2. Watch the player cards. Repeated track codes can delay a precise location. If Quick Lineup cannot verify the route, Trackside requests a stop, clears readiness and selects Formation Lap. Check the layout, restage at the stripe and ready up again. Changing modes never restarts the motors by itself.
3. Verify that every vehicle has physically stopped before touching the track. Align each front bumper at the near edge of the stripe in its indicated lane by hand if needed. Each driver presses **Cross** to confirm. Conflicting position or lane readings block the countdown. If needed, press **Space**, check placement and retry. The simulator confirms the grid automatically.
4. Keep both triggers released for **3 – 2 – 1**. Accelerate with **R2** or **Up** at **GO**. The initial departure scores zero. The first verified finisher triggers a stop request for everyone. An unresolved final crossing puts the race in **Review**. Press **Cross** after a win to return to the lobby with the same map.

**Options or Space requests a stop for everyone.** L2 also cancels scanning and automatic lineup. During racing L2 brakes only your own vehicle. A stop request cannot guarantee a physical stop after a radio disconnect. Watch all vehicles and wait for them to stop.

### Fine-tune bumper alignment

Both lineup methods use the first optical mark on the final approach to estimate when to brake. The initial **45 mm** setting targets the reader that far before the 34/33 boundary, allowing for the front of the vehicle. The camera cannot measure the bumper directly. The map shows the intended grid. Always check the physical position.

Select a connected player's card in the race lobby before anyone is ready, or wait for all vehicles to stop in Lineup and adjust before confirming. Each press changes that vehicle's **next** lineup by 5 mm. The setting stays with the vehicle across restarts on this Mac.

| Front bumper position | Control |
| --- | --- |
| Over the stripe | **Earlier** or D-pad left increases the offset. |
| Short of the stripe | **Later** or D-pad right decreases it. |

For example, if the bumper sits about 10 mm over the stripe, try **Earlier** twice. The adjustment range is 10–90 mm. It changes the braking estimate without moving the parked car.

Trackside never backs up to correct a stop. If the first code arrives late, the car may already be over the stripe. A scan also needs to cross the boundary to verify the layout. Once stationary, reposition the scout before a Quick Lineup if needed. At GO the first departure remains unscored.

![Four simulated drivers on the starting grid](docs/countdown.png)

![Simulated five-lap race on a measured six-piece oval](docs/race-map.png)

The numbers locate players on the map. Gray markers during driving indicate the last known position. Movement between codes is estimated for display. Each lap requires the ordered course and evidence at the line. Recovered laps use extra sensor evidence when a printed code is missing. Finish timing depends on Bluetooth delivery, so check close results against the log.

### When a track reading drops out

Trackside can sometimes recover while the car is still moving. A missing optical reading and a vehicle reporting that it has lost the track are different events. Keep watching the cars and press **Options** or **Space** if one leaves its lane or the track.

- **Quick Lineup** starts its two-second timer when it requests movement. A plausible wheel exit with an on-track status can allow up to half a second more at 180 mm/s for the first code. Later, one missed ordinary section can be bridged if its position was unambiguous and its wheel distances match the map. The next optical reading must agree.
- **Racing** can slow a car to a target of at most 180 mm/s when the wheels confirm progress over a missed ordinary section. Lane changes pause. A fresh matching code returns control to the current trigger input. The race stops if the gap exceeds 2.5 seconds. Without supporting evidence, the usual two-second limit applies.
- **Free drive** allows a repeated parked status during initial pickup for up to 0.6 seconds from the first throttle request. A change from on-track to off-track, an explicit loss of localization or a disconnect still triggers a stop. After a stop, check placement and re-arm.
- **LOW BATTERY** comes from the car's status message. Charge that vehicle before troubleshooting further. Compare attempts in **Reports** and use the same lane and starting position for each test.

## Analyze a saved drive

Choose **Reports → Real cars → View reports** for hardware or **Reports → Simulator → View reports** for practice. Trackside opens the latest session with a vehicle claim, including unsuccessful attempts. Use **Older** and **Newer** to browse all sessions, including empty lobbies. Use **Page up / Page down** to read long reports. Select **Track map** when available to see the reconstructed circuit and crossing evidence.

For a separate image or data export, substitute the actual CSV filename and a new output name.

```sh
./Trackside.command --report logs/trial.csv --map-output logs/trial-map.png
./Trackside.command --report logs/trial.csv --analysis-output logs/trial-analysis
```

Reports run offline. The text includes all vehicles, the ordered track, elapsed line and confirmation times, and crossings held for review. The PNG shows the vehicle with the most supported circuits. A free-drive capture needs a complete clean circuit starting at the start straight to establish its map. Scan and lineup stops are excluded from circuit counts. Practice circuits are shown separately from any race result.

## Controls

Trackside shows the four face buttons as colored symbols in circles. Look for a blue × (Cross), green △ (Triangle), pink □ (Square) and red ○ (Circle).

![Race lobby prompts with all four controller symbols](docs/controller-prompts.png)

| Action | DualShock 4 | Keyboard |
| --- | --- | --- |
| Find nearby vehicles | Triangle | S |
| Switch lineup method before anyone is ready | L1 | L |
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
- R2 uses a 7% dead zone and scales to the selected [top speed](#choose-a-driving-speed). L2 above the dead zone requests zero speed with stronger deceleration and takes priority over R2. Release R2 before lifting L2 to stay stopped.
- A lane change needs forward motion and a recent optical reading on a supported piece. Wait for the car to settle between taps. Unsupported pieces, missing direction data and track edges inhibit changes.
- One connection at a time during setup, then up to four simultaneous control sessions. One pad per vehicle. Unplugging an assigned controller, losing focus, losing a link, a stalled input loop or missing position updates under throttle requests a stop for reachable vehicles.
- Each driving session creates a timestamped CSV under `logs/`. Hardware logs start with `drive-` and simulations with `demo-`. **Reports** summarizes firmware, voltage, report gaps, speed writes, lane requests and disconnects. A completed write shows what the Mac sent. Confirm the physical response by observation.

**Validation** — A wired DualShock 4 and Ground Shock responded on Apple Silicon. Big Bang, Nuke and Guardian logs provided optical and wheel reports for a six-piece oval. Its replay exercises missed readings and repeated IDs. Automated race trials used simulated vehicles. The higher speed settings, physical stopping distance, full race, truck calibration, four concurrent links and 2015 Intel Mac with TV still need hands-on trials.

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
