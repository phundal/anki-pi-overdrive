"""Wire format. See REFERENCES.md for protocol sources and firmware assumptions."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterator

SERVICE = "be15beef-6186-407e-8381-0bd89c4d8df4"
NOTIFY = "be15bee0-6186-407e-8381-0bd89c4d8df4"
WRITE = "be15bee1-6186-407e-8381-0bd89c4d8df4"
COMPANY = 0xEFBE
MODELS = {
    8: "Ground Shock", 9: "Skull", 10: "Thermo", 11: "Nuke", 12: "Guardian",
    14: "Big Bang", 15: "Freewheel", 16: "X52", 17: "X52 Ice",
    18: "Mammoth", 19: "Dynamo", 20: "Nuke Phantom",
}
TRUCKS = {15, 16, 17}
SPEED_LIMITS = (500, 650, 800)  # Manual targets in mm/s, shared by all drivers.
DEFAULT_LIMIT = 650
MAX_SPEED = SPEED_LIMITS[-1]  # Manual and turbo ceiling, independent of vehicle firmware.
TEST_SPEEDS = range(650, 1501, 50)
BRAKE_DECEL = 2500
AUTO_ACCEL = 750
LANES = (-67.5, -22.5, 22.5, 67.5)
CURVES = frozenset((17, 18, 20, 23, 24, 27))
STRAIGHTS = frozenset((36, 39, 40, 48, 51))
APPROACH, LINE = 34, 33


def packet(op: int, payload: bytes = b"") -> bytes:
    return bytes((1 + len(payload), op)) + payload


def frames(data: bytes) -> Iterator[tuple[int, bytes]]:
    """Some reports arrive together. Never unpack a truncated frame."""
    cursor = 0
    while cursor < len(data):
        size = data[cursor]
        end = cursor + 1 + size
        if size == 0 or end > len(data):
            return
        yield data[cursor + 1], bytes(data[cursor + 2:end])
        cursor = end


VERSION = packet(0x18)
BATTERY = packet(0x1A)
PING = packet(0x16)
ENABLE = packet(0x90, bytes([1, 1]))
DISABLE = packet(0x90, bytes([0, 0]))
LIGHT_ON = packet(0x1D, bytes([0x11]))
LIGHT_OFF = packet(0x1D, bytes([0x01]))


def speed(target: int, *, brake: bool = False, acceleration: int = AUTO_ACCEL) -> bytes:
    # Standard 5-byte payload, including respectRoadPieceSpeedLimit.
    # Do not opt into variants that allow driving without localization.
    target = max(0, min(MAX_SPEED, int(target)))
    return packet(0x24, struct.pack("<hhB", target, BRAKE_DECEL if brake else acceleration, 0))


def test_speed(target: int) -> bytes:
    """Only the supervised speed test can request these exact steps."""
    if target not in TEST_SPEEDS:
        raise ValueError("Invalid speed test step.")
    return packet(0x24, struct.pack("<hhB", target, AUTO_ACCEL, 0))


STOP = speed(0, brake=True)


def offset(mm: float) -> bytes:
    if not -70 <= mm <= 70:
        raise ValueError("Offset outside track")
    return packet(0x2C, struct.pack("<f", mm))


def lane_change(lane: int) -> bytes:
    if lane not in range(4):
        raise ValueError("Lane outside track")
    return packet(0x25, struct.pack("<HHfBB", 250, 900, LANES[lane], 0, 0))


def optical_offset(piece: int, location: int, flags: int) -> float | None:
    """Compute lateral distance from printed location codes in driving coordinates.

    A straight has 16 rows of 3 codes. Curves have longer outer rows.
    Start/finish halves have 2 and 1 codes per row respectively.
    """
    if piece in CURVES:
        if location >= 38:
            return None
        row = location // 2 if location < 20 else 10 + (location - 20) // 3
    elif piece in STRAIGHTS:
        row = location // 3
    elif piece in (LINE, APPROACH):
        row = location // (piece - 32)
    else:
        return None
    if not 0 <= row < 16 or flags & 0x20:
        return None
    return (7.5 - row if flags & 0x40 else row - 7.5) * 9.0


@dataclass
class Telemetry:
    firmware: int | None = None
    mv: int | None = None
    piece: int | None = None
    location: int | None = None
    measured: int | None = None
    raw_offset: float | None = None
    optical: float | None = None
    charging: bool | None = None
    battery_low: bool = False
    on_track: bool | None = None
    last_track_status: float = 0.0
    last_rx: float = 0.0
    last_position: float = 0.0
    last_speed: float = 0.0
    last_motion: float = 0.0
    transitions: int = 0
    flags: int | None = None
    wheels: tuple[int, int] | None = None
    last_transition: float = 0.0
    reports: int = 0

    @property
    def lane(self) -> int | None:
        mm = self.optical
        return None if mm is None else min(range(4), key=lambda i: abs(mm - LANES[i]))

    def feed(self, data: bytes, now: float) -> None:
        for op, body in frames(data):
            if op == 0x19 and len(body) >= 2:
                self.firmware = int.from_bytes(body[:2], "little")
            elif op == 0x1B and len(body) >= 2:
                self.mv = int.from_bytes(body[:2], "little")
            elif op == 0x27 and len(body) >= 8:
                self.location, self.piece, self.raw_offset, self.measured = (
                    struct.unpack_from("<BBfH", body)
                )
                self.flags = body[8] if len(body) > 8 else None
                self.optical = optical_offset(self.piece, self.location, self.flags) if self.flags is not None else None
                self.last_position = now
                self.last_speed = now
                if self.measured:
                    self.last_motion = now
                self.on_track = True
                self.reports += 1
            elif op == 0x36 and len(body) >= 6:
                self.measured = struct.unpack_from("<H", body, 4)[0]
                self.last_speed = now
                if self.measured:
                    self.last_motion = now
            elif op == 0x29 and len(body) >= 2:
                self.transitions += 1
                self.last_transition = now
                # On firmware 11866 these are the distances travelled over
                # the tile just left, in cm. Shorter reports have no odometry.
                self.wheels = (body[14], body[15]) if len(body) == 16 else None
            elif op == 0x3F and len(body) >= 4:
                self.last_track_status = now
                self.on_track, self.charging = bool(body[0] & 1), bool(body[1] & 1)
                self.battery_low = bool(body[2] & 1)
                if not self.on_track:
                    self.optical = None
            elif op == 0x2B:
                self.on_track = False
                self.optical = None
            elif op not in (0x17, 0x29):
                continue
            self.last_rx = now
