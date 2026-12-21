"""High-speed exceptions need corroborating wheel, lane and stripe readings."""
import unittest

from overdrive import protocol as w
from overdrive.track import Navigator
from tests.test_mapping import SIX, make_map, run, sequence
from tests.test_race import boundary, code


def wheels(left, right):
    return w.packet(0x29, bytes(14) + bytes((left, right)))


def fast_lap(*, approach=(35, 33), straight=True, turn=(36, 48), speed=890):
    # Thermo missed three of the four curve IDs at a 900 mm/s target.
    second = bytearray(code(40, speed=924))
    if straight:
        second[2] += 1
    return [
        (7.1, code(33, speed=850)),
        (7.30, boundary(33)), (7.72, wheels(*turn)), (8.20, wheels(37, 47)),
        (8.41, code(40, speed=908)), (8.60, second), (8.83, boundary(40)),
        (9.28, wheels(36, 48)), (9.67, code(20, speed=866)), (9.73, wheels(37, 47)),
        (10.12, code(34, speed=speed)), (10.18, wheels(*approach)),
    ]


class FastTrackingTests(unittest.TestCase):
    def trained(self, enabled=True, reference_turn=None):
        nav = Navigator(make_map(), staged=True, high_speed=enabled)
        initial = list(sequence(SIX))
        if reference_turn:
            initial[3] = (1.6, wheels(*reference_turn))
        lap, = run(nav, initial + [(7., code(33, speed=850))])
        self.assertEqual(lap.evidence, "optical")
        return nav

    def test_waits_for_real_stripe_and_counts_once(self):
        nav = self.trained()
        self.assertEqual(run(nav, fast_lap()), [])
        self.assertTrue(nav.needs_stripe)
        lap, = run(nav, [(10.334, code(33)), (10.35, code(33))])
        self.assertEqual((lap.at, lap.confirmed_at, lap.missed), (10.18, 10.334, 3))
        self.assertEqual(lap.evidence, "mapped wheels + stripe")
        self.assertFalse(nav.needs_stripe)

    def test_skewed_approach_with_full_optical_coverage(self):
        nav = self.trained()
        packets = fast_lap(approach=(38, 33))
        packets.extend([(7.62, code(17)), (8.1, code(18)), (9.17, code(18))])
        lap, = run(nav, sorted(packets) + [(10.36, code(33))])
        self.assertEqual((lap.evidence, lap.missed), ("mapped wheels + stripe", 0))

    def test_thermo_first_curve_at_1000_still_needs_a_confirmed_finish(self):
        nav = self.trained(reference_turn=(36, 48))
        packets = fast_lap(turn=(35, 49))
        self.assertEqual(run(nav, packets[:3]), [])
        self.assertEqual(nav.index, 2)
        self.assertEqual(run(nav, packets[3:]), [])
        self.assertTrue(nav.needs_stripe)
        lap, = run(nav, [(10.334, code(33))])
        self.assertEqual(lap.evidence, "mapped wheels + stripe")
        self.assertFalse(nav.fast.provisional_curve)

    def test_marginal_curve_cannot_use_normal_lap_rules(self):
        packets = fast_lap(turn=(35, 49), straight=False)
        packets.extend([(7.62, code(17, speed=900)), (8.1, code(18)), (9.17, code(18))])
        with self.assertRaisesRegex(ValueError, "after a marginal curve"):
            run(self.trained(reference_turn=(36, 48)), sorted(packets))

    def test_14_cm_curve_requires_matching_direction_speed_and_travel(self):
        for turn in ((49, 35), (35, 50), (39, 53), (37, 51)):
            with self.subTest(turn=turn), self.assertRaisesRegex(ValueError, "Ambiguous"):
                run(self.trained(reference_turn=(36, 48)), fast_lap(turn=turn)[:3])
        for speed, delay in ((750, .6), (950, 1.4)):
            nav = self.trained(reference_turn=(36, 48))
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                run(nav, [(7.1, code(33, speed=speed)), (7.3, boundary(33)), (7.1 + delay, wheels(35, 49))])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            run(self.trained(), fast_lap(turn=(35, 49))[:3])

    def test_no_fallback_from_a_missing_late_or_displaced_stripe(self):
        for packet in [(10.4, boundary(33)), (10.69, code(33)), (10.33, code(33, lane=2))]:
            with self.subTest(packet=packet), self.assertRaises(ValueError):
                run(self.trained(), fast_lap() + [packet])

    def test_requires_matching_reference_and_independent_optics(self):
        for packets in (fast_lap(straight=False), fast_lap(turn=(44, 52)),
                        fast_lap(approach=(38, 32)), fast_lap(speed=600),
                        [p for p in fast_lap() if p[0] != 10.12]):
            with self.subTest(packets=packets), self.assertRaises(ValueError):
                run(self.trained(), packets)
        with self.assertRaisesRegex(ValueError, "Too few"):
            run(Navigator(make_map(), staged=True, high_speed=True), fast_lap())
        with self.assertRaisesRegex(ValueError, "Too few"):
            run(self.trained(enabled=False), fast_lap())

    def test_recovery_cannot_train_later_recovery(self):
        nav = self.trained()
        run(nav, fast_lap(turn=(36, 48)) + [(10.33, code(33))])
        # Three cm from the recovered reading, six from the verified one.
        with self.assertRaisesRegex(ValueError, "Too few"):
            run(nav, [(at + 3.4, frame) for at, frame in fast_lap(turn=(33, 45))])

    def test_short_run_up_only_for_initial_fresh_unscored_departure(self):
        start = [(1., code(33, speed=672)), (1.12, wheels(30, 29))]
        nav = Navigator(make_map(), staged=True, high_speed=True)
        self.assertEqual(run(nav, start), [])
        self.assertEqual(nav.index, 1)
        for strict in (Navigator(), Navigator(make_map(), staged=True),
                       Navigator(make_map(), staged=True, high_speed=True, park=True)):
            with self.assertRaises(ValueError):
                run(strict, start)
        with self.assertRaises(ValueError):
            run(self.trained(), [(7.12, wheels(30, 29))])
        with self.assertRaises(ValueError):
            run(Navigator(make_map(), staged=True, high_speed=True),
                [start[0], (1.4, wheels(30, 29))])
