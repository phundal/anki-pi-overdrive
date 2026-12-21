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

## Race starts

The supported oval uses the order of the two printed codes described in [Overdrive Arena’s track model](https://github.com/Leicas/overdrive-arena/blob/main/anki/track.py). In the expected direction, piece 34 marks the approach and piece 33 marks the line. The initial line reading anchors the circuit. A valid return needs two curves, an opposite straight, two more curves and a 34 → 33 crossing. Regular extensions are allowed on the straights. Identical adjacent curve IDs require a transition report between them. Repeated location reports alone cannot advance the turn count.

Formation requests 300 mm/s, reducing to 180 mm/s on the final approach. These starting values need physical calibration. Each vehicle stops separately at its return to the line. Formation times out after 45 seconds and the two-second position watchdog remains active. The race starts only after every entry is stationary at the line and the countdown completes. A physical driver must check alignment because optical samples can cease when a car stops. Throttle during countdown cancels the countdown. The first departure and the formation lap have no effect on scored laps.

## Runtime and hardware

- [Bleak on macOS](https://bleak.readthedocs.io/en/stable/backends/macos.html) explains Core Bluetooth identifiers. [Troubleshooting](https://bleak.readthedocs.io/en/stable/troubleshooting.html) covers permissions, early Monterey and the need for a single running event loop.
- [Pygame controller API](https://www.pygame.org/docs/ref/sdl2_controller.html) and [SDL controller axes](https://wiki.libsdl.org/SDL2/SDL_GameControllerGetAxis) describe the mapped buttons and trigger range. Trackside routes each pad by its active instance ID.
- [Pygame 2.6.1 wheels](https://pypi.org/project/pygame/2.6.1/#files) and [Bleak packages](https://pypi.org/project/bleak/) are available through pip. The pinned Python 3.11 requirements resolved as binary wheels for Intel macOS 12 during development. That checks package availability only.
- [Anki modular track](https://support.anki.bot/article/243-the-modular-track) describes the six-piece MicroLoop used for the first physical test.
- A later Linux deployment could separate controller and vehicle traffic using dedicated Bluetooth adapters. [Bleak’s adapter documentation](https://bleak.readthedocs.io/en/stable/api/adapter.html) covers platform differences. For the initial Mac trials, connect USB controllers and reserve Bluetooth for vehicles.
