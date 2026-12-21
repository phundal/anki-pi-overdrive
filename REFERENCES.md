# Protocol and hardware references

Trackside is an independent Python implementation. The public SDK and community projects below provide the message definitions, examples and calibration data used for development. The app does not need an Anki account, a phone, a cloud service or an original game asset.

## Vehicle communication

| Reference | Application here |
| --- | --- |
| [Anki Drive SDK programming guide](https://anki.github.io/drive-sdk/docs/programming-guide) and [protocol header](https://github.com/anki/drive-sdk/blob/master/include/ankidrive/protocol.h) | BLE services, length prefixes, little-endian message fields, notifications and motor commands. Overdrive firmware can differ from the original Drive SDK. |
| [Overdrive Arena](https://github.com/Leicas/overdrive-arena), [protocol definitions](https://github.com/Leicas/overdrive-arena/blob/main/anki/protocol.py) and [vehicle interface](https://github.com/Leicas/overdrive-arena/blob/main/anki/vehicle.py) | Hardware-tested examples for firmware 11866, model IDs, SDK mode, speed messages and track reports. The simulator uses 11866 as a fixture. |
| [Optical offset table](https://github.com/Leicas/overdrive-arena/blob/main/anki/data/offsetInfo.json) | Lane estimates use the row of the printed code and its parsing direction. The implementation computes the regular row pattern for supported pieces. It was checked against 516 nonnegative location entries across 13 piece IDs. Verify physical left/right on each vehicle. |
| [Anki Partydrive](https://github.com/MasterAirscrachDev/Anki-Partydrive/blob/main/OverdriveServer/CarSystem.cs) and [OpenOverdrive design](https://github.com/dschwen/OpenOverdrive/blob/main/DESIGN.md) | Later firmware may use a different speed packet. This build uses the standard five-byte speed payload and does not append the additional drive-without-localization byte. Record any 12385 / 12386 vehicles separately. |
| [IBM Overdrive example](https://github.com/IBM-Cloud/node-mqtt-for-anki-overdrive) | A precedent for a MacBook Pro using its built-in radio. Four active links on a particular 2015 Mac still need a physical trial. |

## Implementation details

The scanner looks for service `be15beef-6186-407e-8381-0bd89c4d8df4` or a matching manufacturer record. Trackside checks for the expected service and both characteristics before sending commands. It subscribes to `be15bee0…` and writes to `be15bee1…`. A firmware reply is required before a driver can arm.

Trackside gives Bleak eight seconds to connect within the twelve-second setup limit. This gives the macOS backend time to cancel a pending connection. A setup timeout requires a fresh user action. A disconnect during a scan ends the attempt and retains the previously confirmed map.

The program records incoming (`rx`) and outgoing (`tx`) packets as hexadecimal text. Log timestamps use elapsed seconds on the host. A write without response does not confirm delivery. Position messages are opcode `27` in hex. Their measured speeds are in millimetres per second. Raw offsets can contain a placeholder, so steering uses optical readings. The four nominal targets are −67.5, −22.5, +22.5 and +67.5 mm. Trackside blocks a change if the lane reading is over 0.8 seconds old.

The report counts zero-speed writes during setup and shutdown as well as braking. The gap metric measures intervals between position reports while positive speed has been requested. It includes time to the first reading and time from the last reading to a stop. The logs remain local and include the short vehicle tag, player number, input changes, packet contents and faults.

## Track mapping and timing

[Overdrive Arena’s protocol decoder](https://github.com/Leicas/overdrive-arena/blob/main/anki/protocol.py) documents the firmware 11866 transition packet. In a 16-byte `0x29` body, bytes 14 and 15 are left and right wheel travel in cm over the section just exited. The [track model](https://github.com/Leicas/overdrive-arena/blob/main/anki/track.py) places the finish boundary between codes 34 and 33. The two codes share one physical straight. The app uses the observed section lengths for the drawing.

The initial filters below reflect a single test oval and vehicle. They require further calibration for other vehicles, particularly trucks. The wheel difference is absolute, with larger right travel indicating a left turn.

| Section | Mean wheel travel in cm | Difference in cm |
| --- | --- | --- |
| Approach (34) | 30–38 | 0–3 |
| Departure (33) | 18–26 | 0–3 |
| Ordinary straight | 50–62 | 0–3 |
| Quarter turn | 29–58 | 5–13 |

Guardian reported 37/41 cm at two verified left turns that also read 37/42 cm. When following a mapped curve, Trackside accepts a 4 cm difference within the curve travel range only when the optical ID, orientation and turn direction agree with that mapped section. During a new scan, the same borderline wheel difference requires two distinct forward codes on the same curve and optical row. A single reading or a duplicated packet is insufficient. The full route must still close.

A scan anchors at 33 or an observed 34 followed by the short departure. The scanner can discard an initial partial circuit while looking for the stripe. The first exit may be short or include distance from before arming. A full straight (50–62 cm with up to 3 cm wheel difference) is accepted as a departure only at the very first exit with optical 33. Thereafter a scan requires regular tile IDs and matching wheel geometry. One transition advances one slot. Identical neighboring IDs stay distinct, and repeated optical fixes do not advance the slot. Each tile occupies a square cell. Reject overlap, an unsupported code, conflicting geometry or a return that fails to close at the original connector and heading. The display orientation is relative to the stripe.

### Lateral tracking

The printed rows give lateral position at 9 mm intervals. The display interpolates between consecutive positions over 120 ms. It shows the last known position during a gap. A positive offset is to the driver's right. For a quarter turn, a change in radius of 45 mm changes travel by about 71 mm. Trackside applies this correction to each wheel's reference distance using the observed offset at that section. A positive shift lengthens a left turn and shortens a right turn. Straight lengths stay the same.

The lane label stays put within 9 mm of a lane boundary. Farther into the adjacent lane, two distinct optical codes within 1.5 seconds confirm a change. After a D-pad command, one reading within 9 mm of the requested centre can confirm it for up to 1.2 seconds. Invalid fixes, track loss and gaps longer than two seconds reset the estimate. Lineup and multi-vehicle calibration use the nearest lane directly.

After GO, a race follows each vehicle through the ordered sections regardless of its starting lane. Drivers may pass, drift or return to a shared lane. A lane request alone supplies no evidence of travel. On a bend, the race detector averages lateral offsets at successive forward marks to estimate the radius. It uses lane-specific history only for bends with a consistent lane. A fully observed lap with passes between bends can establish an in-race reference when every bend has a known lane. These samples stay in memory for that race.

An unsettled or mixed-lane lap in progressive calibration cannot advance the target or train future laps. A verified crossing allows one more lap at the same target. A second unsettled lap at that speed stops the test. A jump across multiple lanes or a loss of tracking still stops the test immediately.

### Scoring

With a verified map, require the correct sequence of wheel sections and optical agreement wherever codes are available. The three standard checks below require optical IDs on at least half the ordinary sections. Only a full return earns a lap. The host timestamps the line at the approach exit. Confirmation may arrive later.

- **Optical** requires a matching 33 reading following the mapped approach exit.
- **Approach + wheels** requires a 34 reading and both short wheel sections in order when 33 is missed.
- **Wheel pair + next tile** requires both short sections and a timely matching optical fix on the first tile after the stripe when both codes are missed. Disarming clears pending evidence.

During progressive calibration and racing, **mapped wheels + stripe** can verify a fast lap with sparse curve readings or a 4–5 cm wheel difference at the approach. It requires an earlier full sequence with optical 34 and 33 from this vehicle during this run. Each section must match that reference within 4 cm per wheel after correcting for lateral position, except for turns that pass the speed-dependent check below. Up to four curve IDs may be missing, at most two in a row. At least one straight must have two distinct forward codes. The approach must average 30–38 cm with a fix in the last 450 ms and a reported speed of at least 700 mm/s. Wait up to 500 ms after the exit for optical 33. Missing or late confirmation stops the attempt. Recovered laps never become the reference.

In a race the forward codes on a straight may span rows, and a correctly oriented 33 can confirm the finish even during a lane change. Progressive calibration requires the same row on the straight and a stripe reading in the confirmed approach lane. Live scoring and replay use the same rules.

For a provisional curve, the turn direction must match the map, the car must report on-track with a settled lane and the last optical fix must be at most 1.25 seconds old. All provisional curves require a straight check and optical 34 and 33 confirmation. The following checks handle wider wheel differences.

- Thermo reported 35/49 cm on a curve it previously traversed at 36/48 cm. Both average 42 cm. A 14 cm difference can match at a reported speed of at least 850 mm/s when each wheel is within 2 cm of the current run's reference and the average is within 1 cm.
- Big Bang reported 35/49 cm against a 38/47 cm reference during acceleration. Its optical speed was 855 mm/s, its next speed reply was 817 mm/s and wheel travel over 479 ms implied 877 mm/s. With two or more samples for this lane and slot, a difference of 14–16 cm may match when it exceeds the typical difference by at most 7 cm. Each wheel must be within 4 cm of the current reference. Mean travel must be within 2 cm of the median of the recorded wheel-pair means. The per-wheel historical median allows 4 cm, plus half a centimetre for rounding if at least two actual pairs match within 4 cm per wheel.

The latest speed and the estimate from wheel travel must each reach 750 mm/s, with the estimate within 25% of optical speed. For the learned comparison, an optical speed of 750–799 mm/s requires all three forward codes on the last straight, a wheel estimate of at least 800 mm/s and agreement within 10%. Lower optical speeds cannot support that comparison.

**Speed-dependent curve detection** uses the lowest of the latest optical speed, current reported speed and mean wheel distance divided by time between boundaries. The highest must be within 12% of the lowest. At 1,050 mm/s the allowed wheel difference can reach 17 cm, rising to 18 cm at 1,150 mm/s. This requires an optical fix within one second, a settled lane and at least three direct samples for this lane and slot. A pass earlier in a race lap leaves later settled turns eligible. For that curve alone, the per-wheel limit rises to 6 cm against both the current reference and the historical medians. Average travel must stay within 2 cm of both the reference mean and the historical median of paired means. Big Bang's 57/39 cm right turn averaged 48 cm over 388 ms, consistent with the last optical speed of 1,199 mm/s.

Big Bang also reported 57/37 cm at the first bend after a straight. That 47 cm mean was within 0.5 cm of both its live and historical references. Immediately after a straight with all three forward codes, a difference up to 20 cm can pass with at least five direct samples, a fix within 600 ms, optical and current reported speeds of at least 1,150 mm/s and a wheel estimate of at least 1,100 mm/s. This tightens the mean travel tolerance to 1 cm and retains the 12% agreement and 6 cm per-wheel limits. The turn stays provisional until both line codes arrive.

**Learned curves + stripe** handles a sparse lap with no optical 34. It requires the ordinary reference checks above, normal turns matching the learned measurements for each turn's lane and all three codes in forward order on the last straight. The last fix must be within 1.55 seconds at 800 mm/s or faster, the latest speed at least 750 mm/s, and the approach exit must average 32–36 cm with at most 2 cm wheel difference. There is a 350 ms deadline for optical 33. The same race and calibration lane rules apply. A provisional curve disables this exception.

The detector keeps the most recent eight direct samples per lane and slot. Each sample requires a matching optical ID between two boundaries, ordinary wheel geometry and direct confirmation at 34 and 33. Only near-target progressive calibration laps supply samples to future sessions. These are matched by full device ID, firmware and exact layout. Session logs include the starting measurements as a `curve_seed` event so replay works independently of future profile updates. Every run still requires a fresh direct reference before recovery.

In those two modes, the initial unscored departure may include up to 30 cm of travel when the two wheels agree within 3 cm, optical 33 arrived within 250 ms and reported speed is at least 550 mm/s. Subsequent departures retain the ordinary wheel limits.

Progressive calibration also checks two restart patterns before the first optical fix. If the first unlabeled exit includes a whole straight (50–62 cm), it needs a matching optical 33 within 450 ms. A short first exit (1–29 cm) followed 250–550 ms later by an unlabeled departure (18–26 cm) needs the first mapped tile within 550 ms. The wheel readings on each exit must agree within 3 cm and the confirming code must report at least 500 mm/s in the mapped direction. Another boundary without that code stops the test. Neither pattern scores a crossing.

The dashboard interpolates within one section and grays out stale fixes. Projection and elapsed time never add laps. Pending evidence on another driver's final lap blocks an automatic winner. The number of confirmed circuits in a replay can include free driving. A verified scan supplies one shared map. The local snapshot includes each code, geometry and orientation. Each subsequent session records its starting map for independent replay after future rescans. Reconnects and disarms start new runs with no carried progress.

### Curve assist

Skull's first bend at a 1,300 mm/s target produced 53/35 cm. The 44 cm mean fit its earlier laps. Optical speed was 1,316 mm/s and wheel travel over 390 ms implied 1,129 mm/s. Those readings failed the full-speed check. Trackside can now make a single throttle correction per lap when the underlying path is still credible. The limits below are initial tuning values from the logs and simulator.

* Require a reference lap in this run, the mapped turn direction, a settled lane, no pending lane request and a fix within 1.1 seconds. The wheel difference must grow by at least 4 cm over the median for that vehicle, firmware, lane and slot. Mean travel must match both the adjusted reference and historical median within 2.5 cm. Each wheel must be within 8 cm of the adjusted reference.
* A split of 13–22 cm can prompt manual assistance. Progressive tests retain full speed for already accepted exits and only consider assistance for splits of 14–22 cm. Above 18 cm require at least four samples, at least 1,100 mm/s optical speed and a reference mean within 1 cm. An unread turn requires two samples and a preceding straight with all three codes.
* The three speeds normally agree within 20% of the lowest, with at most 85 ms difference between reported and expected traversal times. In Race only, the throttle cut allows up to 25% for an unread bend after a fully read straight with three matching historical samples, a wheel split of at most 18 cm and mean travel within 2 cm of the reference. The 85 ms check still applies. The minimum is 550 mm/s for a directly observed turn and 680 mm/s otherwise.
* Reduce the limit to about 85%, rounded to the normal command steps. Require two forward optical fixes. In a race these can span lanes if they advance to a new mapped section or more than a quarter of the way along the same section. Other modes require both in the same lane within one printed row of the original offset. The initial deadline is the earlier of 1.25 seconds after the suspect exit and two seconds from the preceding fix. At most one additional unread, matching curve is allowed. The lap still needs optical 34 and 33. Below 700 mm/s require every section to have been read.

Race uses the same deadline in the navigator and Bluetooth writer. When a partial lap is discarded, the initial deadline is the earlier of 1.5 seconds from the error and two seconds from the last optical fix. For both kinds of race recovery, the first valid optical fix before the deadline can extend it once to 1.25 seconds after that fix. A full straight at the 500 mm/s recovery cap takes 1.12 seconds. The log records this extension as `curve_progress`. A repeat, wheel exit or Bluetooth ping cannot grant more time. The first 33 during reacquisition counts as one observation even though it also starts the next lap. Free drive and calibration keep their original deadlines.

The 120 ms boundary filter accepts a closely spaced departure at 110–120 ms only with a confirmed approach, an intervening optical 33, at least 1,100 mm/s reported speed and a 20–24 cm mean with at most 2 cm wheel difference. Skull recorded 119.958 ms and 22/22 cm. This departure never adds another lap.

### Brief gaps in position reports

The [Anki SDK](https://github.com/anki/drive-sdk/blob/master/include/ankidrive/protocol.h) distinguishes a localization update from an explicit vehicle delocalization. The [Overdrive decoder](https://github.com/Leicas/overdrive-arena/blob/main/anki/protocol.py) also identifies the on-track, charger and low-battery fields in a status report. A repeated parked status before the first fix can occur as the battery flags change. Manual throttle is capped at 180 mm/s during that wait. An explicit 0x2B or an on-track to off-track transition still requests an immediate stop.

The first Quick Lineup request for forward movement starts the optical clock after the stationary check. At most 0.5 seconds of extra time is allowed if the first wheel exit fits a mapped section, the car reports on-track and the target is at most 180 mm/s. A short exit such as Guardian’s 19/19 cm also requires an on-track status received since motion was requested. No position, grid stop or lap is inferred from that exit. A single subsequent missing ordinary section requires a unique map match and compatible wheels, with no additional time allowance. A track scan retains its two-second optical limit.

In a race, if a missed ordinary piece has a matching wheel exit and the next expected section is also ordinary, Trackside can reduce the target to at most 180 mm/s after 1.5 seconds without a code. Steering is suppressed during recovery. The deadline stays anchored to the last optical reading and never exceeds 2.5 seconds. Pings, battery reports and repeated exits cannot renew it. Session logs distinguish acquisition, slow recovery and successful reacquisition. No movement resumes automatically after a stop.

### Formation and lineup

Quick Lineup tracks all candidate sections matching the fresh optical code and orientation. Boundaries advance the candidates in order. The first wheel report can represent only part of a tile. Later wheel geometry must agree with the route. Ambiguous positions stay off the display until resolved. The controller waits up to 0.25 seconds for stationary reports, requests 180 mm/s while locating or approaching, and up to 500 mm/s when uniquely located elsewhere. A fresh initial 33 allows a hold at the stripe. Otherwise the stop requires an optical 34 and a straight approach exit, including a possible partial first exit. Missing position or boundary evidence stops the attempt. Selecting the formation fallback requires fresh driver readiness. Both methods use the same alignment checks and a new lap navigator at GO.

Scanning requests 300 mm/s and formation requests 500 mm/s. Both reduce to 180 mm/s on the return approach. A scan crosses the 34 boundary to close the map. For lineup, Trackside schedules a stop from the first optical mark on 34 using the measured speed, estimated braking and radio delay, and the vehicle’s saved bumper offset. Each automatic drive phase has a 45-second limit. The standard optical timeout under power is two seconds, subject to the bounded exceptions above. The scan, lineup and initial departure earn no race laps.

**Two-driver formation** takes precedence over the menu choice. Once both drivers are ready the console draws lanes 2 and 3 without replacement and logs each assignment as `grid_lane`. Live driving and replay use the same navigator. The car finds an optical 33 on the saved route and then completes one full formation circuit. The initial partial circuit cannot schedule a stop.

The console sends one absolute lane change at a time on ordinary pieces. When lateral paths overlap, it waits for an estimated 500 mm of separation along the loop, slowing the trailing car to 180 mm/s when needed. This estimate uses mapped sections and optical progress. There is no proximity sensor. The car must report a moving optical fix within 9 mm of the assigned lane center on an ordinary piece and remain centered on 34. A lane command alone cannot verify arrival.

For two drivers, only a timed stop before the stripe can qualify. A late first reading, a boundary after parking or loss of alignment aborts the attempt. Each car must settle and report zero speed or acknowledge a zero target followed by 1.2 seconds without further motion reports. The latter accommodates cars that stop sending position packets while parked. The grid check times out after five seconds if either stop remains unverified. Other field sizes retain visual confirmation on real hardware. The console holds both cars disarmed for 1.5 seconds of red and 1.5 seconds of yellow. Green enables manual control with a fresh navigator and zero laps. Only current R2 input after green controls throttle. Early R2 cannot cancel the lights. L2 and the controller and grid checks still block launch.

**Thermo and Skull on the eight-piece oval.** Skull reported 145/83 cm on its very first boundary, just 59 ms after an optical 34. During two-driver formation only, Trackside discards the distance for that initial exit and requires the next fresh code to be the correctly oriented 33. The existing checks still apply on all subsequent approaches. A retry keeps the confirmed map. Neither a race fault nor a turbo tap on the retry screen opens a scan.

At GO, Skull also recorded 35/34 cm and 23/23 cm exits 327 ms apart with no optical stripe readings. The next fix was the expected reversed straight 36 after 240 ms. From a verified two-driver grid only, a first 30–38 cm mean exit and then an 18–26 cm mean exit 250–550 ms later can open a 550 ms window for that mapped fix at 500 mm/s or above. Each pair must agree within 3 cm. A wrong, missing or late code stops the race. This rule cannot score a lap.

In two-driver formation, a repeat of the parked status before any optical fix limits the car to 180 mm/s and gives it up to one second from motion request to reacquire the track. The deadline never renews. An explicit localization loss or a change from on-track to off-track still stops the cars immediately.

A verified formation can support curve assist until a directly verified race lap replaces it. Require an optical departure, optical and wheel measurements for every ordinary section in the assigned lane, plus a live 34 reading and matching wheel exit at launch. One mapped bend with expected wheel geometry may supply a single mark. The remaining ordinary pieces need paired marks. A formation reference cannot authorize a wide bend at full power or replace a missing finish code.

On an assisted racing lap, one unread straight can be verified if the neighboring pieces both have optical readings, the traversal took 330–1,400 ms, the wheels differ by at most 2 cm, average 52–60 cm and each matches the reference within 2 cm. This counts toward the four missed pieces allowed. An assisted finish still requires fresh 34 and 33.

Recoverable race tracking errors with a recent on-track fix can discard just the affected partial lap. The car drops turbo and uses a maximum target of 500 mm/s until two forward fixes are observed. The next mapped 33 restarts counting without scoring that crossing. The log records `lap_unverified` and `race_synced`. A missed recovery deadline, a lost link, actual track loss or an unsafe controller state still requests a stop.

## Runtime and hardware

- [Bleak on macOS](https://bleak.readthedocs.io/en/stable/backends/macos.html) explains Core Bluetooth identifiers. [Troubleshooting](https://bleak.readthedocs.io/en/stable/troubleshooting.html) covers permissions, early Monterey and the need for a single running event loop.
- [Pygame controller API](https://www.pygame.org/docs/ref/sdl2_controller.html) and [SDL controller axes](https://wiki.libsdl.org/SDL2/SDL_GameControllerGetAxis) describe the mapped buttons and trigger range. Trackside routes each pad by its active instance ID.
- [Pygame 2.6.1 wheels](https://pypi.org/project/pygame/2.6.1/#files) and [Bleak packages](https://pypi.org/project/bleak/) are available through pip. The pinned Python 3.11 requirements resolved as binary wheels for Intel macOS 12 during development. That checks package availability only.
- [Anki modular track](https://support.anki.bot/article/243-the-modular-track) describes the six-piece MicroLoop used for the first physical test.
- A later Linux deployment could separate controller and vehicle traffic using dedicated Bluetooth adapters. [Bleak’s adapter documentation](https://bleak.readthedocs.io/en/stable/api/adapter.html) covers platform differences. For the initial Mac trials, connect USB controllers and reserve Bluetooth for vehicles.
