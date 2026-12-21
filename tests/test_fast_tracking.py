"""High-speed exceptions need corroborating wheel, lane and stripe readings."""
import unittest

from overdrive import protocol as w
from overdrive.track import Circuit, CurveHistory, Navigator, Section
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

    def test_fast_departure_at_119_ms_needs_a_stripe_between_both_exits(self):
        def departure(speed=1181, gap=.119958, identified=True, pair=(22, 22)):
            nav = Navigator(make_map(), staged=True, high_speed=True)
            frames = list(sequence(SIX))
            if identified:
                frames.append((6.6604, code(33, speed=speed)))
            laps = run(nav, frames + [(6.6+gap, wheels(*pair))])
            return nav, laps
        nav, laps = departure()
        self.assertEqual((nav.index, len(laps)), (1, 1))
        for change in (dict(speed=900), dict(gap=.09), dict(identified=False), dict(pair=(20, 24))):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Overlapping"):
                departure(**change)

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

    def big_bang(self, seed=(), starts=(0., 7.)):
        # Big Bang started between codes, then read both early laps directly.
        nav = Navigator(make_map(), staged=True, high_speed=True, curve_samples=seed)
        for start in starts:
            packets = list(sequence(SIX, start=start))
            if start == 0:
                packets = packets[1:]
            packets = [(at, wheels(38, 47) if frame == boundary(18) else frame)
                       for at, frame in packets]
            lap, = run(nav, packets + [(start+6.85, code(33, speed=855))])
            self.assertEqual(lap.evidence, "optical")
        return nav

    def big_bang_turn(self, nav, *, speed=817, optical=855, elapsed=.479, turn=(35, 49)):
        reply = w.packet(0x36, bytes(4) + speed.to_bytes(2, "little"))
        return run(nav, [(14., code(33, speed=optical)), (14.058, boundary(33)),
                         (14.121, reply), (14.508, wheels(37, 49)),
                         (14.508+elapsed, wheels(*turn))])

    def test_big_bang_acceleration_reply_and_two_silent_turns(self):
        nav = self.big_bang()
        before = nav.fast.curves.snapshot()
        self.assertEqual(self.big_bang_turn(nav), [])
        self.assertEqual(nav.index, 3)
        self.assertTrue(nav.fast.provisional_curve)
        rest = [(at + 6.8, packet) for at, packet in fast_lap()[4:]]
        self.assertEqual(run(nav, rest), [])
        self.assertTrue(nav.needs_stripe)
        lap, = run(nav, [(17.14, code(33, speed=900))])
        self.assertEqual(lap.evidence, "mapped wheels + stripe")
        self.assertEqual(nav.fast.curves.snapshot(), before)
        self.assertEqual(nav.fast.learned, [])

    def test_adaptive_curve_rejects_unrelated_or_weak_evidence(self):
        for kwargs in (dict(speed=0), dict(optical=700), dict(elapsed=.18),
                       dict(elapsed=.8), dict(turn=(49, 35)), dict(turn=(34, 51)),
                       dict(turn=(40, 54))):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, "Ambiguous"):
                self.big_bang_turn(self.big_bang(), **kwargs)
        for seed in ([], [[1, 2, 38, 47]], [[2, 4, 38, 47]], [[2, 2, 48, 38]],
                     [[2, 2, 33, 42]]):
            with self.subTest(seed=seed), self.assertRaisesRegex(ValueError, "Ambiguous"):
                self.big_bang_turn(self.big_bang(seed, starts=(7.,)))
        seeded = self.big_bang([[2, 2, 38, 47]], starts=(7.,))
        self.assertEqual(self.big_bang_turn(seeded), [])
        self.assertTrue(seeded.fast.provisional_curve)

    def test_curve_history_is_bounded_and_direction_specific(self):
        samples = [[2, 2, 38, 47]] * 10 + [[2, 0, 37, 47], [2, 2, 47, 37],
                                          [5, 2, 37, 47], [2, 2, 35, 49], None]
        history = CurveHistory(make_map(), samples)
        self.assertEqual(history.snapshot(), [[2, 2, 38, 47]] * 8)
        self.assertTrue(history.matches(2, 2, (35, 50)))
        self.assertFalse(history.matches(1, 2, (35, 50)))

    def clockwise_bends(self, *, speed=971, codes=3, elapsed=.511, turn=(56, 42)):
        # Big Bang's clockwise oval has two identical 18s after the straight.
        route = (33, 36, 18, 18, 39, 40, 17, 20, 34)
        circuit = Circuit(tuple(Section(s.piece, "R" if s.kind == "L" else s.kind)
                                for s in make_map(route).sections))
        history = [(51, 43), (51, 42), (52, 42), (51, 43), (52, 42)]
        nav = Navigator(circuit, staged=True, high_speed=True,
                        curve_samples=[[2, 3, l, r] for l, r in history])
        initial = [(at, wheels(52, 42) if frame == boundary(18) else frame)
                   for at, frame in sequence(route)]
        run(nav, initial + [(9., code(33, speed=speed))])
        frames = [(9.05, boundary(33))]
        for i in range(codes):
            fix = bytearray(code(36, speed=speed))
            fix[2] += i
            frames.append((9.2+i*.15, fix))
        frames.extend([(9.56, boundary(36)), (10.04, wheels(55, 43)), (10.04+elapsed, wheels(*turn))])
        self.assertEqual(run(nav, frames), [])
        return nav

    def test_big_bang_whole_cm_reports_use_the_median_of_paired_distances(self):
        nav = self.clockwise_bends()
        self.assertTrue(nav.fast.provisional_curve)
        self.assertEqual(nav.index, 4)
        for turn in ((57, 42), (56, 39), (42, 56)):
            with self.subTest(turn=turn), self.assertRaises(ValueError):
                self.clockwise_bends(turn=turn)

    def test_below_800_requires_full_straight_and_close_independent_speed(self):
        def approach(codes=3, elapsed=.57):
            return self.clockwise_bends(speed=793, codes=codes, elapsed=elapsed, turn=(55, 41))
        self.assertTrue(approach().fast.provisional_curve)
        for codes, elapsed in ((2, .57), (3, .52), (3, .61)):
            with self.subTest(codes=codes, elapsed=elapsed), self.assertRaises(ValueError):
                approach(codes, elapsed)

    def fast_right(self, *, optical=1199, turn=(57, 39), elapsed=.388482,
                   history=3, age=.06, reply=None, lane=1, codes=3, assist=False, baseline=(52, 43)):
        # Big Bang's first bend after the three codes on straight 36.
        route = (33, 36, 18, 18, 39, 40, 17, 20, 34)
        circuit = Circuit(tuple(Section(s.piece, "R" if s.kind == "L" else s.kind)
                                for s in make_map(route).sections))
        nav = Navigator(circuit, staged=True, high_speed=True, assist=assist, progressive=assist,
                        curve_samples=[[2, 2, *baseline]] * (history-1))
        initial = [(at, wheels(*baseline) if frame == boundary(18) else frame)
                   for at, frame in sequence(route)]
        run(nav, initial + [(9., code(33, speed=optical))])
        frames = [(9.06, boundary(33))]
        for i in range(3-codes, 3):
            fix = bytearray(code(36, lane=lane if i == 2 else 1, speed=optical))
            fix[2] += i
            frames.append((9.18+i*.13, fix))
        frames.append((9.44+age, boundary(36)))
        if reply is not None:
            frames.append((9.5+age, w.packet(0x36, bytes(4) + reply.to_bytes(2, "little"))))
        frames.append((9.44+age+elapsed, wheels(*turn)))
        self.assertEqual(run(nav, frames), [])
        return nav

    def skull(self, **changes):
        # 1,300 mm/s step. Optical 1,316 mm/s, 44 cm over 390 ms.
        settings = dict(assist=True, optical=1316, history=6, baseline=(49, 39),
                        turn=(53, 35), elapsed=.38959)
        return self.fast_right(**(settings | changes))

    def test_skull_trim_survives_one_matching_blind_turn(self):
        nav = self.skull()
        self.assertEqual(nav.assist.slot, 2)
        before = nav.fast.curves.snapshot()
        self.assertEqual(nav.fast.speed_curves, {2:1129})
        next_code = bytearray(code(39, speed=1100))
        next_code[2] += 1
        run(nav, [(10.26, wheels(49, 39)), (10.4, code(39, speed=1100))])
        self.assertIsNotNone(nav.assist)
        run(nav, [(10.54, next_code)])
        self.assertIsNone(nav.assist)
        self.assertTrue(nav.fast.assisted)
        self.assertEqual(nav.fast.curves.snapshot(), before)
        self.assertIsNone(self.skull(elapsed=.34).assist, "good timing needs no throttle change")

    def test_skull_assist_rejects_uncorroborated_motion(self):
        for change in (dict(history=1), dict(codes=2), dict(lane=2), dict(elapsed=.5),
                       dict(age=.9), dict(turn=(35, 53)), dict(turn=(58, 40))):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Ambiguous"):
                self.skull(**change)
        for pair in ((60, 50), (39, 49), (53, 35)):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                run(self.skull(), [(10.26, wheels(*pair))])

    def test_1200_curve_needs_a_matched_lap_and_stripe_before_scoring(self):
        nav = self.fast_right()
        self.assertEqual(nav.fast.speed_curves, {2:1236})
        self.assertTrue(nav.fast.provisional_curve)
        before = nav.fast.curves.snapshot()
        tail = [(10.29, wheels(51, 42)), (10.45, code(39, speed=1200)),
                (10.75, boundary(39)), (10.9, code(40, speed=1200)), (11.21, boundary(40)),
                (11.61, wheels(53, 42)), (12.01, wheels(52, 41)),
                (12.22, code(34, speed=1200)), (12.28, boundary(34))]
        self.assertEqual(run(nav, tail), [])
        self.assertTrue(nav.needs_stripe)
        lap, = run(nav, [(12.4, code(33, speed=1200))])
        self.assertEqual((lap.missed, lap.evidence), (4, "mapped wheels + stripe"))
        self.assertEqual(nav.fast.curves.snapshot(), before)
        self.assertFalse(nav.fast.speed_curves)
        # No stacking with a missing approach or a mismatched ordinary turn.
        with self.assertRaisesRegex(ValueError, "Missed the approach code"):
            run(self.fast_right(), tail[:-2] + [tail[-1]])
        with self.assertRaises(ValueError):
            run(self.fast_right(), [(10.29, wheels(57, 46))] + tail[1:])

    def test_wider_turns_require_matching_speed_history_and_direction(self):
        nav = self.fast_right(optical=1100, turn=(56, 39), elapsed=.43)
        self.assertEqual(nav.fast.speed_curves, {2:1105})
        for kwargs in (dict(optical=1049, turn=(56, 39), elapsed=.45),
                       dict(optical=1149), dict(reply=1080), dict(elapsed=.44),
                       dict(elapsed=.33), dict(age=.7), dict(lane=2), dict(history=2),
                       dict(turn=(39, 57)), dict(turn=(58, 39)), dict(turn=(59, 41)),
                       dict(turn=(54, 36))):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, "Ambiguous"):
                self.fast_right(**kwargs)

    def test_20_cm_difference_needs_full_straight_and_tighter_centre_distance(self):
        def approach(**changes):
            options = dict(turn=(57, 37), optical=1230, history=5, elapsed=.42035)
            return self.fast_right(**(options | changes))
        nav = approach()
        self.assertTrue(nav.fast.provisional_curve)
        self.assertEqual(nav.fast.speed_curves, {2:1118})
        self.assertTrue(approach(turn=(58, 39)).fast.provisional_curve)
        for change in (dict(codes=2), dict(optical=1149), dict(history=4), dict(age=.2),
                       dict(turn=(58, 37)), dict(turn=(59, 40)), dict(elapsed=.43)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                approach(**change)

    def test_fast_left_turn_uses_the_same_speed_limits(self):
        nav = self.big_bang(seed=[[2, 2, 38, 47]])
        self.assertEqual(self.big_bang_turn(nav, speed=1200, optical=1210, elapsed=.35, turn=(33, 51)), [])
        self.assertEqual(nav.fast.speed_curves, {2:1200})

    def silent_return(self, *, third=2, approach=(34, 34), turn=(37, 49)):
        middle = bytearray(code(40, speed=886))
        middle[2] += 1
        last = bytearray(code(40, speed=878))
        last[2] += third
        return [(14., code(33, speed=843)), (14.061, boundary(33)),
                (14.511, wheels(37, 48)), (15.021, wheels(36, 47)),
                (15.262, code(40, speed=848)), (15.441, middle), (15.622, last),
                (15.682, boundary(40)), (16.161, wheels(*turn)), (16.641, wheels(36, 49)),
                (17.033, wheels(*approach))]

    def test_learned_arcs_and_full_straight_can_wait_for_33_without_34(self):
        nav = self.big_bang()
        self.assertEqual(run(nav, self.silent_return()), [])
        self.assertTrue(nav.needs_stripe)
        self.assertTrue(nav.confirmation_expired(17.39))
        lap, = run(nav, [(17.301, code(33, speed=850))])
        self.assertEqual((lap.missed, lap.evidence), (5, "learned curves + stripe"))
        self.assertEqual(nav.fast.learned, [])

    def test_missing_approach_requires_strong_curve_straight_and_stripe_evidence(self):
        for kwargs in (dict(third=1), dict(approach=(34, 37)), dict(turn=(42, 51)),
                       dict(turn=(36, 50))):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                run(self.big_bang(), self.silent_return(**kwargs))
        with self.assertRaises(ValueError):
            run(self.big_bang(starts=(7.,)), self.silent_return())
        for last in [(17.4, code(33)), (17.2, boundary(33)), (17.21, code(33, lane=2))]:
            with self.subTest(last=last), self.assertRaises(ValueError):
                run(self.big_bang(), self.silent_return() + [last])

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

    def test_progressive_restart_needs_a_fresh_correctly_oriented_anchor(self):
        def attempt():
            return Navigator(make_map(), staged=True, high_speed=True, progressive=True)
        carried = [(0., wheels(52, 53))]
        nav = attempt()
        self.assertFalse(run(nav, carried + [(.326, code(33, speed=704)), (.386, boundary(33))]))
        self.assertEqual(nav.index, 1)
        for bad in [(.5, code(33, speed=650)), (.3, code(33, flags=64, speed=650)),
                    (.3, code(17, speed=650)), (.3, boundary(33)), (.3, code(33, speed=0))]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                run(attempt(), carried+[bad])
        for first in [(11, 11), (27, 26)]:
            pair = [(0., wheels(*first)), (.39, boundary(33))]
            with self.assertRaises(ValueError):
                run(attempt(), pair + [(.7, code(18, speed=650))])
            with self.assertRaises(ValueError):
                run(attempt(), pair + [(.7, boundary(17))])
            nav = attempt()
            start = pair + [(.69, code(17, speed=650)), (1.1, boundary(17))]
            self.assertFalse(run(nav, start))
            self.assertEqual(nav.index, 2)
            self.assertFalse(nav.fast.reference)
            lap, = run(nav, list(sequence(SIX[2:], start=1.5)) + [(6.5, code(33))])
            self.assertEqual(lap.evidence, "optical")
            self.assertFalse(nav.fast.reference)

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
