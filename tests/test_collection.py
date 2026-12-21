"""Data collection holds one target even after the navigator rejects a lap."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from overdrive import protocol as w
from overdrive.analysis import write_analysis
from overdrive.calibration import MAX_SECONDS
from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive
from overdrive.saved_track import TrackStore
from tests.test_calibration import Log
from tests.test_fast_tracking import wheels
from tests.test_mapping import make_map, SIX
from tests.test_race import code, boundary


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.now = 10.
        for module in ("drive", "race", "calibration"):
            self.enterContext(patch(f"overdrive.{module}.monotonic", lambda: self.now))
        self.log = Log(lambda: self.now)
        self.log("", "mode", "hardware")
        TrackStore(self.root, False).save(make_map())
        self.c = Console(trace=self.log, calibrate=True, storage=self.root)
        self.r = self.c.race
        self.p = self.c.focus
        self.d = self.p.drive = Drive(Vehicle("sample-000111", 9, None), self.c.stop_all, self.log)
        self.d.on_position = lambda t: self.r.position(self.p, t)
        self.d.on_transition = lambda t: self.r.transition(self.p, t)
        self.d.ready = True
        self.log(self.d.vehicle.tag, "claim", "P1 Skull")
        self.c.accept_track()
        self.c.command(self.p, "test_mode")
        self.c.command(self.p, "test_mode")
        self.assertTrue(self.r.collecting)

    def start(self, target=1250):
        self.r.set_value("collect_speed", target)
        self.p.sample(0, 0, self.now)
        self.c.command(self.p, "prepare")
        self.assertEqual(self.r.phase, "Test setup")
        self.assertFalse(self.d.armed)
        self.c.command(self.p, "confirm")
        self.assertTrue(self.d.collecting and self.d.armed and self.d.testing)
        self.assertEqual(self.d.target, target)
        self.d.test_written = target
        self.log(self.d.vehicle.tag, "tx", w.test_speed(target).hex())

    def frame(self, packet, dt=.2):
        self.now += dt
        self.p.sample(0, 0, self.now)
        self.d._notification(None, packet)
        self.c.poll()

    def lap(self):
        for piece in SIX:
            self.frame(code(piece, speed=self.d.target) + boundary(piece))
        self.frame(code(33, speed=self.d.target))

    def test_unscored_relock_raw_export_and_second_trial(self):
        self.start()
        self.lap()
        self.frame(boundary(33))
        self.frame(wheels(76, 67))
        self.assertTrue(self.r.collection.waiting)
        self.assertIn("stripe", self.r.hint(self.p))
        self.frame(wheels(76, 67), .01)
        self.frame(code(40, lane=3, speed=1260))
        self.c.command(self.p, "mark")
        self.lap()
        self.assertEqual(self.r.collection.crossings, 2)
        self.assertFalse(self.r.collection.waiting)
        self.assertEqual(self.r.entries[1].laps, 0)
        self.assertEqual(self.d.target, 1250)
        self.c.stop_all()
        self.assertFalse(self.d.collecting)
        self.d.need_stop = False
        self.start(800)
        self.frame(code(33))
        self.c.stop_all()
        self.assertFalse(self.r.profiles.pending)
        self.assertFalse(self.c.store.profiles_path.exists())
        sessions = self.log.replay(self.root/"run.csv")
        replay, = sessions.values()
        first, second = replay.trials
        self.assertFalse(replay.passes)
        self.assertEqual((first.phase, first.speed, second.speed), ("Data collection", 1250, 800))
        self.assertIn("Candidate laps 2", replay.summary())
        out = write_analysis(self.root/"analysis", sessions, replay.summary())
        with (out/"telemetry.csv").open() as f:
            rows = list(csv.DictReader(f))
        rejected = [r for r in rows if r["left_cm"] == "76"]
        self.assertEqual(len(rejected), 2)
        self.assertEqual(rejected[0]["replay_event"], "would_stop")
        self.assertEqual((rejected[0]["mean_cm"], rejected[0]["split_cm"]), ("71.5", "9"))
        self.assertEqual(rejected[1]["exit_gap_s"], "0.01")
        self.assertTrue(any(r["event"] == "mark" for r in rows))
        self.assertTrue(any(r["event"] == "would_stop" for r in rows))
        fix, = [r for r in rows if r["speed_mm_s"] == "1260"]
        self.assertEqual((fix["raw_lane"], fix["lane"]), ("4", "2"))
        self.assertEqual(rows[-1]["written_mm_s"], "800")
        self.assertEqual((out/"laps.csv").read_text().count("\n"), 1)

    def test_observes_assist_without_applying_it_or_promoting(self):
        self.start(1000)
        self.lap()
        self.frame(boundary(33))
        self.frame(code(17, speed=1000), .22)
        self.frame(wheels(33, 51))
        self.assertTrue(any(k == "would_assist" for _, _, k, _ in self.log.rows))
        self.assertEqual((self.d.target, self.d.curve_limit, self.d.request), (1000, 0, 0))
        self.c.command(self.p, "right")
        self.c.command(self.p, "test_mode")
        self.r.set_value("collect_speed", 1500)
        with self.assertRaises(ValueError):
            self.d.speed_test_step(1050)
        self.assertEqual((self.r.collect_speed, self.d.target), (1000, 1000))
        self.assertTrue(self.r.collecting)
        self.assertEqual([v for _, _, k, v in self.log.rows if k == "input"], ["1000"])
        self.c.stop_all()

    def test_no_lap_or_boundary_timeout_but_bounded_duration(self):
        self.start(1500)
        for _ in range(260):
            self.frame(code(40, speed=1495))
        self.assertTrue(self.d.armed)
        self.assertEqual(self.d.target, 1500)
        self.r.since = self.now - MAX_SECONDS
        self.c.poll()
        self.assertFalse(self.d.armed)
        self.assertIn("time limit", self.c.message)

    def test_independent_stops(self):
        for reason in ("brake", "Low battery", "lost the track", "Recording failed",
                       "optical position", "control interrupted"):
            with self.subTest(reason=reason):
                self.start()
                if reason == "brake":
                    self.p.sample(0, 1, self.now)
                elif reason == "Low battery":
                    self.frame(w.packet(0x3f, bytes((1, 0, 1, 0))))
                    self.d.telemetry.battery_low = False
                elif reason == "lost the track":
                    self.frame(w.packet(0x2b))
                elif reason == "Recording failed":
                    self.log.failed = True
                    self.c.poll()
                    self.log.failed = False
                elif reason == "optical position":
                    for _ in range(11):
                        self.frame(wheels(70, 70))
                else:
                    self.now += .55
                    self.c.poll()
                self.assertFalse(self.d.armed)
                self.assertEqual(self.d.target, 0)
                self.assertIn(reason, self.c.message)
                self.d.need_stop = False

    def test_setup_locks_one_vehicle_reviewed_target_and_healthy_battery(self):
        self.assertEqual(self.r.collect_speed, 800)
        self.r.set_value("collect_speed", 1272)
        self.assertEqual(self.r.collect_speed, 1250)
        self.c.command(self.p, "right")
        self.assertEqual(self.r.collect_speed, 1300)
        self.r.set_value("collect_speed", 2000)
        self.assertEqual(self.r.collect_speed, 1500)
        other = self.c.players[1]
        other.drive = Drive(Vehicle("test2", 8, None), self.c.stop_all)
        self.c.command(self.p, "prepare")
        self.assertEqual(self.r.phase, "Lobby")
        other.drive = None
        self.p.sample(0, 0, self.now)
        self.c.command(self.p, "prepare")
        self.r.set_value("collect_speed", 800)
        self.assertEqual(self.r.collect_speed, 1500)
        self.c.command(other, "confirm")
        self.assertFalse(self.d.armed)
        self.d.telemetry.battery_low = True
        self.c.command(self.p, "confirm")
        self.assertFalse(self.d.armed)
        self.assertIn("battery", self.c.message)
