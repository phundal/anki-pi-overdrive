# First drive on the 2015 MacBook Pro

**Goal** — Check the Mac, one wired controller and one vehicle. Use this sheet twice, first for a car and then a truck. Allow extra clearance for the trailer.

## Before driving

- [ ] Check the [15-inch Mid 2015 battery recall](https://support.apple.com/15-inch-macbook-pro-battery-recall) if applicable. Stop using an affected Mac pending service.
- [ ] Record the model and macOS version. Prefer 12.7.6 on Monterey. [Bleak documents scanning issues on 12.0–12.2](https://bleak.readthedocs.io/en/stable/troubleshooting.html). Trackside adds a service filter on those releases.
- [ ] Build a flat [MicroLoop](https://support.anki.bot/article/243-the-modular-track) with the start/finish piece, one straight opposite it and two curves at each end. Use the floor with clear space around the loop. Omit the Power Zone and jumps.
- [ ] Keep other vehicles asleep. Close phone apps that might connect to the vehicle. Plug a DualShock 4 directly into USB using a **data** cable. Use a powered data hub later for four controllers.
- [ ] Double-click **Trackside.command**. To test the pad first, choose **Free drive → Simulator → Controllers only → Open free drive**. Complete the [track check](../README.md#check-the-track) and verify R2, L2 and the D-pad against a simulated car. Press **Esc** to return Home.
- [ ] Choose **Free drive → Real cars**, select **500** under **Top speed (mm/s)** and set **Turbo duration** to **Off** for this first check. Click **Open free drive**. Look for a **PAD** slot. Wake the vehicle off its charger, position it on a straight and press **S**. Allow Bluetooth access to the launcher if macOS asks. On Monterey, review System Preferences → Security & Privacy → Privacy → Bluetooth. Relaunch if needed.

## Check one vehicle

| Check | What you should see |
| --- | --- |
| Saved track | If a map appears, verify its shape, stripe and direction. Choose **Use this track** if it matches or **Rescan track** if it changed. |
| Discovery | Within about five seconds the garage lists the vehicle. Select it with D-pad up/down. |
| Connection | Press Cross once. Confirm the chosen vehicle flashes if supported. Wait for **Ready**, a firmware number and a plausible battery voltage. Check both trigger bars before enabling movement. |
| Track scan | With no matching saved track, put only the scout just before the stripe. Click **Review scan**. Clear the loop and choose **Start scan**. Watch the map build, verify that the car stops and choose **Use this track** if the map matches. |
| First manual drive | Release the triggers and press Cross again. Gently squeeze R2. Compare the target with measured speed. Look for increasing report count, piece changes and a lane reading. |
| Braking | Keep R2 lightly squeezed and press L2. The target drops to zero and the vehicle should stop. Release R2 first. |
| Steering | Resume slowly in an interior lane. Tap left once on a straight, wait for the vehicle to settle, then tap right. Compare the actual moves with the highlighted lane. Stop if the direction is wrong. |
| Stop and reconnect | Press Options or Space. Verify a physical stop and that R2 alone cannot restart it. Press Circle to release, then Cross to connect again. Require a separate Cross press with triggers at rest to drive. |
| Evidence | Press **Esc**. Choose **Reports → Real cars → View reports**. Record the file name, vehicle, firmware, observations and any issue. Repeat with the truck. |

**If anything goes wrong, press Space or Options and watch every vehicle.** A car that lost its link may keep moving. Wait until all vehicles are stationary before reaching onto the track. The software has no independent hardware kill switch. A Bluetooth write, zero target or blank speed display cannot confirm a physical stop.

## Try a higher speed

With one charged car, select **650** on Home and repeat the Free drive checks. Ease into R2 on a straight and brake earlier. Check that the car follows the curves and stops reliably. In **Reports**, compare the full throttle target, median reported speed and position gaps. Work up to **800**, then **1,000** after clean runs at the lower settings. Return to a lower setting if the vehicle slides or loses track readings. The limit applies to every player and resets to 1,000 when you reopen the app.

For a [turbo test](../README.md#turbo-for-overtaking), try the simulator first. Choose **1,000** and set **Turbo duration** to **3 s**. Hold full R2 and tap **□** once. Watch the target change from 1,000 to 1,400 and back to 1,000 as the player card counts down. Tap **□** during the five-second cooldown and verify the target stays at 1,000. Tap again at **TURBO READY**. Release R2 or brake to end the boost early and start a fresh cooldown. Check **Reports** for the activation count and any gaps in position reports. Even the lowest normal preset allows a 1,400 mm/s boost. Leave turbo **Off** for a real car until you have tested that vehicle on the layout.

## Troubleshooting

- **No PAD** — Try a known USB data cable and a direct port. Check whether the controller appears as a USB device in System Information. Reconnect the controller and close other controller tools.
- **No cars** — Check Bluetooth permissions and competing apps. Wake the car, remove it from its charger and scan again. If testing with multiple vehicles, use Circle to release each before rescanning.
- **Ready but no motion or no lane fix** — Check the light flash, trigger bars, firmware number, track placement and wheel movement. Use a regular straight and repeat with a different car. Save the CSV. Firmware variants may require different commands. Avoid repeatedly applying full throttle.
- **No fresh readings** — Piece and lane readings clear when stale. Free drive disarms after two seconds of requested movement without position data. For Quick Lineup or Racing, check the [recovery rules](../README.md#when-a-track-reading-drops-out). If the car shows **LOW BATTERY**, charge it before another trial. Check the vehicle and reconnect if needed.
- **No voltage** — Some firmware may omit battery reports. Record the symptom for comparison. Battery upgrades make a voltage-to-charge estimate unreliable, so the display uses volts.

## Check the start line with a single vehicle

1. From Home choose **Race → Real cars**, set **Scored laps** to 3, select **Formation Lap** for this baseline and click **Open race lobby**. Put only the test vehicle on the track, just before the stripe.
2. Check the saved map from Free drive. For the small oval, verify six physical pieces, the straight opposite the stripe and four turns in the correct direction. Choose **Use this track** if it matches. Otherwise follow the track scan steps above. Use Triangle to find the vehicle and Cross to connect if needed.
3. Stage just before the stripe. Cross starts the formation lap immediately for one player. Check that the car slows on return. Once stopped, compare the front bumper with the near edge of the stripe. Choose **Earlier** if it went too far or **Later** if it stopped short. Each press changes the next lineup by 5 mm for this vehicle. Align by hand for this start if needed. If position or lane is wrong on screen, use Space to cancel and retry.
4. When stationary and aligned, press Cross. Hold off until GO. Verify the initial departure shows zero laps. Count each return by eye and compare it to the screen. After three circuits check the winner and physical stop. Return **Home** and compare **Reports → Real cars → View reports** with the manual tally. Record any delayed or missing lap.
5. Return to the lobby and select **Quick Lineup**. Confirm the map is still available. Place the car on the opposite straight, press Cross to ready up and verify it stops at the next stripe without an extra lap. Check the countdown still needs confirmation and the score remains zero at GO. Return Home and reopen Race to check map retention.
6. Repeat in another lane, then with a truck. Check that a changed layout needs a fresh Square scan. Verify a release, stop or disconnect never starts the next lap automatically.

## Two-driver race

1. Plug in two wired controllers. Click each left stick **(L3)** in turn. Check that one highlights **P1 mint** and the other **P2 blue**. Try the D-pad on P2 while on Home. Only the pad marked **Menu** should navigate. With that pad, choose **Race → Real cars**. For a short test select one scored lap. Confirm the saved map if the track still matches, or scan with one scout first.
2. Wake both cars and press **△** on the Menu pad or **S** once. Move each D-pad up/down and check that only its own outlined badge moves. Choose different cars, then press **✕** once on each pad to connect. Verify both badges are solid and the correct cars appear on the two cards. Pressing L3 should highlight only your card and leave the cars stopped.
3. Leave the cars on the loop facing the arrows with space to roll and change lanes. For the first run try different stretches. Keep the track clear. Release the triggers, then press **✕** on each controller. **The second press starts automatic movement.** Use **Options** or **Space** to stop both.
4. Watch the random assignments. Each car should find the stripe, run one full lap and stop with its front bumper at the line. The first car waits for the other. If the lineup looks wrong, stop both and adjust the affected car’s brake offset in the lobby before retrying. The software estimates spacing and bumper position.
5. Watch for red, then yellow, then green. In the simulator, hold **R2** for one driver during red and tap and release it for the other during yellow. Check that neither moves until green, that only the driver still holding R2 launches, and that both scores read zero. Keep **L2** released. Only a complete verified racing lap should score.

![Both drivers have manual control when the start lights turn green](two-player-go.png)

## Four-driver trial after both single-vehicle checks

1. Check the controller count on Home. Connect the wired pads through a powered USB data hub. Choose **Free drive → Real cars**, select **500** and confirm the map. Choose **Driver check** or press **R1**. Wake all test vehicles and scan once with **Triangle** or **S** before connecting the first driver.
2. Connect one driver, release both triggers and choose **Start check**. Each connected driver presses **Cross** to arm. On an open stretch, check R2, L2 and steering. End with **Options** or **Space**. Verify the vehicle has stopped. Leave it connected, add a second driver and repeat. Then add the last two. Repeat with one car and three trucks only after checking trailer clearance. If you lengthen the oval, rescan the track.
3. For each group, try the pads separately. Each pad should change only its own row and vehicle. Drive together for the same length of time in each check. Repeat braking and try both lane directions where there is room. Compare the lanes reached with the lane writes. A blocked tap at a track edge may produce no write.
4. Check controller removal in the simulator first. On the physical track, use stationary vehicles. Unplug one assigned pad and check all drivers disarm. Reconnect and verify no automatic movement. A lost vehicle link also ends the check. Verify the disconnected vehicle has physically stopped before approaching it.
5. Return Home and open **Reports → Real cars**. Compare each check's time on throttle together, position reports, longest gaps, losses and final stop writes. If one vehicle drops, swap it and repeat. Record actual behavior even if the log looks clean.

| Trial | Vehicle tags / firmware | CSV file | Motion, braking and steering | Stop and reconnect | Issues |
| --- | --- | --- | --- | --- | --- |
| One car | | | | | |
| One truck | | | | | |
| Two drivers | | | | | |
| Four cars | | | | | |
| One car and three trucks | | | | | |
