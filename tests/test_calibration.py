"""Autonomous runs use recorded sensor frames, a fake clock and no radio."""
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from overdrive.analysis import Trial, write_analysis
from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive
from overdrive.replay import reconstruct
from overdrive.track import Pass
from tests import confirm_map
from tests.test_mapping import SIX, make_map
from tests.test_race import boundary, code


class Log:
    failed = False

    def __init__(self, clock):
        self.clock = clock
        self.rows = []

    def __call__(self, tag, kind, value):
        self.rows.append((self.clock(), tag, kind, value))

    def replay(self, path):
        with path.open("x", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(("seconds", "tag", "event", "value"))
            writer.writerows(self.rows)
        return reconstruct(path)


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.
        self.log = Log(lambda: self.now)
        for module in ("drive", "race", "calibration"):
            self.enterContext(patch(f"overdrive.{module}.monotonic", lambda: self.now))
        self.c = Console(trace=self.log, calibrate=True, laps=2, speed=250)
        self.r = self.c.race
        self.p = self.connect(1)

    def connect(self, number):
        p = self.c.players[number-1]
        d = Drive(Vehicle(f"tag{number}", 14, None), self.c.stop_all, self.log)
        p.drive = d
        d.ready = True
        d.on_position = lambda t: self.r.position(p, t)
        d.on_transition = lambda t: self.r.transition(p, t)
        self.log(d.vehicle.tag, "claim", f"P{number} Big Bang")
        p.sample(0, 0, self.now)
        return p

    def start(self):
        if self.c.track_step:
            confirm_map(self.c)
        self.c.command(self.p, "prepare")
        self.assertEqual(self.r.phase, "Test setup")
        self.assertFalse(self.p.drive.armed)
        self.c.command(self.p, "confirm")
        self.assertEqual(self.r.phase, "Sampling")
        self.assertTrue(self.p.drive.automatic)

    def frame(self, packet, p=None):
        self.now += .2
        for player in self.r.drivers:
            player.sample(0, 0, self.now)
        (p or self.p).drive._notification(None, packet)
        self.c.poll()

    def lap(self, missing=()):
        for index, piece in enumerate(SIX):
            if index not in missing:
                self.frame(code(piece))
            self.frame(boundary(piece))

    def test_setup_required_ignores_throttle_and_steering(self):
        self.c.command(self.p, "confirm")
        self.assertFalse(self.p.drive.armed)
        self.start()
        self.p.sample(1, 0, self.now)
        self.c.command(self.p, "left")
        self.assertEqual((self.p.drive.target, self.p.drive.request), (250, 0))
        self.c.command(self.p, "stop")
        self.c.command(self.p, "confirm")
        self.assertFalse(self.p.drive.armed)
        self.assertEqual(self.p.drive.target, 0)

    def test_first_33_with_full_straight_wheels_does_not_score_departure(self):
        self.start()
        self.frame(bytes.fromhex("1027072100000000430107ffff00002c01"))
        self.frame(bytes.fromhex("1129000000000000ffff00002c014adc3638"))
        self.assertTrue(self.p.drive.armed)
        self.assertEqual(self.r.entries[1].laps, 0)
        for piece in SIX[1:]:
            self.frame(code(piece) + boundary(piece))
        self.frame(code(33))
        self.assertEqual(self.r.track, make_map())
        self.assertEqual(self.r.entries[1].laps, 1)
        # Full straight wheel distances remain invalid for a later 33.
        self.frame(boundary(40))
        self.assertFalse(self.p.drive.armed)
        self.assertIn("geometry", self.c.message)

    def test_repeat_parked_status_is_bounded_and_real_loss_is_immediate(self):
        self.frame(bytes.fromhex("053f00000001"))
        self.start()
        self.frame(bytes.fromhex("053f00000000"))
        self.assertTrue(self.p.drive.armed)
        self.frame(bytes.fromhex("053f01000000"))
        self.assertIsNone(self.p.drive.acquire_deadline)
        self.frame(bytes.fromhex("053f00000000"))
        self.assertFalse(self.p.drive.armed)
        self.assertIn("lost the track", self.c.message)

    def test_parked_status_deadline_never_renews(self):
        self.frame(bytes.fromhex("053f00000001"))
        self.start()
        self.frame(bytes.fromhex("053f00000000"))
        self.frame(bytes.fromhex("053f00000000"))
        self.assertTrue(self.p.drive.armed)
        self.now += .25
        self.p.sample(0, 0, self.now)
        self.assertTrue(self.p.drive.need_stop)
        self.assertIn("did not acquire", self.c.message)

    def test_explicit_track_loss_during_acquisition_stops(self):
        self.frame(bytes.fromhex("053f00000001"))
        self.start()
        self.frame(bytes.fromhex("053f00000000"))
        self.frame(bytes.fromhex("012b"))
        self.assertFalse(self.p.drive.armed)
        self.assertTrue(self.p.drive.need_stop)

    def test_scans_from_unlabeled_wheel_exits_find_the_next_stripe(self):
        for first, tail in ((bytes.fromhex("1129000000000000ffff00002c016e521918"), SIX[1:]),
                            (bytes.fromhex("1129000000000000ffff00002c014566272e"), SIX[2:])):
            with self.subTest(first=first):
                self.p.drive.need_stop = False
                self.p.sample(0, 0, self.now)
                self.c.command(self.p, "map")
                self.c.command(self.p, "confirm")
                self.frame(first)
                for piece in tail:
                    self.frame(code(piece) + boundary(piece))
                self.assertEqual(self.r.phase, "Scanning")
                self.assertFalse(self.r.entries[1].course.scan)
                self.lap()
                self.assertEqual(self.r.phase, "Lobby")
                self.assertEqual(self.r.track, make_map())
                self.assertTrue(self.p.drive.need_stop)

    def test_mid_track_solo_seeks_before_counting(self):
        self.start()
        for piece in SIX[2:]:
            self.frame(code(piece) + boundary(piece))
        self.frame(code(33))
        self.assertEqual(self.r.entries[1].laps, 0)
        self.assertEqual(self.r.track, make_map())
        self.lap()
        self.frame(code(33))
        self.assertEqual(self.r.entries[1].laps, 1)
        self.assertEqual(self.r.track, make_map())

    def test_stops_without_readings_are_in_attempt_history(self):
        self.start()
        self.c.stop_all("Calibration interrupted")
        self.p.drive.need_stop = False
        self.p.sample(0, 0, self.now)
        self.c.command(self.p, "map")
        self.c.command(self.p, "confirm")
        self.frame(boundary(17))
        self.c.stop_all("Scan cancelled")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions = self.log.replay(root / "failed.csv")
            r, = sessions.values()
            out = write_analysis(root/"analysis", sessions, r.summary())
            with (out/"attempts.csv").open() as f:
                attempts = list(csv.DictReader(f))
            self.assertEqual([a["phase"] for a in attempts], ["Sampling", "Scanning"])
            self.assertEqual([a["result"] for a in attempts], ["Calibration interrupted", "Scan cancelled"])
            self.assertEqual([a["boundaries"] for a in attempts], ["0", "1"])
            self.assertIn("Trial 2", r.summary())

    def test_solo_uses_verified_route_counts_only_confirmed_and_exports(self):
        self.start()
        self.lap()
        self.c.command(self.p, "mark")
        self.c.command(self.p, "mark")
        self.assertEqual(self.r.entries[1].laps, 0)
        self.frame(code(33))
        self.assertEqual(self.r.track, make_map())
        self.lap(missing={1})
        self.frame(boundary(33))
        self.assertEqual(self.r.phase, "Complete")
        self.assertEqual(self.r.entries[1].recovered, 1)
        self.assertTrue(self.p.drive.need_stop)
        self.assertEqual(self.p.drive.target, 0)
        self.c.command(self.p, "mark")
        self.now += 3
        self.c.command(self.p, "mark")
        self.assertEqual(len(self.r.marks[1]), 2)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions = self.log.replay(root / "trial.csv")
            r, = sessions.values()
            trial, = r.trials
            self.assertEqual((trial.target, trial.speed, trial.live), (2, 250, 2))
            self.assertEqual(trial.outcome, "target reached")
            self.assertIn("2 paired", r.summary())
            self.assertIn("1 direct · 1 recovered", r.summary())
            out = write_analysis(root/"analysis", sessions, r.summary())
            with (out/"laps.csv").open() as f:
                laps = list(csv.DictReader(f))
            self.assertEqual([x["match"] for x in laps], ["paired"] * 2)
            self.assertEqual(laps[1]["missed_sections"], "1")
            self.assertEqual(laps[1]["evidence"], "approach + wheels")
            with (out/"sections.csv").open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual({s["slot"] for s in rows if s["piece"] == "18"}, {"2", "4"})
            self.assertEqual([s["expected"] for s in rows if s["fixes"] == "0"], ["17", "33"])
            with self.assertRaises(FileExistsError):
                write_analysis(out, sessions, "replace")

    def test_map_required_for_fleet_and_shared_lane_aborts(self):
        p2 = self.connect(2)
        self.c.command(self.p, "prepare")
        self.assertEqual(self.r.phase, "Lobby")
        self.r.track = make_map()
        self.start()
        self.frame(code(33))
        self.frame(code(33), p2)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertIn("Shared lane", self.c.message)
        self.assertTrue(all(p.drive.need_stop and not p.drive.target for p in self.r.drivers))

    def test_distinct_lane_finish_each_vehicle(self):
        p2 = self.connect(2)
        self.r.laps = 1
        self.r.track = make_map()
        self.start()
        for piece in SIX:
            for p in (self.p, p2):
                self.frame(code(piece, p.number) + boundary(piece), p)
        self.frame(code(33), self.p)
        self.assertFalse(self.p.drive.armed)
        self.assertTrue(p2.drive.armed)
        self.frame(code(33, 2), p2)
        self.assertEqual(self.r.phase, "Complete")
        self.assertTrue(all(p.drive.need_stop for p in self.r.drivers))

    def test_partial_mapping_error_is_recorded(self):
        self.c.command(self.p, "map")
        self.c.command(self.p, "confirm")
        self.assertEqual(self.r.phase, "Scanning")
        self.frame(code(33))
        self.frame(boundary(33))
        self.frame(code(17))
        self.frame(boundary(40))
        self.assertEqual(self.r.phase, "Lobby")
        self.assertIsNone(self.r.track)
        with tempfile.TemporaryDirectory() as directory:
            r, = self.log.replay(Path(directory) / "trial.csv").values()
            sample = r.trials[0].samples[-1]
            self.assertEqual((sample["piece"], sample["left_cm"]), (17, 56))
            self.assertIn("disagree", sample["error"])
            self.assertIn("disagree", r.trials[0].outcome)

    def test_bad_optical_code_is_exportable_without_a_boundary(self):
        self.start()
        self.frame(code(33))
        self.frame(boundary(33))
        self.frame(code(17))
        self.frame(code(40))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions = self.log.replay(root / "failed.csv")
            r, = sessions.values()
            self.assertIn("Missing piece boundary", r.summary())
            out = write_analysis(root/"analysis", sessions, r.summary())
            self.assertIn("Missing piece boundary", (out/"sections.csv").read_text())

    def test_boundary_timeout_with_repeated_optical_fixes(self):
        self.start()
        for _ in range(32):
            self.frame(code(33))
        self.assertEqual(self.r.phase, "Lobby")
        self.assertIn("boundary", self.c.message)

    def test_brake_stops_automatic_drive(self):
        self.start()
        self.p.sample(0, 1, self.now)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertTrue(self.p.drive.need_stop)

    def test_logging_failure_prevents_motion_and_stops_running_vehicle(self):
        confirm_map(self.c)
        self.log.failed = True
        self.c.command(self.p, "prepare")
        self.assertEqual(self.r.phase, "Lobby")
        self.log.failed = False
        self.start()
        self.log.failed = True
        self.c.poll()
        self.assertFalse(self.p.drive.armed)

    def test_watchdogs(self):
        for elapsed, from_line, reason in [(2.2, 2.2, "position"), (50, 50, "time limit"),
                                            (241, 1, "time limit")]:
            with self.subTest(elapsed=elapsed):
                self.p.drive.need_stop = False
                self.p.sample(0, 0, self.now)
                self.start()
                self.r.since -= elapsed
                self.r.last_line[1] = self.now - from_line
                self.c.poll()
                self.assertIn(reason, self.c.message)
                self.assertFalse(self.p.drive.armed)

    def test_bounds(self):
        for laps, speed in ((21, 300), (0, 300), (1, 199), (1, 301)):
            with self.assertRaises(ValueError):
                Console(calibrate=True, speed=speed, laps=laps)

    def test_observer_matching_never_shifts_the_next_lap(self):
        t = Trial(0, "test", "Sampling", 3, 300)
        t.passes = [Pass(at, "optical", 0, at+.3) for at in (10, 20, 30)]
        self.assertIn("unverified", " ".join(t.summary(1)))
        t.marks = [10.2, 14, 30.3, 30.1]
        self.assertEqual(t.compare(), ({0: 10.2, 2: 30.1}, [14, 30.3]))
        self.assertEqual([s["match"] for s in t.lap_rows()],
                         ["paired", "detection only", "paired", "mark only", "mark only"])
