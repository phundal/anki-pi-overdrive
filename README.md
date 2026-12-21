# Trackside · Anki Overdrive on Mac

Double-click **Trackside.command** to open the Home menu. Choose **Race**, **Free drive**, [**Calibration**](#collect-calibration-data) or [**Reports**](#analyze-a-saved-drive). All four share one window. Up to four drivers can claim separate vehicles.

![Trackside Home menu with the Race setup open](docs/home.png)

Use the mouse, or navigate with the arrows or D-pad. **Return** or **Cross** moves through settings and activates the selected button. Use **Left / Right** to adjust a setting and **Esc** or **Circle** to back out of a submenu. **F** toggles full screen. Home and Reports work offline.

During a session, click **Home**, press **Esc** or use **Share** on the controller marked **Menu**. Trackside requests a stop, releases the vehicles and closes the log. The next session starts with a fresh garage. Race, Free drive and Calibration share a saved track across restarts. Always verify the cars have stopped before touching them. Click **Quit** on Home to close Trackside.

**Before using the laptop** check About This Mac. For a 15-inch Mid 2015 MacBook Pro, check [Apple’s battery recall](https://support.apple.com/15-inch-macbook-pro-battery-recall). If the serial number is eligible, Apple says to stop using the Mac until the battery is serviced.

## Start here

1. Clone this repository or extract the ZIP into a writable folder. Keep all files together. The Mac needs Python 3.11. If it’s missing, use the macOS 64-bit universal2 installer on the [Python 3.11.9 release page](https://www.python.org/downloads/release/python-3119/). If you use that installer, run its **Install Certificates.command** once from Applications → Python 3.11.
2. Double-click **Trackside.command**. The first launch downloads the pinned packages into a private `.venv` in this folder. Choose **Free drive → Simulator → Keyboard P1 → Open free drive**. Look for the orange **SIMULATOR** indicator.
3. Complete the [track check](#check-the-track). For your first keyboard simulation, wait for **Ready**, press **T** to review the scan and **Return** to start it. Choose **Use this track** when the map is complete. With the arrows released, press **Return** again to arm. Hold **Up** for throttle, **Down** to brake and tap **Left** or **Right** to change lanes while moving. **Space** stops everyone. Use **Backspace** to release a vehicle, **Up/Down** to select another and **Return** to connect. **Esc** returns Home.
4. Plug in a wired DualShock 4. Choose **Free drive → Real cars**. For your first hardware check, set **Top speed** to **500** and **Turbo duration** to **Off**, then choose **Open free drive**. Check for **BLUETOOTH LE**. Complete the track check for real cars. Connect the TV over HDMI and mirror the Mac display, then press **F** for full screen. See the [first drive checklist](docs/FIRST-DRIVE.md).

![Simulated Ground Shock using turbo at 1,400 mm/s while three trucks stay at 1,000 mm/s](docs/test-drive.png)

The screenshot shows illustrative vehicles and readings. Your garage is populated by the latest scan. The road shows the selected vehicle’s estimated lane. The number above the throttle bars comes from reported speed. **Target** shows the current request and the selected limit.

## Check the track

Race, Free drive and Calibration start with the same check. When **Saved track** appears, compare the piece count, shape, start stripe and direction arrows with the physical loop. Trackside relies on your confirmation to know whether the layout has changed. If it matches, choose **Use this track** with the mouse, **Cross** or **Return**. This keeps the motors disarmed and skips the scan.

![Track check showing the saved oval, direction arrows and start stripe](docs/track-check.png)

For a new layout or a change of direction, choose **Rescan track**. With no saved map, Trackside starts at the scout selection screen.

1. Choose **Find cars** or press **Triangle** or **S** to find nearby vehicles. Select one in the garage and connect it. Keyboard practice connects a simulated vehicle automatically.
2. Put only the scout on the track, just before the stripe, facing from 34 toward 33. Choose **Review scan**, **Square** or **T**. Release both triggers and clear the track.
3. **Start scan** or **Cross** starts movement. In keyboard practice or calibration you can use **Return**. Watch the map fill in. The numbered marker shows the last verified piece exit. **Space**, **Options** or **L2** stops the scan.
4. Check that the scout has stopped. Inspect the completed map and choose **Use this track** to save it and continue. The scout stays connected. The scan counts as zero race and calibration laps.

![A simulated Free drive scan with four pieces identified](docs/live-track-scan.png)

A cancelled, failed or unconfirmed scan leaves the previous saved map intact. Real cars and the simulator use separate maps under `.trackside/`. In Free drive and Calibration, choose **Track map** while stopped to check the map again. Race displays it in the lobby.

**If the vehicle stops early**, check the phase in Reports. **Quick Lineup** uses the confirmed map to find the start. **Track scan** builds a new map. If the first code is missing, check the reader, direction and placement on the start straight. If a disconnect interrupts a scan, verify the vehicle stopped. If it flagged a low battery, recharge it or use another scout. Wake the vehicle off its charger, press **S** to rediscover it and reconnect before retrying.

## Choose a driving speed

On **Home → Free drive** or **Home → Race**, choose **Top speed (mm/s)** before opening the session. Click a number or use D-pad left/right. The setting applies to all drivers, including keyboard practice. It carries between these modes until you quit Trackside.

| Full R2 target | Compared with the original limit | Suggested use |
| --- | --- | --- |
| 500 mm/s | Original | First test, unfamiliar vehicle or frequent track losses |
| 650 mm/s | 30% higher | Practice with a familiar vehicle |
| 800 mm/s | 60% higher | Try one car after checking turns and braking at 650 |
| **1,000 mm/s** | **100% higher** | **Default** for Free drive and Race |

The acceleration request scales with the selected limit. L2 braking strength stays the same, so allow more stopping room at higher speeds. Formation laps and Quick Lineup cruise at **500 mm/s** and slow to **180 mm/s** for the final approach. Track scans and fixed-speed calibration stay at or below 300 mm/s. Slow recovery caps the target at 180 mm/s. Only [Progressive](#progressive-speed-test) and [Data collection](#data-collection) can request more than 1,400 mm/s.

After a run, open **Reports** to compare each car's median reported speed with the full throttle target. The comparison uses position reports received while that target was requested, including readings as the car accelerates. Short bursts can give low medians. If you see sliding or missed codes, go back to Home and select a lower speed.

### Curve assist

In **Race** and **Free drive**, complete a clean lap to establish how the car handles the mapped bends. If the wheels travel unusually different distances but their average still fits a known bend, Trackside can briefly lower that car's speed limit by about 15%. The player card shows **Curve assist**. You can lift or brake at any time. Assist cancels turbo and pauses new lane commands until two fresh readings confirm forward progress on the mapped track. In Race, those readings can span lanes. Free drive requires them in the original lane. The next R2 reading then controls the full speed range again.

In **Race**, a valid first track code received in time gives the car at least 1.25 seconds from that reading to reach a second distinct mark. This includes crossing the stripe during recovery. The affected car stays speed-limited until it confirms progress. Duplicate readings and wheel reports cannot restart the timer. If the car times out, the alert identifies the vehicle and which reading was missing.

Wheel readings describe a bend the car has just left. The car handles steering. Trackside cannot prevent every slide or guarantee a recovery. Stop if a car leaves the track. Progressive calibration uses [a separate repeat rule](docs/CALIBRATION.md#progressive-speed-test) to keep assisted laps out of speed records.

### Turbo for overtaking

While driving in **Race** or **Free drive**, hold **R2** and tap **□**. At full R2 the target rises from the selected normal limit to **1,400 mm/s** for **3 seconds** by default. Partial throttle gives a smaller boost. In keyboard practice, hold **Up** and tap **B**. The D-pad still changes lanes.

Each driver has a **5-second cooldown** starting when their boost ends. Releasing R2, braking, stopping, curve assist or slow recovery ends the boost early and starts the same cooldown. The player card counts down the boost in amber and shows the cooldown in blue. When it says **TURBO READY**, tap **□** again to boost. Early taps are ignored. With the defaults, a full boost and cooldown take eight seconds.

Set **Turbo duration** on Home before opening Race or Free drive. Choose **Off** or **1–5 seconds** for all drivers. The setting carries between modes until you quit. **Every normal preset allows the same 1,400 mm/s boost.** Set turbo to **Off** to keep drivers within the normal limit. **Reports** counts each vehicle's activations and the CSV records when and why each boost ended.

## Compare one, two and four drivers

Choose **Free drive** and complete the track check. Click **Driver check** in the top bar or press **R1** or **D**. Use **Simulator → Controllers only** for practice with the pads. For real vehicles, start at 500 mm/s.

1. Wake all the vehicles you plan to test. Find them in one scan before connecting anyone. If the track scout is still connected and other vehicles are missing, release it and scan for cars again.
2. Connect one driver and wait for **Ready**. Release the triggers. Choose **Start check** with the mouse, **L1** or **C**. This begins recording with the motors disarmed.
3. Each driver presses **Cross** to enable their own vehicle. In keyboard practice P1 uses **Return**. Check each driver separately, then together. Try several stops with L2 and lane changes in each direction when the adjacent lane is clear.
4. **End & stop all**, **Options** or **Space** ends the check and requests a stop. Verify the vehicles have stopped before handling them. Keep P1 connected. Add a second driver and repeat, then try four. Start a fresh check for each group. The drivers stay connected between checks.
5. Choose **Home → Reports** and open the matching session type. Compare the checks at the top of the report. [The hardware checklist](docs/FIRST-DRIVE.md#four-driver-trial-after-both-single-vehicle-checks) includes disconnect and reconnect checks.

![One car and three trucks in a simulated driver check](docs/driver-check.png)

**Sent / Read** compares the last speed written with the latest vehicle speed in mm/s. **Brakes** counts L2 stop commands from a positive target. **Lanes** compares requested lanes later seen in an optical reading with completed lane writes. **Fixes** counts position reports. **Max gap** measures the longest wait for a position reading while requesting motion.

**All on throttle** adds the time when every selected vehicle had a positive speed command. **Reporting** counts vehicles that supplied at least one position reading during that time. Check the gaps and losses too. The final stop count shows how many stop commands the Mac wrote. Confirm actual stopping and steering by eye.

## Collect calibration data

On Home, choose **Calibration**, select **Real cars** or **Simulator** and click **Open calibration**. Complete the [track check](#check-the-track) to reach Run settings. Each session has its own recording.

**Cars keep moving when you switch apps during a calibration run.** Use **Command-Tab** on Mac. Minimizing the window can trigger an input timeout. Keep watching the track. Use **Options** or **L2** on a connected controller to stop from the background. To use **Space** or **Stop**, switch back to Trackside first.

### Data collection

Select **Data collection** for repeated loops at a single target. Connect one vehicle, choose **800–1,500 mm/s** in 50 mm/s increments, place it just before the stripe and choose **Review run → Start run**. The car accelerates directly toward the selected target. There is no lap target or automatic speed increase.

Trackside logs suspect wheel readings, missed stripes and suggested corrections while the vehicle keeps driving. Use **Mark P1** or your player number on each observed return to the stripe. Stop the run with **Options**, **L2**, **Space** or **Stop**. Stay with the car. A four-minute limit and independent checks for track loss, stale positions, controller input, battery, connection and recording problems remain active.

Return **Home** to export `telemetry.csv` alongside the other analysis files. **Reports** shows candidate laps and flags. These runs never change a speed profile. See the [collection guide](docs/CALIBRATION.md#data-collection) for a repeatable test and the CSV fields.

### Progressive speed test

Choose **Progressive** in Run settings. Connect one vehicle and place it just before the start stripe. Select a ceiling of **800**, **1,000**, **1,200** (default), **1,400** or **1,500 mm/s**. Clear the track and surrounding area. Choose **Review run**, verify the car and plan, then **Start run**. Stay at the controls and press **Space**, **Options** or **L2** if the car slides or leaves the track.

Trackside starts at **800 mm/s** and adds **50 mm/s per verified lap**. If the vehicle drifts into an adjacent lane, Trackside adopts the confirmed lane and holds the current target for a clean repeat lap. A second unsettled lap at that target, a jump across multiple lanes, track loss, a tracking or control fault, or completion of the ceiling lap requests a stop. Verify the physical stop before touching the vehicle. The [performance profile](docs/CALIBRATION.md#progressive-speed-test) keeps completed laps, repeats and interrupted attempts separately. Race and turbo settings stay unchanged.

The live marker follows the car’s lateral position in millimetres from the centre of the track. Positive is to the driver’s right. **LANE 2→3?** means Trackside is checking a possible lane change. The marker can move within a lane while the confirmed lane stays the same. Grid alignment and multi-vehicle calibration still require each vehicle to stay in its own lane.

If high speed causes missed curve codes, Trackside compares wheel travel with an earlier verified lap by the same car in that run. It learns individual curves from direct readings and reuses calibration data for that vehicle, firmware, layout and lane. Recovery requires independent readings on a straight and at the stripe. A missing confirmation stops the test. See the [scoring rules](REFERENCES.md#scoring) for the limits.

![Progressive calibration and saved simulator results for Ground Shock](docs/progressive.png)

### Fixed-speed calibration

![Fixed-speed settings for a simulated vehicle](docs/calibration-settings.png)

1. Set **Laps per car** (1–20) and **Speed** (200–300 mm/s). Drag the sliders or use the − and + buttons for single steps. **Restore defaults** selects five laps at 300 mm/s.
2. Place one car before the stripe. If it is not already connected, click **Find cars**, select it in the garage and click **Connect P1**. Confirm its lights. Connecting leaves the motors disarmed.
3. Click **Review run**. Check the settings, vehicles and starting positions. **Back** lets you edit them. Clear the track. **Start run** sends the movement request to every connected car. Even a solo test uses the confirmed track.
4. Click **Mark P1** or tap **1** each time the car returns to the stripe. Skip the initial departure. Your observations are independent of the detector.
5. Each vehicle receives a stop request at its target. **Stop** or **Space** requests a stop for everyone. Verify a physical stop before touching a car. **New test** keeps your settings for another trial. Click **Home** to export the analysis, then open **Reports** to read it.

![Simulated Big Bang on a three-lap calibration run](docs/calibration.png)

The [calibration guide](docs/CALIBRATION.md) covers multiple cars, controller buttons, timing limits, repeatable trials and interpreting the exported data.

## Start a race from the line

Choose **Race → Real cars** or **Race → Simulator**, set **Scored laps** and click **Open race lobby**. For a first practice race, choose **Simulator**, **Keyboard P1** and one scored lap.

### One scout for the whole grid

1. Set up a flat loop with one start straight and ordinary straights and curves. Omit jumps, Power Zones, crossings and bridges. Try one car first.
2. Complete the [track check](#check-the-track). One confirmed map works for every driver, including drivers who join later. Rematches keep the same map.
3. If you reused the map, press **Triangle** or **S** to find vehicles. Select one with the D-pad and press **Cross** to connect. Wait for Ready. The keyboard simulator connects its first vehicle automatically.

### Line up and start

#### Two drivers

**Press L3** by clicking the left stick on either controller. Its badge lights up on Home or its player card highlights for two seconds in the lobby. Supported pads also vibrate briefly and use the player's color on the light bar. Trackside assigns **P1 mint**, **P2 blue**, **P3 amber** and **P4 purple**. The on-screen numbers work even if the controller has no adjustable light.

The lowest-numbered connected pad carries the **Menu** label and controls shared settings, vehicle discovery, track checks and **Share**. If that controller disconnects, the next pad takes over the menu and keeps its number. In the simulator choose **Controllers only** for the same numbering as a real race. **Keyboard P1** reserves the first slot for the keyboard.

![Two separate player cards and garage cursors for Thermo and Skull](docs/two-player-garage.png)

After the track check, the menu driver presses **△** to find cars. Each driver uses **D-pad up/down** to move their own outlined badge and **✕** to connect. A solid badge means that driver has claimed the car. If both highlight the same car, the first to connect gets it. The other driver can keep browsing. Press **○** to release your own car in the lobby. During the race each card shows its own R2, L2 and turbo status. **Options** on either controller stops everyone.

With two controllers in Race, Trackside always runs a formation lap, regardless of the Home setting. Each driver connects a different car. Leave both cars on the verified loop in the scan direction with room to move. They can start on different pieces. There is no need to stage them at the stripe.

1. Check that both player cards show the correct cars. Clear the track and release both triggers. Each driver presses **✕** to ready up. **The second ready press starts both cars.**
2. Trackside randomly assigns **lanes 2 and 3**. The cars find the stripe, complete one full unscored lap and brake at the line. Trackside coordinates lane changes and checks each car’s optical position and stop. Stay clear even if one car has stopped.
3. The lights go **red → yellow → green**. Both cars stay stopped for 1.5 seconds of red and 1.5 seconds of yellow. Hold **R2** during the lights to launch on green, or release it before green to stay stopped. The current trigger position controls acceleration. Both scores start at zero.

![Both drivers holding R2 on yellow while their cars stay stopped](docs/countdown.png)

**If the start or race stops**, check the reason on the **Retry** screen. The verified map and both connected cars stay selected. Once both are stationary and the loop is clear, release the triggers and press **✕** on each controller. This starts a new formation lap and race with a fresh lane draw. There is no manual grid confirmation. **□** cannot request a scan on this screen. If the layout actually changed, press **Options** or **Space** to return to the lobby and select **Rescan track**. A disconnected car must reconnect.

![Retry keeps the map, both cars and the stop reason visible while drivers ready up](docs/two-player-retry.png)

Keep **L2** released through the lights. **Options** or **Space** stops everyone. See the [two-driver test](docs/FIRST-DRIVE.md#two-driver-race) for a hardware trial.

#### One, three or four drivers

Choose a start method in the Race menu or in the lobby before anyone is ready. Use the on-screen buttons, **L1** or **L** to switch in the lobby.

![Race lobby with one shared map and the two start methods](docs/lineup-settings.png)

| Method | Placement and movement |
| --- | --- |
| **Quick Lineup** (default) | Place vehicles in separate lanes on the mapped loop, facing the scan direction. Give each one room to approach the stripe. A vehicle already reporting the stripe holds for a visual check. |
| **Formation Lap** | Place every vehicle just before the stripe in its own lane. Everyone drives one unscored circuit and brakes on the final approach. |

![Quick Lineup with one simulated car holding and three approaching the stripe](docs/quick-lineup.png)

1. Connect one vehicle per player. Leave enough room for truck trailers. Check that all lanes are clear. Release both triggers. Each driver presses **Cross** to mark ready. Press again to withdraw while waiting. **The last ready press starts automatic lineup**, including for a single player. Use **Return** in keyboard practice.
2. Watch the player cards. Repeated track codes can delay a precise location. If Quick Lineup cannot verify the route, Trackside requests a stop, clears readiness and selects Formation Lap. Check the layout, restage at the stripe and ready up again. Changing modes never restarts the motors by itself.
3. Verify that every vehicle has physically stopped before touching the track. Align each front bumper at the near edge of the stripe in its indicated lane by hand if needed. Each driver presses **Cross** to confirm. Conflicting position or lane readings block the countdown. If needed, press **Space**, check placement and retry. The simulator confirms the grid automatically.
4. Watch for **red → yellow → green**. You can hold **R2** or **Up** during the countdown. The car responds only on green. The initial departure scores zero.

**Finishing a race** — The first verified finisher triggers a stop request for everyone. An unresolved final crossing puts the race in **Review**. Press **✕** after a win to return to the lobby with the same map. Two drivers get a fresh lane draw when both are ready again.

**Passing after GO** — Tap D-pad left or right while moving to change lanes. You can use the same lane as another driver with room between you, switch back after passing, or finish in a different lane. A pass or drift across the stripe still counts when the car completes the mapped course and confirms the crossing. The lane number helps you steer. A change in lane alone earns no progress.

**Options or Space requests a stop for everyone.** L2 also cancels scanning and automatic lineup. During racing L2 brakes only your own vehicle. A stop request cannot guarantee a physical stop after a radio disconnect. Watch all vehicles and wait for them to stop.

### Fine-tune bumper alignment

Trackside uses the first optical mark on the final approach to estimate when to brake. The initial **45 mm** setting targets the reader that far before the 34/33 boundary, allowing for the front of the vehicle. The camera cannot measure the bumper directly. The map shows the intended grid. Always check the physical position.

Select a connected player's card in the race lobby before anyone is ready. For races with a manual confirmation step, you can also adjust in Lineup after all cars stop. Each press changes that vehicle's **next** lineup by 5 mm. The setting stays with the vehicle across restarts on this Mac.

| Front bumper position | Control |
| --- | --- |
| Over the stripe | **Earlier** or D-pad left increases the offset. |
| Short of the stripe | **Later** or D-pad right decreases it. |

For example, if the bumper sits about 10 mm over the stripe, try **Earlier** twice. The adjustment range is 10–90 mm. It changes the braking estimate without moving the parked car.

Trackside never backs up to correct a stop. If the first code arrives late, the car may already be over the stripe. A scan also needs to cross the boundary to verify the layout. Once stationary, reposition the scout before a Quick Lineup if needed. At GO the first departure remains unscored.

![Simulated five-lap race on a measured six-piece oval](docs/race-map.png)

The numbers locate players on the map. Gray markers during driving indicate the last known position. Movement between codes is estimated for display. Each lap requires the ordered course and evidence at the line. Recovered laps use extra sensor evidence when a printed code is missing. Finish timing depends on Bluetooth delivery, so check close results against the log.

### When a track reading drops out

Trackside can sometimes recover while the car is still moving. A missing optical reading and a vehicle reporting that it has lost the track are different events. Keep watching the cars and press **Options** or **Space** if one leaves the track or a collision looks likely.

- **Quick Lineup** starts its two-second timer when it requests movement. A plausible wheel exit with an on-track status can allow up to half a second more at 180 mm/s for the first code. Later, one missed ordinary section can be bridged if its position was unambiguous and its wheel distances match the map. The next optical reading must agree.
- **Racing** can slow a car to a target of at most 180 mm/s when the wheels confirm progress over a missed ordinary section. Lane changes pause. A fresh matching code returns control to the current trigger input. The race stops if the gap exceeds 2.5 seconds. Without supporting evidence, the usual two-second limit applies.
- **Finding stripe** means Trackside has recent on-track readings but cannot verify this driver's current lap. Keep driving. Only that car drops turbo and slows to at most 500 mm/s until two forward readings confirm progress. Both drivers keep their completed laps. The affected driver's next stripe starts a fresh lap and awards no point. A lost connection, explicit track loss or failed recovery still stops the race.
- **Free drive** allows a repeated parked status during initial pickup for up to 0.6 seconds from the first throttle request. A change from on-track to off-track, an explicit loss of localization or a disconnect still triggers a stop. After a stop, check placement and re-arm.
- **LOW BATTERY** comes from the car's status message. Charge that vehicle before troubleshooting further. Compare attempts in **Reports** and use the same lane and starting position for each test.

## Analyze a saved drive

Choose **Reports → Real cars → View reports** for hardware or **Reports → Simulator → View reports** for practice. Trackside opens the latest session with a vehicle claim, including unsuccessful attempts. Use **Older** and **Newer** to browse all sessions, including empty lobbies. Use **Page up / Page down** to read long reports. Select **Track map** when available to see the reconstructed circuit and crossing evidence.

For a separate image or data export, substitute the actual CSV filename and a new output name.

```sh
./Trackside.command --report logs/trial.csv --map-output logs/trial-map.png
./Trackside.command --report logs/trial.csv --analysis-output logs/trial-analysis
```

Reports run offline. The text includes all vehicles, the ordered track, elapsed line and confirmation times, and crossings held for review. The PNG shows the vehicle with the most supported circuits. Older free-drive captures without a saved map need a complete clean circuit starting at the start straight to establish the map. Scan and lineup stops are excluded from circuit counts. Practice circuits are shown separately from any race result.

## Controls

Trackside shows the four face buttons as colored symbols in circles. Look for a blue × (Cross), green △ (Triangle), pink □ (Square) and red ○ (Circle).

![Race lobby prompts with all four controller symbols](docs/controller-prompts.png)

| Action | DualShock 4 | Keyboard |
| --- | --- | --- |
| Identify your player and color | L3 (click left stick) | |
| Find nearby vehicles | Triangle on the Menu pad | S |
| Switch lineup method before anyone is ready (one, three or four drivers) | L1 | L |
| Accept the displayed track | Cross | Return |
| Review a track scan, then start movement | Square, then Cross | T, then Return in keyboard practice or Calibration |
| Select an available vehicle | D-pad up / down | Up / Down in demo |
| Connect and flash lights | Cross | Return in demo |
| Open or close Driver check in Free drive | R1 | D |
| Start recording a driver check while stopped | L1 | C |
| Enable driving after Ready | Cross with triggers released | Return with arrows released in demo |
| Accelerate / brake | R2 / L2 | Up / Down in demo |
| [Turbo for overtaking](#turbo-for-overtaking) | Hold R2 and tap □ | Hold Up and tap B in demo |
| Change one lane | Tap D-pad left / right | Left / Right in demo |
| Stop and disarm all | Options | Space |
| Release this vehicle | Circle | Backspace in demo |
| Return Home during a session | Share on the Menu pad | Esc |
| Full screen | | F |

Click a player card to inspect that driver. Each pad always controls its own vehicle, even when a different card is selected. Scan again after everyone releases their vehicle. Two vehicles with the same name have distinct local device IDs. The last six characters appear in the garage while unclaimed. A flash helps identify the selected model. Unknown models may appear as **Overdrive**.

## What this build covers

- BLE discovery, firmware handshake, requested light flash, battery voltage, measured speed, position report count, piece ID and lane estimate. Live scans show nearby devices only. A persistent registry of your 11 vehicles is a later step.
- R2 uses a 7% dead zone and scales to the selected [top speed](#choose-a-driving-speed). L2 above the dead zone requests zero speed with stronger deceleration and takes priority over R2. Release R2 before lifting L2 to stay stopped.
- A lane change needs forward motion and a recent optical reading on a supported piece. Wait for the car to settle between taps. Unsupported pieces, missing direction data and track edges inhibit changes.
- One connection at a time during setup, then up to four simultaneous control sessions. One pad per vehicle. Unplugging an assigned controller, losing a link, a stalled input loop or missing position updates under throttle requests a stop for reachable vehicles. Switching apps also requests a stop during track scans, lineup, races, driver checks and free drive.
- Each driving session creates a timestamped CSV under `logs/`. Hardware logs start with `drive-` and simulations with `demo-`. **Reports** summarizes firmware, voltage, report gaps, speed writes, lane requests and disconnects. A completed write shows what the Mac sent. Confirm the physical response by observation.

**Validation** — A wired DualShock 4 and Ground Shock responded on Apple Silicon. Big Bang, Nuke and Guardian logs provided optical and wheel reports for a six-piece oval. Its replay exercises missed readings and repeated IDs. Virtual controllers and simulated vehicles exercised one, two and four drivers, including braking, steering and controller removal. A separate test drops one simulated vehicle link. The higher speed settings, physical stopping distance, full race, truck calibration, four concurrent BLE links and 2015 Intel Mac with TV still need hands-on trials.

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
