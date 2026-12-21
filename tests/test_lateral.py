"""Lateral measurements, lane confirmation, steering and arc projection."""
import struct
import unittest
from math import pi

from overdrive import protocol as wire
from overdrive.track import Section, Navigator
from tests.test_mapping import make_map


def optical(row, index=0):
    return wire.packet(0x27, struct.pack("<BBfHB", 3*row+index, 40, 654321., 810, 0))


class LateralTests(unittest.TestCase):
    def setUp(self):
        self.t = wire.Telemetry()

    def test_boundary_jitter_has_a_moving_marker_and_one_stable_lane(self):
        t = self.t
        t.feed(optical(7), 1)
        t.feed(optical(8, 1), 1.2)
        self.assertEqual((t.optical, t.lane, t.tracked_lane), (4.5, 2, 1))
        self.assertAlmostEqual(t.lateral.display_mm(1.26), 0)
        self.assertAlmostEqual(t.lateral.display_mm(1.4), 4.5)
        t.feed(optical(7, 2), 1.5)
        self.assertEqual(t.tracked_lane, 1)
        self.assertIsNone(t.lateral.pending)

    def test_adjacent_shift_needs_distinct_timely_optical_codes(self):
        t = self.t
        t.feed(optical(5), 1.)
        t.feed(optical(9), 1.2)
        t.feed(optical(9), 1.4)
        self.assertEqual((t.tracked_lane, t.lateral.pending), (1, 2))
        t.feed(optical(10, 1), 2.8)
        self.assertEqual(t.tracked_lane, 1)
        t.feed(optical(10, 2), 3.)
        self.assertEqual(t.tracked_lane, 2)
        self.assertIsNone(t.lateral.pending)

    def test_steering_request_is_not_a_fix_and_expires(self):
        t = self.t
        t.feed(optical(5), 1.)
        t.lateral.request(2, 1.1)
        self.assertEqual(t.tracked_lane, 1)
        t.feed(optical(10), 1.3)
        self.assertEqual(t.tracked_lane, 2)
        t.lateral.request(1, 1.35)
        t.feed(optical(5), 2.7)
        self.assertEqual(t.tracked_lane, 2)
        t.feed(wire.packet(0x2b), 2.8)
        self.assertIsNone(t.tracked_lane)
        self.assertIsNone(t.lateral.display_mm(2.8))

    def test_arc_displacement_is_signed_and_does_not_change_straight_lengths(self):
        self.assertAlmostEqual(Section(17, "L").arc_delta(45), 45*pi/2)
        self.assertAlmostEqual(Section(17, "R").arc_delta(45), -45*pi/2)
        self.assertEqual(Section(40, "S").arc_delta(45), 0)

    def test_actual_path_shifts_curve_reference_across_lanes(self):
        nav = Navigator(make_map(), staged=True, high_speed=True)
        fast = nav.fast
        fast.reference = {1:(38, 47)}
        fast.reference_offsets = {1:-22.5}
        fast.offsets = {1:22.5}
        left, right = fast.expected_wheels(1)
        self.assertAlmostEqual(left, 38+4.5*pi/2)
        self.assertAlmostEqual(right-left, 9)
