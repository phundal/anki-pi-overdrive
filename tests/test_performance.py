"""Progressive speed tests use synthetic track reports and a loopback vehicle only."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

from overdrive import protocol as wire
from overdrive.analysis import write_analysis
from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive
from overdrive.performance import Profiles, near_target
from overdrive.saved_track import TrackStore
from tests import confirm_map
from tests.test_calibration import Log
from tests.test_drive import until
from tests.test_mapping import SIX, EIGHT, make_map
from tests.test_race import boundary, code


class SpeedTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.
        self.root = Path(self.enterContext(TemporaryDirectory()))
        for module in ("drive", "race", "calibration"):
            self.enterContext(patch(f"overdrive.{module}.monotonic", lambda: self.now))
        self.log = Log(lambda: self.now)
        self.log("", "mode", "hardware")
        self.track = make_map()
        TrackStore(self.root, False).save(self.track)
        self.c = Console(trace=self.log, calibrate=True, storage=self.root)
        self.r = self.c.race
        self.p = self.c.focus
        self.d = self.connect(self.p, "car-000111")

    def connect(self, p, key):
        p.drive = d = Drive(Vehicle(key, 8, None), self.c.stop_all, self.log)
        d.ready = True
        d.telemetry.firmware = 11866
        d.on_position = lambda t: self.r.position(p, t)
        d.on_transition = lambda t: self.r.transition(p, t)
        self.log(d.vehicle.tag, "claim", f"P{p.number} Ground Shock")
        p.sample(0, 0, self.now)
        return d

    def start(self, ceiling=1200):
        self.c.accept_track()
        if not self.r.progressive:
            self.c.command(self.p, "test_mode")
        self.r.set_value("ceiling", ceiling)
        self.c.command(self.p, "prepare")
        self.assertEqual(self.r.phase, "Test setup")
        self.assertFalse(self.d.armed)
        self.p.sample(0, 0, self.now)
        self.c.command(self.p, "confirm")
        self.assertTrue(self.d.armed and self.d.automatic and self.d.testing)
        self.assertEqual(self.d.target, 800)

    def written(self):
        self.d.test_written = self.d.target
        self.log(self.d.vehicle.tag, "tx", wire.test_speed(self.d.target).hex())

    def frame(self, packet):
        self.now += .2
        self.p.sample(0, 0, self.now)
        self.d._notification(None, packet)
        self.c.poll()

    def lap(self, measured=None, *, write=True):
        if write:
            self.written()
        target = self.d.target
        measured = target if measured is None else measured
        for piece in SIX:
            self.frame(code(piece, speed=measured) + boundary(piece))
            self.assertEqual(self.d.target, target)
        self.frame(code(33, speed=measured))

    def save(self):
        self.assertFalse(self.d.armed)
        self.assertEqual(self.d.target, 0)
        self.d.need_stop = False
        self.c.poll()
        profiles = Profiles(TrackStore(self.root, False))
        self.assertFalse(profiles.error)
        return profiles.on_track(self.d.vehicle, self.track)[-1]

    def test_800_ceiling_verifies_one_lap_and_stops(self):
        self.start(800)
        self.assertEqual(self.r.planned_laps, 1)
        self.lap()
        self.assertEqual(self.r.phase, "Complete")
        lap, = self.save()["laps"]
        self.assertEqual((lap["target_mm_s"], lap["written_mm_s"]), (800, 800))
        replay, = self.log.replay(self.root/"single.csv").values()
        trial, = replay.trials
        self.assertEqual((trial.speed, trial.ceiling, trial.live, len(trial.passes)), (800, 800, 1, 1))

    def test_older_profiles_and_logs_keep_their_original_steps(self):
        steps = [dict(target_mm_s=v, fixes=5, median_mm_s=v, max_gap_s=.4, evidence="optical")
                 for v in (650, 700, 750, 800)]
        self.c.store.save_profiles({"car": [dict(layout=[], result="Speed ceiling reached", laps=steps)]})
        self.assertEqual(self.c.store.load_profiles()["car"][0]["laps"], steps)
        tag = self.d.vehicle.tag
        self.log(tag, "trial", "4 650 800")
        self.log(tag, "armed", "yes")
        for step in steps:
            self.log(tag, "speed_lap", json.dumps(step))
        self.log(tag, "armed", "no")
        replay, = self.log.replay(self.root/"older.csv").values()
        self.assertEqual(replay.trials[0].steps, steps)
        self.assertEqual(replay.trials[0].speed, 650)
        with self.assertRaises(ValueError):
            wire.test_speed(650)

    def test_all_steps_verified_and_exported_with_distinct_targets(self):
        self.start(1500)
        for target in wire.TEST_SPEEDS:
            self.assertEqual(self.d.target, target)
            self.c.command(self.p, "mark")
            self.c.command(self.p, "square")
            self.c.command(self.p, "right")
            self.c.command(self.p, "test_mode")
            self.assertEqual((self.d.target, self.d.request), (target, 0))
            self.lap(760 if target == 1200 else target)
        self.assertEqual(self.r.phase, "Complete")
        self.assertFalse(self.c.store.profiles_path.exists())
        run = self.save()
        self.assertIsNone(run["interrupted"])
        self.assertEqual([s["target_mm_s"] for s in run["laps"]], list(wire.TEST_SPEEDS))
        self.assertTrue(near_target(run["laps"][3]))
        self.assertFalse(near_target(run["laps"][8]))
        self.assertEqual(run["laps"][8]["median_mm_s"], 760)
        self.assertEqual(run["laps"][8]["lane"], 2)
        self.assertEqual((self.r.laps, self.r.speed), (5, 300))
        session = self.log.replay(self.root/"full.csv")
        replay, = session.values()
        self.assertIn("Live 15 · replay 15", replay.summary())
        self.assertIn("1200 mm/s · median 760", replay.summary())
        out = write_analysis(self.root/"exports", session, replay.summary())
        with (out/"laps.csv").open() as f:
            rows = [row for row in csv.DictReader(f) if row["lap"]]
        self.assertEqual([int(row["target_mm_s"]) for row in rows], list(wire.TEST_SPEEDS))
        self.assertEqual(float(rows[8]["median_mm_s"]), 760)
        self.assertEqual((rows[8]["start_lane"], rows[8]["lane"]), ("2", "2"))
        self.assertEqual((rows[8]["min_offset_mm"], rows[8]["max_offset_mm"]), ("-22.5", "-22.5"))
        self.assertEqual(wire.speed(1500), wire.speed(1000))
        self.assertNotEqual(wire.speed(1500, turbo=True), wire.test_speed(1500))

    def test_turbo_ceiling_stops_before_the_next_step(self):
        self.start(1400)
        self.assertEqual(self.r.planned_laps, 13)
        for target in range(800, 1401, 50):
            self.assertEqual(self.d.target, target)
            self.lap()
        self.assertEqual((self.r.phase, self.d.armed, self.d.target), ("Complete", False, 0))
        saved = self.save()
        self.assertEqual((saved["ceiling"], saved["laps"][-1]["target_mm_s"]), (1400, 1400))

    def test_loss_records_partial_separately_and_preserves_earlier_results(self):
        self.start()
        self.assertEqual(self.r.planned_laps, 9)
        self.lap()
        self.lap()
        self.written()
        self.frame(code(33, speed=888))
        self.frame(wire.packet(0x2b) + code(33))
        self.assertTrue(self.d.need_stop)
        run = self.save()
        self.assertIn("localization lost", run["result"])
        self.assertEqual(len(run["laps"]), 2)
        self.assertEqual(run["interrupted"]["target_mm_s"], 900)
        self.assertEqual(run["interrupted"]["written_mm_s"], 900)
        self.assertEqual(run["interrupted"]["peak_mm_s"], 888)
        self.assertFalse(near_target(run["interrupted"]))
        self.c.command(self.p, "confirm")
        self.assertFalse(self.d.armed)
        self.start()
        self.p.sample(0, 1, self.now)
        self.assertIn("brake", self.save()["result"])
        profiles = Profiles(self.c.store)
        self.assertEqual(len(profiles.on_track(self.d.vehicle, self.track)), 2)
        self.assertFalse(profiles.on_track(self.d.vehicle, make_map(EIGHT)))
        self.assertFalse(profiles.on_track(Vehicle("other-000111", 8, None), self.track))
        self.assertFalse(Profiles(TrackStore(self.root, True)).runs)
        replay, = self.log.replay(self.root/"loss.csv").values()
        self.assertIn("Stopped at 900 mm/s target · incomplete lap", replay.summary())
        self.assertEqual(replay.trials[0].attempt()["last_verified_target_mm_s"], 850)
        self.assertEqual(replay.trials[0].attempt()["interrupted_target_mm_s"], 900)

    def marginal_lap(self):
        self.start(1000)
        self.lap()
        self.written()
        for piece in SIX:
            if piece == 40:
                first = code(40, speed=850)
                second = bytearray(first)
                second[2] += 1
                self.frame(first + second)
            elif piece == 34:
                self.frame(code(34, speed=860))
            self.frame(boundary(piece))
        self.assertEqual((self.d.target, self.r.entries[1].laps), (850, 1))

    def test_marginal_lap_requires_confirmation_before_speed_change(self):
        self.marginal_lap()
        self.frame(code(33, speed=855))
        self.assertEqual(self.d.target, 900)
        self.c.stop_all()
        lap = self.save()["laps"][-1]
        self.assertEqual((lap["missed"], lap["evidence"]), (4, "mapped wheels + stripe"))
        replay, = self.log.replay(self.root/"recovered.csv").values()
        self.assertEqual(replay.passes[-1].evidence, lap["evidence"])
        self.assertIn("Live 2 · replay 2", replay.summary())

    def test_no_stripe_stops_even_when_no_more_boundaries_arrive(self):
        self.marginal_lap()
        for _ in range(3):
            self.frame(wire.packet(0x17))
        self.frame(code(33, speed=855))
        run = self.save()
        self.assertIn("optical 33", run["result"])
        self.assertEqual(len(run["laps"]), 1)
        self.assertEqual(run["interrupted"]["target_mm_s"], 850)
        replay, = self.log.replay(self.root/"stopped.csv").values()
        self.assertEqual(len(replay.passes), 1)
        self.assertIn("stopped before optical 33 confirmation", replay.summary())

    def test_zero_laps_on_immediate_off_track_status(self):
        self.frame(bytes.fromhex("053f00000000"))
        self.start()
        self.frame(bytes.fromhex("053f00000000"))
        run = self.save()
        self.assertIn("off-track status", run["result"])
        self.assertEqual(run["laps"], [])
        self.assertEqual(run["interrupted"]["target_mm_s"], 800)
        self.assertIsNone(run["interrupted"]["median_mm_s"])

    def test_curve_samples_survive_restart_and_never_cross_vehicle_or_firmware(self):
        self.start()
        self.lap()
        self.lap()
        self.c.stop_all()
        saved = self.save()
        self.assertEqual(saved["laps"][0]["curves_cm"][0], [2, 1, 39, 46])
        profiles = Profiles(TrackStore(self.root, False))
        samples = profiles.curve_samples(self.d, self.track)
        self.assertEqual(len(samples), 8)
        self.assertFalse(profiles.curve_samples(self.d, make_map(EIGHT)))
        other = Drive(Vehicle("other-000111", 8, None), self.c.stop_all, self.log)
        other.telemetry.firmware = 11866
        self.assertFalse(profiles.curve_samples(other, self.track))
        self.d.telemetry.firmware += 1
        self.assertFalse(profiles.curve_samples(self.d, self.track))
        self.d.telemetry.firmware -= 1
        race = Console(trace=self.log, race=True, storage=self.root).race
        course = race.driving_course(self.d)
        self.assertEqual(course.fast.curves.snapshot(), samples)
        self.assertIsNone(course.fast.reference)
        self.assertEqual(self.log.rows[-1][2], "curve_seed")

    def test_seeded_replay_needs_no_local_profile(self):
        self.start()
        self.lap()
        self.c.stop_all()
        self.save()
        self.start()
        self.lap()
        self.written()
        self.frame(code(33, speed=855) + boundary(33))
        self.now += .24
        self.p.sample(0, 0, self.now)
        self.now += .04
        self.frame(wire.packet(0x29, bytes(14) + bytes((36, 50))))
        self.assertTrue(self.r.entries[1].course.fast.provisional_curve)
        for piece in SIX[2:]:
            first = code(piece, speed=850)
            if piece == 40:
                second = bytearray(first)
                second[2] += 1
                first += second
            self.frame(first + boundary(piece))
        self.assertEqual(self.d.target, 850)
        self.frame(code(33, speed=850))
        self.assertEqual(self.d.target, 900)
        self.c.stop_all()
        recovered = self.save()["laps"][-1]
        self.assertNotIn("curves_cm", recovered)
        replay, = self.log.replay(self.root/"seeded.csv").values()
        self.assertEqual(len(replay.trials[-1].passes), 2)
        self.assertEqual(replay.trials[-1].passes[-1].evidence, "mapped wheels + stripe")
        self.log.rows = [row for row in self.log.rows if row[2] != "curve_seed"]
        cold, = self.log.replay(self.root/"cold.csv").values()
        self.assertEqual(len(cold.trials[-1].passes), 1)

    def test_1200_speed_curve_is_replayed_and_exported_without_training(self):
        self.start(1200)
        for _ in range(8):
            self.lap()
        self.assertEqual(self.d.target, 1200)
        self.written()
        self.frame(code(33, speed=1200) + boundary(33))
        self.now += .16
        self.frame(wire.packet(0x29, bytes(14) + bytes((34, 52))))
        for piece in SIX[2:]:
            fix = code(piece, speed=1200)
            if piece == 40:
                second = bytearray(fix)
                second[2] += 1
                fix += second
            self.frame(fix + boundary(piece))
        self.assertTrue(self.d.armed)
        self.assertEqual(len(self.r.test.rows), 8)
        self.frame(code(33, speed=1200))
        profile = self.save()
        self.assertEqual(profile["result"], "Speed ceiling reached")
        self.assertNotIn("curves_cm", profile["laps"][-1])
        sessions = self.log.replay(self.root/"speed-curve.csv")
        replay, = sessions.values()
        self.assertIn("Live 9 · replay 9", replay.summary())
        out = write_analysis(self.root/"exports", sessions, replay.summary())
        with (out/"sections.csv").open() as f:
            curve, = [row for row in csv.DictReader(f) if row["curve_mm_s"]]
        self.assertEqual((curve["target_mm_s"], curve["slot"], curve["curve_mm_s"]), ("1200", "1", "1194"))

    def test_restart_cannot_coast_past_a_missing_departure_code(self):
        self.start()
        self.written()
        self.frame(wire.packet(0x29, bytes(14) + bytes((52, 53))))
        self.assertTrue(self.d.armed)
        for _ in range(2):
            self.now += .23
            self.p.sample(0, 0, self.now)
            self.c.poll()
        self.assertIn("departure code", self.save()["result"])

    def test_no_promotion_without_writer_or_on_nonadjacent_jump(self):
        self.start()
        self.lap(write=False)
        self.assertIn("speed command", self.save()["result"])
        self.start()
        self.written()
        self.frame(code(33))
        self.frame(code(33, lane=3))
        self.assertIn("lane", self.save()["result"])

    def change_lane(self, lane):
        self.frame(code(33, lane=lane, speed=800))
        self.assertIsNotNone(self.d.telemetry.lateral.pending)
        self.frame(boundary(33))
        for piece in SIX[1:]:
            self.frame(code(piece, lane=lane, speed=800) + boundary(piece))
        self.assertEqual(self.r.entries[1].lane, lane)
        self.frame(code(33, lane=lane, speed=800))

    def test_confirmed_adjacent_drift_repeats_step_then_scores_clean_lap(self):
        self.start()
        self.written()
        self.frame(code(33, speed=800))
        self.change_lane(2)
        self.assertTrue(self.d.armed)
        self.assertEqual((self.d.target, self.r.entries[1].laps), (800, 0))
        self.assertIn("Repeat", self.r.hint(self.p))
        self.assertFalse(self.r.entries[1].course.fast.curves.snapshot())
        for piece in SIX:
            self.frame(code(piece, lane=2, speed=805) + boundary(piece))
        self.frame(code(33, lane=2, speed=805))
        self.assertEqual((self.d.target, self.r.entries[1].laps), (850, 1))
        self.c.stop_all()
        run = self.save()
        lap, = run["laps"]
        repeat, = run["repeats"]
        self.assertEqual((repeat["start_lane"], repeat["lane"]), (2, 3))
        self.assertFalse(near_target(repeat))
        self.assertEqual((lap["lane"], lap["median_mm_s"]), (3, 805))
        self.assertTrue(all(row[0] == 3 for row in lap["curves_cm"]))
        replay, = self.log.replay(self.root/"drift.csv").values()
        self.assertEqual(replay.trials[0].mixed_laps, 1)
        self.assertEqual(replay.trials[0].attempt()["mixed_laps"], 1)
        clean, = replay.trials[0].lap_rows()
        self.assertAlmostEqual(clean["interval_s"], 1.6)
        self.assertIn("Live 1 · replay 1", replay.summary())
        self.assertEqual(len(replay.passes), 1)

    def test_a_second_drift_at_the_same_speed_stops(self):
        self.start()
        self.written()
        self.frame(code(33, speed=800))
        self.change_lane(2)
        self.change_lane(1)
        run = self.save()
        self.assertIn("unstable", run["result"])
        self.assertEqual(run["laps"], [])
        self.assertEqual(run["interrupted"]["target_mm_s"], 800)

    def assisted_bend(self, wheels=(33, 51)):
        self.assertEqual(self.d.target, 1000)
        self.written()
        for piece in SIX[:3]:
            self.frame(code(piece, speed=1000) + boundary(piece))
        for i in range(3):
            fix = bytearray(code(40, speed=1000))
            fix[2] += i
            self.frame(fix)
        self.frame(boundary(40))
        self.now += .22
        self.p.sample(0, 0, self.now)
        self.frame(wire.packet(0x29, bytes(14) + bytes(wheels)))

    def finish_assisted_lap(self):
        self.assisted_bend()
        d = self.d
        self.assertEqual((d.target, d.curve_limit, d.request), (850, 850, 0))
        self.assertIn("Curve assist", self.r.hint(self.p))
        self.written()
        fix = bytearray(code(20, speed=850))
        self.frame(fix)
        self.frame(fix)
        self.assertEqual(d.target, 850, "duplicate optical codes cannot release the cap")
        fix[2] += 1
        self.frame(fix)
        self.assertEqual((d.target, d.curve_limit), (1000, 0))
        self.written()
        self.frame(boundary(20))
        self.frame(code(34, speed=1000) + boundary(34))
        self.frame(code(33, speed=1000))

    def test_assist_requires_clean_repeat_and_replays_without_training(self):
        self.start()
        for _ in range(4):
            self.lap()
        nav = self.r.entries[1].course
        before = nav.fast.curves.snapshot()
        self.finish_assisted_lap()
        self.assertEqual(nav.fast.curves.snapshot(), before)
        self.assertEqual((self.d.target, self.r.entries[1].laps), (1000, 4))
        self.assertIn("Repeat after assist", self.r.hint(self.p))
        self.lap()
        self.assertEqual(self.d.target, 1050)
        self.c.stop_all()
        run = self.save()
        repeat, = run["repeats"]
        self.assertEqual(repeat["curve_assist"], dict(slot=4, limit_mm_s=850, wheels_cm=[33,51]))
        self.assertFalse(near_target(repeat))
        self.assertEqual(len(run["laps"]), 5)
        sessions = self.log.replay(self.root/"assist.csv")
        replay, = sessions.values()
        self.assertIn("Live 5 · replay 5", replay.summary())
        trial, = replay.trials
        self.assertEqual(trial.attempt()["assisted_laps"], 1)
        self.assertAlmostEqual(list(trial.lap_rows())[-1]["interval_s"], 1.6)
        out = write_analysis(self.root/"assist", sessions, replay.summary())
        with (out/"sections.csv").open() as f:
            sample, = [row for row in csv.DictReader(f) if row["curve_assist"]]
        self.assertEqual((sample["slot"], sample["target_mm_s"]), ("4", "1000"))

    def test_repeated_assist_at_one_speed_stops_without_promotion(self):
        self.start()
        for _ in range(4):
            self.lap()
        self.finish_assisted_lap()
        self.finish_assisted_lap()
        run = self.save()
        self.assertIn("repeat lap", run["result"])
        self.assertEqual(run["laps"][-1]["target_mm_s"], 950)

    def test_assist_timeout_brake_off_track_and_wrong_fix_cannot_resume(self):
        for error in ("timed out", "brake", "lost the track", "Expected piece", "Lost the lane"):
            with self.subTest(error=error):
                self.start()
                for _ in range(4):
                    self.lap()
                self.assisted_bend()
                self.assertEqual(self.d.curve_limit, 850)
                self.written()
                if error == "timed out":
                    for _ in range(7):
                        self.frame(wire.packet(0x17))
                elif error == "brake":
                    self.p.sample(0, 1, self.now)
                elif error == "lost the track":
                    self.frame(wire.packet(0x2b))
                elif error == "Expected piece":
                    self.frame(code(17))
                else:
                    self.frame(code(20, lane=2))
                self.assertIn(error, self.c.message)
                self.frame(code(20))
                self.assertEqual((self.d.target, self.d.curve_limit, self.d.armed), (0, 0, False))
                self.assertIn("curve_assist", self.save()["interrupted"])

    def test_assist_rejects_wrong_direction_excessive_split_and_wrong_radius(self):
        for pair in ((51, 33), (30, 55), (38, 56), (76, 67)):
            with self.subTest(pair=pair):
                self.start()
                for _ in range(4):
                    self.lap()
                self.assisted_bend(pair)
                self.assertIn("Ambiguous", self.save()["result"])

    def test_one_outlier_does_not_change_lanes(self):
        self.start()
        self.written()
        self.frame(code(33, speed=800))
        self.frame(code(33, lane=2, speed=800))
        self.lap(write=False)
        self.assertEqual(self.d.target, 850)
        self.c.stop_all()
        lap, = self.save()["laps"]
        self.assertEqual((lap["min_offset_mm"], lap["max_offset_mm"]), (-22.5, 22.5))
        self.assertEqual(lap["lane"], 2)

    def test_disconnect_and_deadlines_stop_motion(self):
        self.start()
        self.lap()
        self.d._disconnect(None)
        self.assertIn("disconnected", self.save()["result"])
        self.assertFalse(self.d.testing)

    def test_missing_reports_and_recording_failure(self):
        self.start()
        for _ in range(11):
            self.frame(wire.packet(0x17))
        self.assertIn("optical", self.save()["result"])
        self.start()
        self.log.failed = True
        self.c.poll()
        self.assertIn("Recording failed", self.save()["result"])

    def test_setup_needs_confirmed_map_one_vehicle_and_healthy_battery(self):
        self.c.command(self.p, "test_mode")
        self.assertFalse(self.r.progressive)
        self.c.accept_track()
        self.c.command(self.p, "test_mode")
        p2 = self.c.players[1]
        self.connect(p2, "car-000222")
        self.c.command(self.p, "prepare")
        self.assertIn("exactly one", self.c.message)
        p2.drive = None
        self.c.command(self.p, "prepare")
        self.d.telemetry.battery_low = True
        self.c.command(self.p, "confirm")
        self.assertFalse(self.d.armed)
        self.assertIn("battery", self.c.message)

    def test_preserve_unreadable_history_and_surface_write_failure(self):
        self.c.store.profiles_path.write_text("broken")
        self.assertTrue(Profiles(self.c.store).error)
        self.assertEqual(self.c.store.profiles_path.read_text(), "broken")
        self.start()
        self.c.stop_all()
        self.d.need_stop = False
        with patch.object(self.c.store, "save_profiles", side_effect=OSError):
            self.c.poll()
        self.assertTrue(self.r.profiles.pending)
        self.assertIn("save failed", self.r.profiles.error)


class SpeedWriterTests(unittest.IsolatedAsyncioTestCase):
    async def test_wire_above_manual_limit_and_shutdown_flush(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        c = Console(True, lambda *row: None, calibrate=True, storage=root)
        self.addAsyncCleanup(c.shutdown)
        confirm_map(c)
        p = c.focus
        c.choose(p)
        d = p.drive
        await until(lambda: d.ready)
        p.sample(0, 0, monotonic())
        c.command(p, "test_mode")
        c.command(p, "prepare")
        c.command(p, "confirm")
        await until(lambda: d._client.target == 800)
        with self.assertRaises(ValueError):
            d.speed_test_step(900)
        with self.assertRaises(ValueError):
            wire.test_speed(1550)
        with self.assertRaises(ValueError):
            wire.test_speed(775)
        # Exercise the real writer independently of the synthetic lap tests.
        for target in (850, 900, 950, 1000):
            p.sample(0, 0, monotonic())
            d.speed_test_step(target)
            await until(lambda: d._client.target == target)
        self.assertEqual(d.test_written, 1000)
        await c.shutdown()
        self.assertEqual(d._client.target, 0)
        run, = Profiles(c.store).runs[d.vehicle.key]
        self.assertIn("Session closed", run["result"])
