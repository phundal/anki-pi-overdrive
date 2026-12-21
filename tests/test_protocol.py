import struct
import unittest
from types import SimpleNamespace

from overdrive import protocol as wire
from overdrive.discovery import candidate


class ProtocolTests(unittest.TestCase):
    def test_commands_match_wire_examples(self):
        self.assertEqual(wire.ENABLE.hex(), "03900101")
        self.assertEqual(wire.VERSION.hex(), "0118")
        self.assertEqual(wire.BATTERY.hex(), "011a")
        self.assertEqual(wire.offset(0).hex(), "052c00000000")
        self.assertEqual(wire.speed(300).hex(), "06242c01ee0200")
        self.assertEqual(wire.STOP.hex(), "06240000c40900")
        self.assertEqual(wire.lane_change(2).hex(), "0b25fa0084030000b4410000")

    def test_limits(self):
        self.assertEqual(wire.speed(-5), wire.speed(0))
        self.assertEqual(wire.speed(8000).hex(), "0624e803ee0200")
        self.assertEqual(wire.speed(8000, turbo=True).hex(), "06247805ee0200")
        self.assertEqual(wire.speed(0, brake=True, turbo=True), wire.STOP)
        for lane in (-1, 4):
            with self.assertRaises(ValueError):
                wire.lane_change(lane)
        with self.assertRaises(ValueError):
            wire.offset(float("nan"))

    def test_version_battery_and_truncated_frames(self):
        t = wire.Telemetry()
        t.feed(bytes.fromhex("03195a2e031be60f092700"), 1)
        self.assertEqual((t.firmware, t.mv, t.reports), (11866, 4070, 0))
        t.feed(bytes.fromhex("02270100"), 2)
        self.assertEqual(t.last_rx, 1)

    def test_position_and_status(self):
        t = wire.Telemetry()
        data = struct.pack("<BBfHB", 15, 36, 654321.0, 300, 0x46)
        t.feed(wire.packet(0x27, data + bytes(6)), 10)
        self.assertEqual((t.piece, t.measured, t.optical, t.lane), (36, 300, 22.5, 2))
        self.assertEqual(t.last_position, 10)
        t.feed(wire.packet(0x36, struct.pack("<HHH", 0, 2500, 40)), 11)
        self.assertEqual(t.measured, 40)
        t.feed(wire.packet(0x3f, bytes([0, 1, 0, 0])), 12)
        self.assertTrue(t.charging)
        self.assertFalse(t.on_track)
        self.assertIsNone(t.lane)

    def test_unknown_direction_cannot_trigger_steering(self):
        t = wire.Telemetry()
        t.feed(wire.packet(0x27, struct.pack("<BBfH", 15, 36, 0, 250)), 10)
        self.assertEqual(t.measured, 250)
        self.assertIsNone(t.lane)
        for piece, location, flags in ((17, 2, 32), (17, 38, 0), (99, 1, 0), (36, 48, 0)):
            self.assertIsNone(wire.optical_offset(piece, location, flags))

    def test_straights_curves_and_start_halves(self):
        for piece, locations in [(36, (0, 15, 30, 47)), (17, (0, 10, 20, 37)),
                                 (33, (0, 5, 10, 15)), (34, (0, 10, 20, 31))]:
            for location, mm in zip(locations, wire.LANES):
                self.assertEqual(wire.optical_offset(piece, location, 0), mm)
                self.assertEqual(wire.optical_offset(piece, location, 64), -mm)

    def test_filter_and_model(self):
        device = SimpleNamespace(address="123456-ABCDEF")
        ad = SimpleNamespace(service_uuids=[], manufacturer_data={}, local_name="Other")
        self.assertIsNone(candidate(device, ad))
        ad.service_uuids = [wire.SERVICE.upper()]
        self.assertEqual(candidate(device, ad).name, "Overdrive")
        ad.service_uuids = []
        ad.manufacturer_data = {wire.COMPANY: bytes([0, 16, 1, 2, 3, 4])}
        ad.local_name = "@11866X52"
        car = candidate(device, ad)
        self.assertEqual((car.name, car.tag, car.truck, car.charging), ("X52", "ABCDEF", True, True))
        self.assertIs(car.device, device)
