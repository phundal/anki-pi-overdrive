"""Bounded optical acquisition and recovery with synthetic vehicle notifications."""
import unittest
from unittest.mock import patch

from overdrive import protocol as wire
from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive, CRAWL_SPEED
from overdrive.race import Entry
from overdrive.replay import Replay
from overdrive.track import Navigator
from tests import confirm_map
from tests.test_mapping import SIX, make_map, run
from tests.test_race import boundary, code


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.
        for module in ("drive", "race"):
            self.enterContext(patch(f"overdrive.{module}.monotonic", lambda: self.now))
        self.rows = []
        self.c = Console(race=True, quick=True, speed_limit=wire.MAX_SPEED,
                         trace=lambda *r: self.rows.append((self.now, *r)))
        self.r = self.c.race
        confirm_map(self.c)
        self.p = self.c.attach("Mock")
        self.d = d = self.p.drive = Drive(Vehicle("test", 12, None), self.c.stop_all, self.c.trace,
                                          speed_limit=self.c.speed_limit)
        d.ready = True
        d.on_position = lambda t: self.r.position(self.p, t)
        d.on_transition = lambda t: self.r.transition(self.p, t)
        d.on_position_timeout = self.r.navigation_error
        self.p.sample(0, 0, self.now)

    def advance(self, seconds, gas=0, brake=0):
        end = self.now + seconds
        while self.now < end:
            self.now = min(end, self.now+.02)
            self.p.sample(gas, brake, self.now)
            self.c.poll()
            self.d.check_position(self.now)

    def send(self, data):
        self.d._notification(None, data)

    def test_manual_curve_assist_limits_only_throttle_then_returns_control(self):
        for race in (True, False):
            with self.subTest(race=race):
                rows = []
                c = Console(race=race, speed_limit=800, trace=lambda *row: rows.append(row))
                confirm_map(c)
                p = c.attach("DS4")
                d = p.drive = Drive(Vehicle("car", 8, None), c.stop_all, c.trace, speed_limit=800)
                d.ready = True
                p.sample(0, 0, self.now)
                self.assertFalse(d.arm())
                if race:
                    c.race.entries[1] = Entry(c.race.driving_course(d))
                    c.race.change("Racing", "Go")
                d.on_position = lambda t: c.mapper.position(p, t)
                d.on_transition = lambda t: c.mapper.transition(p, t)
                def feed(packet, dt=.2):
                    self.now += dt
                    p.sample(1, 0, self.now)
                    d._notification(None, packet)
                for piece in SIX:
                    feed(code(piece, speed=800) + boundary(piece))
                feed(code(33, speed=800) + boundary(33))
                feed(code(17, speed=800), .26)
                feed(wire.packet(0x29, bytes(14) + bytes((35, 49))), .265)
                self.assertEqual((d.target, d.curve_limit, d.request), (680, 680, 0))
                self.assertTrue(d.steer(1))
                self.assertFalse(d.request)
                p.sample(.3, 0, self.now)
                self.assertLess(d.target, 300)
                p.sample(1, 1, self.now)
                self.assertEqual(d.target, 0)
                p.sample(1, 0, self.now)
                self.assertEqual(d.target, 680)
                fix = bytearray(code(18, speed=690))
                feed(fix)
                self.assertEqual(d.target, 680)
                fix[2] += 1
                feed(fix)
                p.sample(.0, .0, self.now)
                self.assertEqual((d.curve_limit, d.target), (0, 0))
                p.sample(1, 0, self.now)
                self.assertEqual(d.target, 800)
                expected = ["curve_assist", "curve_progress", "curve_clear"] if race else [
                    "curve_assist", "curve_clear"]
                self.assertEqual([kind for _,kind,_ in rows if kind.startswith("curve_")], expected)
                feed(boundary(18))
                second = bytearray(code(40, speed=650))
                second[2] += 1
                feed(code(40, speed=650))
                feed(second + boundary(40))
                for piece in SIX[4:]:
                    feed(code(piece, speed=650) + boundary(piece))
                feed(code(33, speed=650))
                self.assertTrue(d.armed, c.message)
                if race:
                    self.assertEqual(c.race.entries[1].laps, 2)
                else:
                    self.assertFalse(c.mapper.entries)
                c.stop_all()

    def quick(self):
        self.send(bytes.fromhex("053f01000000"))
        self.c.command(self.p, "confirm")
        self.advance(.27)
        self.assertEqual(self.d.target, CRAWL_SPEED)

    def start_reacquisition(self):
        self.r.entries[1] = Entry(self.r.driving_course(self.d), laps=2)
        self.assertFalse(self.d.arm())
        self.r.change("Racing", "Go")
        self.advance(.05, 1)
        self.send(code(33, speed=800))
        self.advance(.2, 1)
        self.send(boundary(33))
        self.advance(.2, 1)
        self.send(code(17, speed=1000))
        self.advance(.2, 1)
        self.send(wire.packet(0x29, bytes(14) + bytes((35, 50))))
        self.assertEqual(self.d.curve_limit, 500)
        self.assertEqual(self.r.entries[1].laps, 2)

    def test_duplicate_marks_cannot_renew_second_fix_deadline(self):
        self.start_reacquisition()
        self.advance(1.1, 1)
        first = code(18, speed=500)
        self.send(first)
        deadline = self.d.curve_until
        self.assertAlmostEqual(deadline, self.now + 1.25)
        for _ in range(3):
            self.advance(.4, 1)
            self.send(first)
            self.assertEqual((self.d.target, self.d.curve_until), (500, deadline))
        self.advance(.06, 1)
        self.assertFalse(self.d.armed)
        self.assertIn("second track code", self.c.message)
        self.assertEqual(self.d.curve_until, 0)

    def test_wheels_and_pings_alone_cannot_extend_first_fix_deadline(self):
        self.start_reacquisition()
        original = self.d.curve_until
        self.advance(.8, 1)
        self.send(boundary(18))
        self.advance(.6, 1)
        self.send(wire.packet(0x17))
        self.assertEqual(self.d.curve_until, original)
        self.advance(.11, 1)
        self.assertFalse(self.d.armed)
        self.assertIn("first track code", self.c.message)

    def test_bad_fix_or_explicit_track_loss_still_stops_during_confirmation(self):
        for packet in (wire.packet(0x2b), code(18, flags=0x20), code(36, speed=500)):
            with self.subTest(packet=packet):
                self.setUp()
                self.start_reacquisition()
                self.advance(1.1, 1)
                self.send(code(18, speed=500))
                self.advance(.5, 1)
                self.send(packet)
                self.assertFalse(self.d.armed)
                self.assertTrue(self.d.need_stop)

    def racing(self):
        self.r.entries[1] = Entry(Navigator(self.r.track, staged=True))
        self.r.change("Countdown", "Ready")
        self.assertFalse(self.d.arm())
        self.r.change("Racing", "Start")
        self.advance(.05, 1)
        self.send(code(33))
        self.advance(.22, 1)
        self.send(boundary(33))
        self.advance(.3, 1)
        self.send(code(17))

    def missing_curve(self):
        self.racing()
        self.advance(.06, 1)
        self.send(boundary(17))
        self.advance(.99, 1)
        self.send(boundary(18))
        self.advance(.5, 1)
        self.assertTrue(self.d.recovering)
        self.assertEqual(self.d.target, CRAWL_SPEED)
        self.assertTrue(self.d.steer(1))
        self.assertFalse(self.d.request)

    def test_guardian_first_code_after_wait_and_1884_ms_of_motion(self):
        self.quick()
        self.advance(1.884)
        self.send(bytes.fromhex("10270b1100000000a90007ffff00000000"))
        self.assertTrue(self.d.armed)
        self.assertEqual(self.d.target, 500)
        self.assertTrue(any(e == "recovered" for _,_,e,_ in self.rows))

    def test_one_valid_exit_can_buy_half_a_second_at_crawl(self):
        self.quick()
        self.advance(.31)
        self.send(boundary(17))
        self.advance(1.92)
        self.assertTrue(self.d.armed)
        self.send(code(40))
        self.assertEqual(self.d.target, 500)
        self.advance(2.05)
        self.assertFalse(self.d.armed, "Initial grace must not extend later gaps")
        self.assertFalse(self.r.quick)

    def guardian_start(self):
        # Recorded intervals relative to Guardian's 180 mm/s request.
        self.send(bytes.fromhex("053f00000000"))
        self.c.command(self.p, "confirm")
        self.advance(.26)
        self.advance(.796)
        self.send(bytes.fromhex("053f01000000"))
        self.advance(.390)
        self.send(bytes.fromhex("1129000000000000ffff0000090024001313"))
        self.advance(.661)
        self.send(bytes.fromhex("053f01000100"))
        self.advance(.16)

    def test_guardian_short_exit_buys_time_but_never_locates_the_stripe(self):
        self.guardian_start()
        self.assertEqual(self.r.phase, "Quick lineup")
        self.assertEqual(self.d.target, CRAWL_SPEED)
        self.assertIsNone(self.r.entries[1].course.index)
        self.assertFalse(self.r.entries[1].arrived)
        self.assertEqual(self.r.entries[1].laps, 0)
        self.advance(.22)
        self.send(code(17))
        self.assertTrue(self.d.armed)
        self.assertEqual(self.d.target, 500)
        self.assertEqual(self.r.entries[1].laps, 0)

    def test_guardian_no_code_stops_with_battery_advice_and_fallback(self):
        self.guardian_start()
        self.advance(.50)
        self.assertFalse(self.d.armed)
        self.assertFalse(self.r.quick)
        self.assertTrue(self.d.need_stop)
        self.assertIn("Quick Lineup", self.c.message)
        self.assertIn("2.5s", self.c.message)
        self.assertIn("Low battery", self.c.message)
        self.assertIn("Formation Lap", self.c.message)
        replay = Replay(track=make_map())
        for at, _, event, value in self.rows:
            replay.receive(at, event, value)
        self.assertIn("Quick Lineup", replay.summary())
        self.assertIn("0 fixes · 1 boundary", replay.summary())
        self.assertIn("Low battery", replay.summary())
        self.assertNotIn("track scan", replay.summary())

    def test_short_exit_cannot_use_old_on_track_flag_or_extend_a_scan(self):
        self.quick()
        self.advance(1.18)
        self.send(boundary(33))
        self.assertFalse(self.d.first_fix_grace)
        self.advance(.84)
        self.assertFalse(self.d.armed)
        self.d.need_stop = False
        self.p.sample(0, 0, self.now)
        self.c.command(self.p, "map")
        self.c.command(self.p, "confirm")
        self.advance(.75)
        self.send(bytes.fromhex("053f01000000"))
        self.advance(.4)
        self.send(boundary(33))
        self.advance(.88)
        self.assertFalse(self.d.armed)
        self.assertIn("Track scan", self.c.message)
        self.assertIn("No first track code", self.c.message)
        self.assertEqual(self.r.track, make_map())

    def test_guardian_disconnected_scan_preserves_map_and_failure(self):
        self.send(bytes.fromhex("053f01000100"))
        self.c.command(self.p, "map")
        self.c.command(self.p, "confirm")
        for packet in ("10270421000000003d0107ffff00002c01", "1129000000000000ffff000000004e001716",
                       "1027081100000000340107ffff00002c01", "1027091100000000500107ffff00002c01",
                       "1129000000000000ffff0000ff001d002328", "1027081200000000260107ffff00002c01",
                       "1027091200000000360107ffff00002c01", "1129000000000000ffff0000ff0000002329",
                       "10270c2800000000280107ffff00002c01"):
            self.advance(.3)
            self.send(bytes.fromhex(packet))
        self.assertEqual(self.d.telemetry.reports, 6)
        self.assertEqual(self.d.telemetry.transitions, 3)
        self.assertEqual(self.r.phase, "Scanning")
        self.d._disconnect(None)
        self.d._disconnect(None)
        self.assertFalse(self.d.armed)
        self.assertFalse(self.c.new_scan)
        self.assertEqual(self.r.track, make_map())
        self.assertIn("Track scan", self.c.message)
        self.assertIn("disconnected", self.c.message)
        self.assertIn("Low battery", self.c.message)
        self.assertEqual([v for _,_,e,v in self.rows if e == "trial_end"],
                         [self.c.message.removeprefix("Track scan · ")])
        self.assertEqual(sum(e == "lost" for _,_,e,_ in self.rows), 1)

    def test_quick_can_bridge_one_mapped_tile_but_never_an_unread_stripe(self):
        self.quick()
        self.send(code(40))
        self.send(boundary(40))
        self.advance(.8)
        self.send(boundary(18))
        self.assertEqual(self.d.target, CRAWL_SPEED)
        self.advance(.2)
        self.send(code(20))
        self.assertEqual(self.d.target, 500)
        self.send(boundary(20))
        self.advance(.5)
        self.send(boundary(34))
        self.assertFalse(self.d.armed)
        self.assertFalse(self.r.quick)

    def test_quick_rejects_consecutive_missed_tiles(self):
        self.quick()
        self.send(code(17))
        self.send(boundary(17))
        self.advance(.6)
        self.send(boundary(18))
        self.advance(.6)
        self.send(boundary(40))
        self.assertFalse(self.d.armed)
        self.assertFalse(self.r.quick)

    def test_pings_and_ambiguous_wheels_do_not_extend_startup(self):
        self.quick()
        self.send(wire.packet(0x29, bytes(16)))
        self.advance(1.85)
        self.send(wire.packet(0x17))
        self.advance(.2)
        self.assertFalse(self.d.armed)
        self.assertIn("first track code", self.c.message)

    def test_late_first_code_never_rearms(self):
        self.quick()
        self.send(boundary(17))
        self.advance(2.53)
        self.send(code(40))
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.d.armed)
        self.assertFalse(self.d.target)

    def test_guardian_2038_ms_racing_gap_recovers_without_synthetic_laps(self):
        self.missing_curve()
        self.advance(.488, 1)
        self.send(bytes.fromhex("10272f28c64bb341f701070000fa00f401"))
        self.assertFalse(self.d.recovering)
        self.advance(.05, 1)
        self.assertEqual(self.d.target, wire.MAX_SPEED)
        self.assertEqual(self.r.entries[1].laps, 0)
        replay = Replay(track=make_map())
        for at, tag, event, value in self.rows:
            replay.receive(at, event, value)
        self.assertFalse(replay.reviews)
        self.assertFalse(replay.passes)
        self.assertEqual(replay.run.index, 3)

    def test_brake_and_repeated_wheel_data_cannot_renew_a_gap(self):
        self.missing_curve()
        self.advance(.1, 1, 1)
        self.assertEqual(self.d.target, 0)
        self.advance(.25, 1)
        self.assertEqual(self.d.target, CRAWL_SPEED)
        self.send(boundary(40))
        self.advance(.65, 1)
        self.assertFalse(self.d.armed)
        self.assertEqual(self.d.target, 0)
        self.assertIn("slow recovery", self.c.message)

    def test_unverified_gap_stops_at_two_seconds(self):
        self.racing()
        self.advance(2.08, 1)
        self.assertFalse(self.d.armed)
        self.assertFalse(self.d.recovering)
        self.assertIn("No position reports", self.c.message)

    def test_track_loss_and_charging_always_override_recovery(self):
        for packet in (wire.packet(0x2b), bytes.fromhex("053f00000000"), bytes.fromhex("053f01010000")):
            with self.subTest(packet=packet):
                self.setUp()
                self.missing_curve()
                self.send(packet)
                self.assertFalse(self.d.armed)
                self.assertTrue(self.d.need_stop)
                self.send(code(40))
                self.assertEqual(self.d.target, 0)

    def test_manual_parked_flag_change_is_capped_and_not_treated_as_track_loss(self):
        self.send(bytes.fromhex("053f00000001"))
        self.d.arm()
        self.advance(.34, 1)
        self.send(bytes.fromhex("053f00000000"))
        self.advance(.1, 1)
        self.assertEqual(self.d.target, CRAWL_SPEED)
        self.send(bytes.fromhex("053f01000100"))
        self.assertTrue(self.d.telemetry.battery_low)
        self.advance(.05, 1)
        self.assertEqual(self.d.target, wire.MAX_SPEED)
        self.send(bytes.fromhex("053f00000000"))
        self.assertFalse(self.d.armed)

    def test_manual_parked_status_needs_confirmation_within_original_budget(self):
        self.send(bytes.fromhex("053f00000001"))
        self.d.arm()
        self.advance(.12, 1)
        self.send(bytes.fromhex("053f00000000"))
        self.advance(.38, 1)
        self.send(bytes.fromhex("053f00000000"))
        self.advance(.15, 1)
        self.assertFalse(self.d.armed)
        self.assertIn("did not acquire", self.c.message)

    def test_new_scan_needs_two_distinct_curve_readings_for_borderline_turn(self):
        first = bytes.fromhex("10270a11000000002b0107ffff00002c01")
        second = bytes.fromhex("10270b1100000000300107ffff00002c01")
        exit_packet = bytes.fromhex("1129000000000000ffff0000ff0000002529")
        def scan(a, b):
            nav = Navigator(park=True)
            run(nav, [(0,code(33)), (.2,boundary(33)), (.8,a), (1.3,b), (1.4,exit_packet)])
            return nav
        self.assertEqual(scan(first, second).scan[-1].kind, "L")
        for a,b in ((first,first), (second,first), (code(17, 2),second)):
            with self.assertRaises(ValueError):
                scan(a,b)
