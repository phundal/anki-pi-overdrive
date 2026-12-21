# Supervised autonomous calibration

Use this mode to measure optical dropouts, compare the track layout with the observed sequence and check each detected return against a physical crossing. Use a flat loop with one start straight and ordinary straights and curves. Start with one car. Keep people, pets and loose objects clear and stay at the Mac throughout.

## Run a repeatable trial

Open **Trackside.command** and select **Calibration**. Choose **Simulator** to practice or **Real cars** to use Bluetooth. Click **Open calibration**. To switch, return **Home** and choose the other option. Trackside releases vehicles and starts a fresh recording when you reopen calibration. Real and simulated vehicles have separate saved maps. Your calibration settings carry over between sessions. Opening the app fresh restores five laps at 300 mm/s.

Complete the [track check](../README.md#check-the-track) before setting up any test. If the map matches the loop and direction, select **Use this track**. Otherwise scan with one scout, check the displayed circuit and confirm it. The scan is recorded separately from the test.

![Calibration controls and a connected simulated vehicle](calibration-settings.png)

1. Use the two sliders or the − and + buttons to set the lap target and speed. For keyboard or controller adjustment, select a setting with **Tab** or **L1** and press Left or Right. The settings apply to all connected vehicles.
2. Keep the scout connected or click **Find cars**, select a car in the garage and click **Connect P1**. Check its lights. Place the car in one lane on the approach half of the start straight, leaving room to read code 34 before 33.
3. Click **Review run**. Use **Back** to edit the settings. Confirm the track is clear. **Start run** sends the movement request. The settings are locked during motion. While the display says **Finding start line**, skip the first crossing. An inconsistent reading can end the test early. The evidence remains in the log.
4. Click **Mark P1** or press **1** as the car's nose returns to the stripe. Marks are optional and do not affect speed or scoring. The last mark is accepted for two seconds after final confirmation.
5. Wait for all cars to stop. Click **New test** to change settings or repeat the run. Stage the cars again before a repeat. Click **Home**, press **Esc** or use **Share** to export the analysis. **Stop** or **Space** requests a stop for all vehicles. A vehicle that loses its radio link may keep moving. Verify a physical stop before reaching onto the track.

The keyboard shortcuts are **S** to find cars, **Up / Down** to choose, **Return** to connect, **C** to review and **Return** again to start.

**Switching apps during a run** leaves all three calibration modes running. The cars keep moving, progressive targets still increase after verified laps and Trackside keeps recording. Stay with the track. Use **Options** or **L2** on a connected controller to request a stop from the background. Switch back to Trackside to use **Space**, click **Stop**, mark a crossing or start another test. Switching apps during a track scan still stops the scout.

On a Mac, use **Command-Tab** and leave the Trackside window open. Minimizing the window can pause input processing long enough to trigger the 0.4-second input timeout. If you see **Input stalled**, check that the car stopped before setting up a new run.

Fixed-speed runs can request 1–20 laps at 200–300 mm/s. Fixed-speed and progressive tests use confirmed laps, so a missed detection may mean additional travel. Both request a stop after 240 seconds total, 45 seconds without a completed lap, six seconds without a new boundary or two seconds without a position report. Stale controls, a disconnected assigned controller, a lost vehicle, rejected geometry, shared lanes and recording failure interrupt the test. After an interruption check the track and the log. A fresh setup and confirmation are required.

### Startup readings

Big Bang can repeat the same parked status during initial motion. When this happens, Trackside requires an on-track status or optical fix within 0.6 seconds of starting. A change from on-track to off-track, a charger indication or an explicit loss of localization still requests an immediate stop.

The first wheel reading can include travel from before a stop. An optical 33 followed by a full straight on the first exit can establish the departure. Later crossings require the normal ordered sections. A short exit alone never earns a lap. If the car stops during acquisition, check the placement and clean the reader and track before a fresh trial.

## Data collection

Use this mode to see what happens **after** an ambiguous wheel report or missed stripe. One vehicle holds one target. The navigator runs in observation mode. It can flag a problem, lose its place on the map and reacquire at the next optical 33. It cannot steer, lower the speed, increase the speed or end the run based on lap evidence. Each run has its own temporary tracking history. Candidate laps do not contribute to scoring or the saved performance profile.

1. Confirm the map, select **Data collection** or cycle modes with **P** or **R3**, then connect one vehicle. Use the slider, − / + or Left / Right to select a target from 800 to 1,500 mm/s in steps of 50. The initial selection is 800. Choose a speed the vehicle has already handled on this layout.
2. Place it in a clear lane just before the stripe. Verify the target on **Review run**. **Start run** requests that speed immediately. There is no progressive warm-up. Watch the car and stop if it slides or comes off the track.
3. Skip the initial departure. On every physical return, press the player's number, click **Mark P1** for player one or press **×** on the assigned controller. Mark the crossing even if the screen misses it. Marks supply an independent observation and never change motion.
4. Stop with **Options**, **L2**, **Space** or **Stop**. Confirm that the vehicle has stopped. Choose **Home** to export the files and **Reports** to read the session. Keep the vehicle, track, direction and starting lane the same when comparing two speeds. Try 10 observed returns per run and repeat at the same speed before changing one variable.

The lap and boundary timeouts do not apply to collection. The 240-second session limit, two-second usable optical position timeout, brake and input checks, link checks, low battery, charger, explicit track loss and recording failure still request a stop. A dropped radio link can prevent delivery of a stop command.

In `telemetry.csv`, compare `mark` with `candidate` and inspect the readings immediately before and after `would_stop` or `would_assist`. These event rows preserve the live detector's decisions. The `replay_event` column on position and boundary rows records what the current software would decide when replaying that session. Compare by time to check a revised detector against the same drive. The `split_cm` column is left wheel travel minus right wheel travel. A blank map slot means the detector cannot place the car confidently. The original session CSV retains raw radio packets.

## Progressive speed test

1. Confirm the track, choose **Progressive** in Run settings or press **P** or **R3**. Use the garage to connect one vehicle. Release any extra vehicles first. Place only the test vehicle at the stripe in a clear lane.
2. Pick a ceiling with the mouse or Left / Right. The first lap requests 800 mm/s. Each verified return adds 50 mm/s. The choices are 800 (1 lap), 1,000 (5), 1,200 (9, default), 1,400 (13) and 1,500 mm/s (15). The 1,400 option finishes at the turbo target. For a first physical run, try 800. The simulator can test the sequence but cannot predict real traction.
3. Select **Review run** or press **C** or **R1**. Check the route, vehicle and maximum target. With the triggers released, select **Start run**, **Return** or **×**. The starting departure, manual marks and elapsed time never raise the target.
4. Watch the car and the current target, measured speed and verified lap count. Press **Space**, **Options** or **L2** to stop. Progressive mode stops on the first explicit track loss, including a repeated parked status during motion. A jump across multiple lanes or a low battery report also ends the run. A missed code or a lost Bluetooth link can interrupt a run even if the car is physically on the track. Watch for a physical stop and never rely on the radio alone.
5. Choose **New test** after a completed run. An interrupted run returns to settings. Select the vehicle to see the best qualifying target and the counts at the normal and turbo targets of 1,000 and 1,400 mm/s for this layout. A qualifying lap has a verified crossing, at least three position reports after the speed command was written and a median reported speed within 5% of the target. A single qualifying lap does not establish reliable race or turbo performance. Repeat the test and examine the gaps, missed pieces and stopping behavior before considering higher settings.

The first lap still needs enough optical readings to establish a fresh reference. If Trackside reports too few optical checks, centre the car in its lane and check the reader and track before retrying. Earlier runs starting at 650 mm/s remain available in the vehicle profile and Reports.

**Restarting after a stop** works best with the reader far enough behind the stripe to read the approach. Try about 20 cm of space if the first code is missed. Trackside checks partial wheel readings against the stripe or the first mapped tile before it starts counting.

**Curve assist** can reduce speed when the car exits a known bend with an unusually large difference between wheel distances. For example, a 1,300 mm/s target drops to 1,100 mm/s. Trackside waits for two fresh, matching optical readings before restoring the original target. It leaves steering to the car. Missing confirmation, conflicting geometry, loss of localization or a brake request can still stop the run.

**Repeat after assist** means the car must complete a clean lap at the same target before the next increase. Trackside allows one repeat per speed, shared with lane drift. A second assisted or unstable lap ends the test. The profile keeps the reduced limit, map slot and wheel pair under `curve_assist` in the repeat or interrupted sample. These samples never qualify a speed or train the curve history. Reports mark assisted exits in `sections.csv` and count excluded crossings in `attempts.csv`.

**Repeat after drift** means the car changed lanes or its lane was still uncertain at the stripe. Trackside follows the new lane without sending a steering command. It keeps the speed constant for one more lap. If the repeat also ends with a lane change or unresolved reading, Trackside requests a stop. Mixed laps stay out of the verified results and curve training. The profile records them under `repeats`. Each speed sample includes the starting and ending lanes and minimum and maximum optical offsets in millimetres. The section export records the last optical offset, nearest lane and confirmed lane.

At high speed the car can miss printed curve codes. A lap labeled **mapped wheels + stripe** matched wheel travel from an earlier verified lap in this run, two distinct straight codes and the start-line readings. Trackside waits up to half a second for the returning stripe code before raising the target. If the approach code is also missing, **learned curves + stripe** requires all three straight codes, a close match to the learned travel for every curve, a normal approach exit and the returning stripe within 350 ms. If confirmation fails, the run stops and the current step remains incomplete. Track scans, lineup and fixed-speed calibration keep their usual checks.

Trackside learns each curve separately by vehicle, firmware, layout and lane. Keep the same lane across runs for the most useful comparison. The first laps build a reference automatically. Only directly confirmed laps contribute measured turns. High-speed recoveries and partial laps never train the detector. Older profiles without curve data still work. New progressive tests store the measurements in `curves_cm` alongside each qualifying lap. The four numbers in each sample are lane (1–4), map slot, left wheel travel and right wheel travel in centimetres.

The [speed-dependent curve check](../REFERENCES.md#scoring) allows a larger difference between wheels when measured speed reaches 1,050 mm/s and average travel still matches earlier laps. A populated `curve_mm_s` in `sections.csv` shows the wheel-based speed for a turn accepted by this check. The lap still needs optical confirmation at both 34 and 33.

After stopping, Trackside saves attempts locally in `.trackside/hardware-performance.json` or `.trackside/simulator-performance.json`. It separates vehicles by their full device ID on this Mac, including cars with identical names. Each run records the layout, firmware, starting battery reading when available, ceiling, completed steps, stop reason and any incomplete step. Each step includes requested and written targets, median and peak reported speeds, position count, longest gap, lane and elapsed time. A completed step also records the crossing evidence and missed sections. The profile summary only uses matching layouts. Changing tracks or stopping early preserves earlier results.

## Multiple vehicles

Find all vehicles upfront. Use only the selected scout on the track during a scan. The scan uses a 300 mm/s cruise and 180 mm/s approach, requests a stop at the stripe and records no test lap. Race, Free drive and Calibration reuse the same map across restarts. Choose **Track map → Rescan track** if the layout or direction changes. A failed scan leaves the last verified map in place.

In **Fixed speed**, click a player card or press **1–4** to choose a slot. Select and connect one vehicle per slot. Place vehicles in distinct lanes at the stripe and allow room for trailers. Calibration holds the current lane and ignores steering and throttle commands. It cannot verify lane separation until each vehicle reports a position. Every connected vehicle joins when you click **Review run** and **Start run**. Each stops independently at its own target.

During the run, **1–4** mark crossings for the corresponding cars. **M** marks the selected vehicle. Use separate observers for simultaneous crossings where possible. Click **Release** or use Backspace to release the selected vehicle in the lobby.

A wired DualShock 4 can also operate its player slot. Press Triangle to discover, D-pad up/down to choose, Cross to connect, Square to prepare a separate scan or R1 to prepare a calibration. Cross confirms movement during setup and records observations during sampling. L2 or Options stops the run. The Mac keyboard remains available.

## Read the evidence

Each hardware session saves a raw `logs/drive-*.csv`. Simulation uses `logs/demo-*.csv`. From Home, choose **Reports**, select the same vehicle source and click **View reports**. Exiting calibration also creates a folder ending in `-analysis` alongside the log.

| File | What to check |
| --- | --- |
| `attempts.csv` | One row per armed vehicle per attempt, including failed scans and runs with zero fixes. Shows the start, end, first readings, lap count, excluded mixed laps and stop reason. Setup canceled before arming appears only in the raw log. |
| `summary.txt` | Per-car firmware, live and replay counts, stop reason, speed, gaps, crossing evidence, matched observations and wheel measurements by route slot. |
| `telemetry.csv` | Data collection only. Session and run times, commanded and reported speeds, optical codes, raw and confirmed lanes, offsets, gaps, wheel travel, battery and track status, observer marks and detector decisions. |
| `laps.csv` | Session-relative crossing time, interval since the previous crossing, confirmation delay and signed observer timing error. A positive value means the key press was later. The interval is blank if there was no previous crossing. A repeat is timed from the excluded crossing. Progressive runs include starting and ending lanes and the range of optical offsets. |
| `sections.csv` | Route slot, expected and observed optical ID, number of fixes, final location, confirmed lane, nearest lane, optical offset, flags, speed, wheel travel in cm and rejected observations. First exits can be partial and are excluded from slot averages. |
| `track.png` | Route and sample evidence from the vehicle with the most supported circuits, available when a map was reconstructed. |

Filter the CSV files by vehicle tag, run and phase. **Sampling** identifies fixed-speed trials. **Progressive** adds the ceiling, last verified target and interrupted target to `attempts.csv` and per-lap speed and position statistics to `laps.csv`. A separate scan is labeled **Scanning**. A repeated printed ID can belong to different physical positions. Compare by slot. Slot 0 is the departure half of the start straight. The final slot is the approach half. An empty expected ID means the route was still being learned or the car was looking for the start. A blank observed ID with zero fixes flags a section with wheel data alone.

Each mark pairs with at most one detected line time within 1.25 seconds, prioritizing the nearest pair. The timing window is a starting assumption for observer reaction time. Inspect unmatched times before treating them as detector errors. A missed key press or an extra tap also creates a mismatch. Confirmation delay measures how long Trackside waited for supporting data after the approach boundary. It can exceed the observer's reaction time.

For a baseline, repeat with the same vehicle and lane at 250 and 300 mm/s. Then hold speed fixed and change only the lane, vehicle or track. Compare missing IDs by slot, wheel travel on turns, confirmation delay and observer agreement. Keep raw CSVs for replay after tuning. The app leaves detector thresholds unchanged.

To regenerate data from a saved recording, choose a fresh output directory. This also works for older free-drive logs without observer marks.

```sh
./Trackside.command --report logs/trial.csv --analysis-output logs/trial-review
```
