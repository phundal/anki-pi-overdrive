# Supervised autonomous calibration

Use this mode to measure optical dropouts, compare the track layout with the observed sequence and check each detected return against a physical crossing. Use a flat loop with one start straight and ordinary straights and curves. Start with one car. Keep people, pets and loose objects clear and stay at the Mac throughout.

## Run a repeatable trial

Double-click **Calibrate.command** for five laps at 300 mm/s. Run these commands from the project folder to change the settings. The first command uses simulation. The second opens the Bluetooth console and waits for your input.

```sh
./Calibrate.command --demo --laps 3 --speed 250
./Calibrate.command --laps 5 --speed 250
```

1. Press **S** to find awake vehicles. Select a vehicle in P1 with Up / Down. Press Return and check its lights. Place it in a single lane on the approach half of the start straight with room to read code 34 before 33.
2. Press **C** to review the number of cars, lap target and speed. Confirm the track is clear. **Return sends the movement request.** The first solo run can pick up the stripe from a partial circuit. While the display says **Finding start line**, allow the car to reach the stripe. The partial circuit earns zero laps. The first full lap builds the map. An inconsistent reading can end the test early. The evidence remains in the log.
3. Tap **1** on each return of P1's nose to the stripe. Use the physical stripe as your reference and skip the initial departure. Try to mark every return. Marks are optional. They cannot steer, stop, advance or correct the detector. They are accepted for two seconds after the final confirmation so you can label the finish.
4. Wait for the car to stop. Press Return to go back to the lobby. Stage the car again before a repeat. Esc closes the session and exports the analysis. **Space** requests a stop for every vehicle. A vehicle that loses its radio link may keep moving. Verify a physical stop before reaching onto the track.

Each run can request 1–20 laps at 200–300 mm/s. The target uses confirmed laps, so a missed detection may mean additional travel. Trackside also requests a stop after 240 seconds total, 45 seconds without a completed lap, six seconds without a new boundary or two seconds without a position report. Loss of window focus, stale controls, a disconnected assigned controller, a lost vehicle, rejected geometry, shared lanes and recording failure interrupt the test. After an interruption check the track and the log. A fresh setup and confirmation are required.

### Startup readings

Big Bang can repeat the same parked status during initial motion. When this happens, Trackside requires an on-track status or optical fix within 0.6 seconds of starting. A change from on-track to off-track, a charger indication or an explicit loss of localization still requests an immediate stop.

The first wheel reading can include travel from before a stop. An optical 33 followed by a full straight on the first exit can establish the departure. Later crossings require the normal ordered sections. A short exit alone never earns a lap. If the car stops during acquisition, check the placement and clean the reader and track before a fresh trial.

## Multiple vehicles

Scan for all vehicles upfront. Run a successful solo trial or use **T**, then **Return** with only the selected scout on the track for a separate scan. The scan uses the race scanner's 300 mm/s cruise and 180 mm/s approach, requests a stop at the stripe and records no test lap. Rescan if the layout changes. The map lasts for this session.

In the lobby, use **1–4** to choose a slot. Select and connect one vehicle per slot. Place vehicles in distinct lanes at the stripe and allow room for trailers. Calibration holds the current lane and ignores steering and throttle commands. It cannot verify lane separation until each vehicle reports a position. Every connected vehicle joins when you press **C** and **Return**. Each stops independently at its own target.

During the run, **1–4** mark crossings for the corresponding cars. **M** marks the selected vehicle. Use separate observers for simultaneous crossings where possible. Use Backspace to release the selected vehicle in the lobby.

A wired DualShock 4 can also operate its player slot. Press Triangle to discover, D-pad up/down to choose, Cross to connect, Square to prepare a separate scan or R1 to prepare a calibration. Cross confirms movement during setup and records observations during sampling. L2 or Options stops the run. The Mac keyboard remains available.

## Read the evidence

Each hardware session saves a raw `logs/drive-*.csv`. Simulation uses `logs/demo-*.csv`. On normal exit the adjacent folder ending in `-analysis` contains the following files.

| File | What to check |
| --- | --- |
| `attempts.csv` | One row per armed vehicle per attempt, including failed scans and runs with zero fixes. Shows the start, end, first readings, lap count and stop reason. Setup canceled before arming appears only in the raw log. |
| `summary.txt` | Per-car firmware, live and replay counts, stop reason, speed, gaps, crossing evidence, matched observations and wheel measurements by route slot. |
| `laps.csv` | Session-relative crossing time, interval since the previous crossing, confirmation delay and signed observer timing error. A positive value means the key press was later. The first interval is blank. |
| `sections.csv` | Route slot, expected and observed optical ID, number of fixes, final location, lane, flags, speed, wheel travel in cm and rejected observations. First exits can be partial and are excluded from slot averages. |
| `track.png` | Route and sample evidence from the vehicle with the most supported circuits, available when a map was reconstructed. |

Filter the CSV files by vehicle tag, run and phase. **Sampling** rows belong to the test. A separate scan is labeled **Scanning**. A repeated printed ID can belong to different physical positions. Compare by slot. Slot 0 is the departure half of the start straight. The final slot is the approach half. An empty expected ID means the route was still being learned or the car was looking for the start. A blank observed ID with zero fixes flags a section with wheel data alone.

Each mark pairs with at most one detected line time within 1.25 seconds, prioritizing the nearest pair. The timing window is a starting assumption for observer reaction time. Inspect unmatched times before treating them as detector errors. A missed key press or an extra tap also creates a mismatch. Confirmation delay measures how long Trackside waited for supporting data after the approach boundary. It can exceed the observer's reaction time.

For a baseline, repeat with the same vehicle and lane at 250 and 300 mm/s. Then hold speed fixed and change only the lane, vehicle or track. Compare missing IDs by slot, wheel travel on turns, confirmation delay and observer agreement. Keep raw CSVs for replay after tuning. The app leaves detector thresholds unchanged.

To regenerate data from a saved recording, choose a fresh output directory. This also works for older free-drive logs without observer marks.

```sh
./Trackside.command --report logs/trial.csv --analysis-output logs/trial-review
```
