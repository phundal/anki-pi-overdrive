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

A scan anchors at 33 or an observed 34 followed by the short departure. The scanner can discard an initial partial circuit while looking for the stripe. The first exit may be short or include distance from before arming. A full straight (50–62 cm with up to 3 cm wheel difference) is accepted as a departure only at the very first exit with optical 33. Thereafter a scan requires regular tile IDs and matching wheel geometry. One transition advances one slot. Identical neighboring IDs stay distinct, and repeated optical fixes do not advance the slot. Each tile occupies a square cell. Reject overlap, an unsupported code, conflicting geometry or a return that fails to close at the original connector and heading. The display orientation is relative to the stripe.

### Scoring

With a verified map, require the correct sequence of wheel sections and optical agreement wherever codes are available, with at least half the ordinary sections identified optically. Only a full return earns a lap. The host timestamps the line at the approach exit. Confirmation may arrive later.

- **Optical** requires a matching 33 reading following the mapped approach exit.
- **Approach + wheels** requires a 34 reading and both short wheel sections in order when 33 is missed.
- **Wheel pair + next tile** requires both short sections and a timely matching optical fix on the first tile after the stripe when both codes are missed. Disarming clears pending evidence.

The dashboard interpolates within one section and grays out stale fixes. Projection and elapsed time never add laps. Pending evidence on another driver's final lap blocks an automatic winner. The number of confirmed circuits in a replay can include free driving. A verified scan supplies the map for all drivers in that session. Reconnects and disarms start new runs with no carried progress.

### Formation and lineup

Scanning and formation request 300 mm/s and reduce to 180 mm/s on the return approach. Parking requires an actual 34 reading and its matching boundary after a closed circuit. The stop request goes out on that boundary, before waiting for the next 33 reading. These values need physical calibration. Each automatic phase has a 45-second limit. A two-second optical watchdog remains active under power. Each driver checks the stopped vehicle and confirms alignment because stationary vehicles may stop sending positions. Early throttle cancels the countdown. The scan, formation and initial departure earn no race laps.

## Runtime and hardware

- [Bleak on macOS](https://bleak.readthedocs.io/en/stable/backends/macos.html) explains Core Bluetooth identifiers. [Troubleshooting](https://bleak.readthedocs.io/en/stable/troubleshooting.html) covers permissions, early Monterey and the need for a single running event loop.
- [Pygame controller API](https://www.pygame.org/docs/ref/sdl2_controller.html) and [SDL controller axes](https://wiki.libsdl.org/SDL2/SDL_GameControllerGetAxis) describe the mapped buttons and trigger range. Trackside routes each pad by its active instance ID.
- [Pygame 2.6.1 wheels](https://pypi.org/project/pygame/2.6.1/#files) and [Bleak packages](https://pypi.org/project/bleak/) are available through pip. The pinned Python 3.11 requirements resolved as binary wheels for Intel macOS 12 during development. That checks package availability only.
- [Anki modular track](https://support.anki.bot/article/243-the-modular-track) describes the six-piece MicroLoop used for the first physical test.
- A later Linux deployment could separate controller and vehicle traffic using dedicated Bluetooth adapters. [Bleak’s adapter documentation](https://bleak.readthedocs.io/en/stable/api/adapter.html) covers platform differences. For the initial Mac trials, connect USB controllers and reserve Bluetooth for vehicles.
