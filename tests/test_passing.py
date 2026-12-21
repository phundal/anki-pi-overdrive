"""Replay race passes with the same position, lane request and wheel packets as the car."""
import unittest

from overdrive import protocol as w
from overdrive.replay import Replay
from tests.test_fast_tracking import wheels
from tests.test_mapping import SIX, make_map, sequence
from tests.test_race import boundary, code


def fix(piece, lane=1, mark=0):
    packet = bytearray(code(piece, lane, speed=850))
    packet[2] += mark
    return packet


class PassingTests(unittest.TestCase):
    def setUp(self):
        self.r = Replay(track=make_map(), phase="Countdown")
        self.r.receive(0, "armed", "yes")
        self.r.receive(.01, "phase", "Racing")

    def feed(self, at, packet):
        self.r.receive(at, "tx" if packet[1] == 0x25 else "rx", packet.hex())

    def lap(self, start, *, sparse=False, approach=True, forward=True, outer=(46, 53)):
        # Enter in lane 2, pass on the straight and take the last two left
        # turns in lane 3. Move back at the stripe without a steering command.
        for dt, piece in ((.1, 33), (.55, 17), (1.05, 18)):
            if not sparse or piece == 33:
                self.feed(start+dt, fix(piece))
            self.feed(start+dt+.15, boundary(piece))
        self.feed(start+1.4, fix(40))
        self.feed(start+1.5, w.lane_change(2))
        self.feed(start+1.55, fix(40, 2))  # same mark, new row
        self.feed(start+1.6, fix(40, 2, int(forward)))
        if forward:
            self.feed(start+1.8, fix(40, 2, 2))
        self.feed(start+1.9, boundary(40))
        for dt, piece in ((2.35, 18), (2.9, 20)):
            if not sparse:
                self.feed(start+dt-.2, fix(piece, 2))
            self.feed(start+dt, wheels(*outer))
        if approach:
            self.feed(start+3.15, fix(34))
        self.feed(start+3.25, boundary(34))

    def test_pass_on_every_lap_can_establish_and_use_a_race_reference(self):
        self.lap(0)
        self.feed(3.4, fix(33))
        self.assertEqual(len(self.r.passes), 1)
        self.assertTrue(self.r.passes[0].mixed_lane)
        before = self.r.run.fast.curves.snapshot()
        self.assertEqual(before, [[2, 1, 39, 46], [2, 2, 39, 46], [3, 4, 46, 53], [3, 5, 46, 53]])
        self.lap(3.5, sparse=True)
        self.assertTrue(self.r.run.needs_stripe)
        self.assertEqual(self.r.telemetry.lateral.pending, 1)
        self.assertEqual(len(self.r.passes), 1)
        self.feed(6.95, fix(33))
        self.feed(7., fix(33))
        self.assertEqual([p.evidence for p in self.r.passes], ["optical", "mapped wheels + stripe"])
        self.assertEqual(self.r.run.fast.curves.snapshot(), before)
        self.assertFalse(self.r.reviews)

    def test_missing_approach_checks_each_turn_in_its_own_lane(self):
        for start in (0., 3.5):
            self.lap(start)
            self.feed(start+3.4, fix(33))
        self.lap(7., sparse=True, approach=False)
        self.assertTrue(self.r.run.needs_stripe)
        self.feed(10.45, fix(33))
        self.assertEqual(self.r.passes[-1].evidence, "learned curves + stripe")
        self.assertEqual(len(self.r.passes), 3)
        self.assertFalse(self.r.reviews)

    def test_assist_after_passing_uses_the_new_lane_and_allows_drift(self):
        self.lap(0.)
        self.feed(3.4, fix(33))
        history = self.r.run.fast.curves.snapshot()
        for at, packet in ((3.65, boundary(33)), (3.9, fix(17)), (4.15, boundary(17)),
                           (4.4, fix(18)), (4.65, boundary(18)), (4.8, fix(40)),
                           (4.9, w.lane_change(2)), (5., fix(40, 2, 1)), (5.3, boundary(40)),
                           (5.55, fix(18, 2)), (5.88, wheels(43, 56))):
            self.feed(at, packet)
        self.assertIsNotNone(self.r.run.assist)
        self.feed(6., fix(20, 2))
        # Row 10 has three codes and row 5 has two. Both of these first
        # marks describe the same end of the turn, even though 1/4 > 1/6.
        self.feed(6.1, fix(20, 1))
        self.assertIsNotNone(self.r.run.assist)
        self.feed(6.25, fix(20, 1, 1))
        self.assertIsNone(self.r.run.assist)
        self.feed(6.38, wheels(43, 50))
        self.feed(6.6, fix(34))
        self.feed(6.8, boundary(34))
        self.feed(6.95, fix(33))
        self.assertFalse(self.r.reviews)
        self.assertEqual(len(self.r.passes), 2)
        self.assertTrue(self.r.passes[-1].assisted)
        self.assertEqual(self.r.run.fast.curves.snapshot(), history)

    def test_mid_bend_pass_scores_without_training_either_lane(self):
        self.feed(.1, fix(33))
        self.feed(.25, boundary(33))
        self.feed(.4, fix(17))
        self.feed(.45, w.lane_change(2))
        self.feed(.6, fix(17, 2, 2))
        self.feed(.62, fix(17, 2, 2))
        self.feed(.8, wheels(43, 50))
        self.assertEqual(self.r.run.fast.offsets[1], 0.)
        self.assertNotIn(1, self.r.run.fast.curve_lanes)
        for i, piece in enumerate(SIX[2:]):
            self.feed(1.+i*.6, fix(piece, 2))
            self.feed(1.25+i*.6, wheels(46, 53) if piece in w.CURVES else boundary(piece))
        self.feed(3.85, fix(33, 2))
        self.assertEqual(len(self.r.passes), 1)
        self.assertFalse(self.r.run.fast.curves.snapshot())
        self.assertIsNone(self.r.run.fast.reference)

    def test_lateral_motion_does_not_replace_forward_evidence(self):
        for change in (dict(forward=False), dict(outer=(39, 46))):
            with self.subTest(change=change):
                self.setUp()
                for at, packet in sequence(SIX):
                    self.feed(at, packet)
                self.feed(6.85, fix(33))
                self.lap(7., sparse=True, **change)
                self.feed(10.45, fix(33))
                self.assertTrue(self.r.reviews)
                self.assertEqual(len(self.r.passes), 1)

    def test_finish_during_pass_still_needs_timely_forward_stripe(self):
        for at, packet in ((7.26, fix(33)), (6.95, code(33, flags=0x20)), (6.95, fix(17))):
            with self.subTest(at=at, packet=packet):
                self.setUp()
                self.lap(0.)
                self.feed(3.4, fix(33))
                self.lap(3.5, sparse=True)
                self.feed(at, packet)
                self.assertTrue(self.r.reviews)
                self.assertEqual(len(self.r.passes), 1)
