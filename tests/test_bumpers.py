"""Stop before the stripe without using a predicted position as lap evidence."""
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive
from overdrive.protocol import packet
from overdrive.race import brake_delay
from overdrive.replay import Replay
from overdrive.saved_track import TrackStore
from overdrive.track import Navigator
from tests import confirm_map
from tests.test_mapping import SIX, make_map, run, sequence
from tests.test_race import boundary, code


class BumperTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.
        for module in ("drive", "race"):
            self.enterContext(patch(f"overdrive.{module}.monotonic", lambda: self.now))
        self.log = []
        self.c = Console(race=True, quick=True, trace=lambda *r: self.log.append((self.now, *r)))
        self.r = self.c.race
        confirm_map(self.c)
        self.p = self.add("car", 12)
        self.d = self.p.drive

    def add(self, key, model):
        p = self.c.attach("Pad")
        d = p.drive = Drive(Vehicle(key, model, None), self.c.stop_all, self.c.trace)
        d.ready = True
        d.on_position = lambda t: self.r.position(p, t)
        d.on_transition = lambda t: self.r.transition(p, t)
        p.sample(0, 0, self.now)
        return p

    def tick(self, seconds):
        end = self.now + seconds
        while self.now < end:
            self.now = min(end, self.now + .01)
            for p in self.r.drivers:
                p.sample(0, 0, self.now)
            self.c.poll()

    def start(self):
        self.c.command(self.p, "confirm")
        self.tick(.26)

    def test_guardian_first_mark_brakes_before_the_second_mark_and_exit(self):
        self.start()
        # Recorded Guardian approach. Its next optical code was 839 ms later
        # and the boundary came at 901 ms. No more packets are needed to brake.
        first = bytes.fromhex("10270a2200000000a40007ffff0000b400")
        self.d._notification(None, first)
        due = self.r.entries[1].brake_at
        self.assertAlmostEqual(due-self.now, .571, places=2)
        self.tick(.4)
        self.d._notification(None, first)
        self.assertEqual(self.r.entries[1].brake_at, due)
        self.tick(.15)
        self.assertEqual(self.d.target, 180)
        self.tick(.04)
        self.assertEqual(self.r.phase, "Lineup")
        self.assertFalse(self.d.armed)
        self.assertTrue(self.d.need_stop)
        self.assertFalse(self.r.entries[1].confirmed)
        self.assertEqual(self.r.entries[1].laps, 0)
        replay = Replay(track=self.r.track)
        for at, tag, event, value in self.log:
            replay.receive(at, event, value)
        self.assertEqual(replay.grid_stops, 1)
        self.assertFalse(replay.passes or replay.reviews)

    def test_second_mark_requests_immediate_stop_without_reversing(self):
        self.start()
        self.d._notification(None, bytes.fromhex("10270b2200000000de0007ffff0000b400"))
        self.assertTrue(self.d.need_stop)
        self.assertFalse(self.d.armed)
        self.assertEqual(self.r.phase, "Lineup")
        self.tick(1)
        self.assertFalse(self.d.target)

    def test_formation_ignores_initial_approach_and_only_parks_after_lap(self):
        self.r.quick = False
        self.start()
        self.assertEqual(self.d.target, 500)
        self.d._notification(None, code(34))
        self.tick(.8)
        self.assertIsNone(self.r.entries[1].brake_at)
        self.d._notification(None, boundary(34))
        for piece in SIX[:-1]:
            self.tick(.3)
            self.d._notification(None, code(piece) + boundary(piece))
        self.assertEqual(self.d.target, 180)
        self.d._notification(None, code(34, speed=180))
        self.tick(.6)
        self.assertEqual(self.r.phase, "Lineup")
        self.assertEqual(self.d.telemetry.piece, 34)
        self.assertFalse(self.d.armed)
        self.assertEqual(self.r.entries[1].laps, 0)

    def test_no_early_stop_for_sparse_formation_or_missing_optics(self):
        self.r.quick = False
        self.start()
        for piece in SIX[:-1]:
            self.tick(.3)
            if piece in (33, 17):
                self.d._notification(None, code(piece))
            self.d._notification(None, boundary(piece))
        self.d._notification(None, code(34))
        self.assertEqual(self.r.phase, "Lobby")
        self.assertIn("Too few optical", self.c.message)
        self.assertFalse(self.d.armed)

    def test_abort_cancels_pending_stop_and_new_session_starts_clean(self):
        self.start()
        self.d._notification(None, code(34))
        self.p.sample(0, 1, self.now)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.r.entries)
        self.d.need_stop = False
        self.tick(.1)
        self.start()
        self.d._notification(None, code(40))
        self.tick(.8)
        self.assertEqual(self.d.target, 500)
        self.assertFalse(any(kind == "grid_brake" for _, _, kind, _ in self.log))

    def test_independent_offsets_saved_by_vehicle_and_locked_while_driving(self):
        truck = self.add("truck", 16)
        other = self.add("other", 14)  # Exercise Quick Lineup, not two-player formation.
        with TemporaryDirectory() as root:
            self.c.store = TrackStore(root, False)
            self.c.store.save(self.r.track)
            self.c.command(truck, "left")
            self.c.command(self.p, "right")
            self.assertEqual((self.r.bumper(truck), self.r.bumper(self.p)), (50, 40))
            restored = Console(race=True, storage=root)
            self.assertEqual(restored.race.bumpers, {"car": 40, "truck": 50})
            self.assertEqual(restored.race.track, self.r.track)
            self.assertEqual(Console(True, race=True, storage=root).race.bumpers, {})
            self.c.command(truck, "confirm")
            self.c.command(other, "confirm")
            self.start()
            self.c.command(truck, "right")
            self.assertEqual(self.r.bumper(truck), 50)
            for i, p in enumerate((self.p, truck, other)):
                p.drive._notification(None, code(34, i, 180))
            self.tick(brake_delay(180, 45))
            self.assertTrue(self.d.armed)
            self.assertFalse(truck.drive.armed)
            self.tick(.06)
            self.assertEqual(self.r.phase, "Lineup")
            for p in (self.p, truck, other):
                p.drive.need_stop = False
            self.tick(1.3)
            self.c.command(truck, "right")
            self.assertEqual(self.r.bumper(truck), 45)
            self.assertFalse(any(p.drive.armed or p.drive.target for p in self.r.drivers))

    def test_departure_with_full_or_partial_wheel_report_never_scores(self):
        for initial in (boundary(34), packet(0x29, bytes(14) + bytes((5, 5)))):
            nav = Navigator(make_map(), staged=True)
            self.assertFalse(run(nav, [(.01, initial), (.2, code(33))]))
            hits = run(nav, list(sequence(SIX, start=.4)) + [(7.4, code(33))])
            self.assertEqual(len(hits), 1)
            self.assertAlmostEqual(hits[0].at, 7.)

    def test_limits_and_bad_bumper_file_leave_learned_map_intact(self):
        for action, bound in (("left", 90), ("right", 10)):
            for _ in range(20):
                self.c.command(self.p, action)
            self.assertEqual(self.r.bumper(self.p), bound)
        self.assertGreater(brake_delay(180, 10), brake_delay(180, 90))
        self.assertLess(brake_delay(300, 45), brake_delay(180, 45))
        with TemporaryDirectory() as root:
            store = TrackStore(root, False)
            store.save(self.r.track)
            store.save_bumpers({"car": -50})
            restored = Console(race=True, storage=root)
            self.assertTrue(restored.warning)
            self.assertEqual(restored.race.bumpers, {})
            self.assertEqual(restored.race.track, self.r.track)
