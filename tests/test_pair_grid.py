"""Two manual drivers. Simulate the wire notifications and the race clock."""
import unittest
from unittest.mock import AsyncMock, call, patch

from overdrive import protocol as w
from overdrive.console import Console
from overdrive.drive import Drive
from overdrive.replay import Replay
from overdrive.simulator import fleet
from overdrive.track import Circuit, RollingFormation, Section
from tests import confirm_map
from tests.test_mapping import SIX, EIGHT, make_map, run, sequence
from tests.test_race import code, boundary


class PairGridTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 10.
        for module in ("drive", "race"):
            self.enterContext(patch(f"overdrive.{module}.monotonic", lambda: self.now))
        self.rows = []
        self.c = Console(race=True, quick=True, trace=lambda *row: self.rows.append(row))
        confirm_map(self.c)
        self.r = self.c.race
        self.a, self.b = self.players = [self.c.attach("DS4") for _ in range(2)]
        for i, p in enumerate(self.players):
            d = p.drive = Drive(fleet()[i], self.c.stop_all, self.c.trace)
            d.ready = True
            d.on_position = lambda t, q=p: self.r.position(q, t)
            d.on_transition = lambda t, q=p: self.r.transition(q, t)
            p.sample(0, 0, self.now)

    def ready(self, lanes=(1, 2)):
        with patch("overdrive.race.random.sample", return_value=lanes) as draw:
            self.c.command(self.b, "confirm")
            draw.assert_not_called()
            self.c.command(self.a, "confirm")
            draw.assert_called_once_with((1, 2), 2)
        self.assertEqual(self.r.phase, "Formation")
        self.assertEqual(tuple(self.r.entries[p.number].assigned for p in self.players), lanes)
        self.assertTrue(all(p.drive.automatic for p in self.players))

    def tick(self, seconds=.1, gas=0.):
        end = self.now+seconds
        while self.now < end:
            self.now = min(end, self.now+.05)
            for p in self.players:
                p.sample(gas if p is self.a else 0., 0., self.now)
            self.c.poll()

    def send(self, packet):
        for p in self.players:
            p.drive._notification(None, packet(p.number))

    def section(self, piece, duration=.5):
        self.send(lambda lane: code(piece, lane))
        self.tick(duration)
        self.send(lambda lane: boundary(piece))
        self.tick(.1)

    def approach(self):
        self.ready()
        for piece in SIX[:-1]:
            self.section(piece)
        self.send(lambda lane: code(34, lane, 180))
        self.assertTrue(all(e.brake_at for e in self.r.entries.values()))

    def park(self):
        self.approach()
        self.tick(.7)
        self.assertEqual(self.r.phase, "Lineup")
        self.assertTrue(all(p.drive.need_stop and not p.drive.armed for p in self.players))
        for p in self.players:
            p.drive.need_stop = False

    def test_any_section_can_lead_to_one_complete_formation_lap(self):
        for start in range(len(EIGHT)):
            nav = RollingFormation(make_map(EIGHT))
            frames = list(sequence(EIGHT[start:])) if start else []
            self.assertFalse(run(nav, frames))
            self.assertFalse(nav.grid_approach())
            self.assertFalse(run(nav, list(sequence(EIGHT, start=len(frames)/2))[:-1]))
            self.assertTrue(nav.grid_approach())
            nav.check_lap_evidence()

    def test_long_partial_loop_cannot_score_or_park(self):
        self.ready()
        for piece in SIX[1:]:
            self.section(piece, 1.1)
            self.assertTrue(all(e.brake_at is None and not e.laps for e in self.r.entries.values()))
        self.send(lambda lane: code(33, lane))
        self.tick()
        self.assertEqual(self.r.phase, "Formation")
        self.assertTrue(all(e.course.index == 0 and not e.arrived for e in self.r.entries.values()))

    def test_replay_on_eight_piece_oval_with_consecutive_identical_turns(self):
        # The saved hardware layout has right turns and reversed printed rows.
        route = Circuit(tuple(Section(*s) for s in (
            (33, "F"), (36, "S", True), (18, "R", True), (18, "R", True),
            (39, "S", True), (40, "S"), (17, "R", True), (20, "R", True), (34, "A"))))
        for brake in (True, False):
            replay = Replay(track=route)
            replay.receive(0, "phase", "Formation")
            replay.receive(0, "armed", "yes")
            replay.receive(0, "grid_lane", "2")
            path = route.sections[2:] + route.sections
            for i, s in enumerate(path):
                at = i + .1
                fix = code(s.piece, 2 if s.reverse else 1, 300, 0x40 if s.reverse else 0)
                replay.receive(at, "rx", fix.hex())
                if brake and i == len(path)-1:
                    replay.receive(at+.5, "grid_brake", "early brake, setback 45 mm")
                else:
                    exit_packet = boundary(s.piece)
                    if s.kind == "R":
                        exit_packet = exit_packet[:-2] + exit_packet[-2:][::-1]
                    replay.receive(at+.6, "rx", exit_packet.hex())
            self.assertFalse(replay.passes)
            self.assertEqual(replay.grid_stops, int(brake))
            self.assertEqual(bool(replay.reviews), not brake)

    async def test_swap_waits_for_space_and_optical_feedback(self):
        self.r.quick = False
        self.ready((2, 1))
        a, b = self.a.drive, self.b.drive
        a._send, b._send = AsyncMock(), AsyncMock()
        self.section(33)
        self.send(lambda lane: code(17, lane))
        self.tick()
        self.assertEqual((a.target, b.target), (300, 180))
        self.assertEqual((a.grid_lane, b.grid_lane), (None, None))
        a._notification(None, boundary(17))
        self.tick(.15)
        a._notification(None, code(18, 1))
        self.tick(.1)
        second = bytearray(code(18, 1))
        second[2] += 1
        a._notification(None, second)
        self.tick(.1)
        self.assertEqual((a.grid_lane, b.grid_lane), (2, None))
        await a._steer(self.now)
        self.assertEqual(a._send.await_args_list, [call(w.offset(-22.5)), call(w.lane_change(2))])
        self.tick()
        self.assertFalse(self.r.entries[1].aligned)
        self.assertIsNone(b.grid_lane)
        a._notification(None, boundary(18))
        self.tick(.05)
        a._notification(None, code(40, 2))
        self.tick()
        self.assertTrue(self.r.entries[1].aligned)
        self.assertEqual(b.grid_lane, 1)
        await b._steer(self.now)
        self.assertEqual(b._send.await_args_list, [call(w.offset(22.5)), call(w.lane_change(1))])
        self.assertFalse(self.r.entries[2].aligned)
        b._notification(None, code(17, 1))
        self.tick()
        self.assertTrue(self.r.entries[2].aligned)
        self.assertEqual([v for _,k,v in self.rows if k == "grid_lane"], ["3", "2"])

    def test_automatic_countdown_waits_for_both_stops_and_release(self):
        self.park()
        self.a.drive._notification(None, code(34, 1, 0))
        self.tick(1.3)
        self.assertEqual(self.r.phase, "Lineup")
        self.assertFalse(self.r.entries[2].confirmed)
        # Ground Shock acknowledged zero while still decelerating. Without
        # another speed report we need a quiet interval after this packet.
        self.b.drive._notification(None, bytes.fromhex("07360000c409af00"))
        self.tick(1.)
        self.assertEqual(self.r.phase, "Lineup")
        self.tick(.25)
        self.assertEqual(self.r.phase, "Countdown")
        self.tick(.1, gas=1.)
        self.assertEqual(self.r.phase, "Lineup")
        self.tick(.85)
        for expected in (3, 2, 1):
            self.assertEqual((self.r.phase, self.r.count()), ("Countdown", expected))
            self.assertTrue(all(not p.drive.armed and not p.drive.target for p in self.players))
            self.tick(1.)
        self.assertEqual(self.r.phase, "Racing")
        self.assertTrue(all(p.drive.armed and not p.drive.automatic and not p.drive.target for p in self.players))
        self.tick(.05, gas=1)
        self.assertEqual((self.a.drive.target, self.b.drive.target), (1000, 0))

    def test_overshoot_or_wrong_lane_cannot_start_race(self):
        late = bytearray(code(34, 1, 0))
        late[2] += 1
        for frame in (late, boundary(34), code(33, 1, 0), code(34, 2, 0), w.packet(0x2b)):
            with self.subTest(frame=frame):
                self.park()
                self.a.drive._notification(None, frame)
                self.tick()
                self.assertEqual(self.r.phase, "Lobby")
                self.assertTrue(self.c.warning)
                for p in self.players:
                    self.assertFalse(p.drive.armed or p.drive.target)
                    p.drive.need_stop = False
                self.tick()

    def test_drift_on_final_approach_aborts_both_drivers(self):
        self.ready()
        for piece in SIX[:-1]:
            self.section(piece)
        self.a.drive._notification(None, code(34, 2, 180))
        self.assertEqual(self.r.phase, "Lobby")
        self.assertIn("missed lane 2", self.c.message)
        self.assertFalse(any(p.drive.armed or p.drive.grid_lane is not None for p in self.players))

    def test_late_first_mark_disarms_instead_of_manual_placement(self):
        self.ready()
        for piece in SIX[:-1]:
            self.section(piece)
        late = bytearray(code(34, 1, 180))
        late[2] += 1
        self.a.drive._notification(None, late)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(any(p.drive.armed for p in self.players))

    def test_unverified_stop_aborts_and_requires_new_readiness(self):
        self.park()
        self.tick(5.1)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertTrue(self.c.warning)
        self.assertFalse(self.r.entries)
        self.assertFalse(any(p.drive.armed for p in self.players))
