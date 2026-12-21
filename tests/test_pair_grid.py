"""Two manual drivers. Simulate the wire notifications and the race clock."""
import unittest
from unittest.mock import AsyncMock, call, patch

from overdrive import protocol as w
from overdrive.console import Console
from overdrive.drive import Drive
from overdrive.race import Entry
from overdrive.replay import Replay
from overdrive.simulator import fleet
from overdrive.track import Circuit, Navigator, RollingFormation, Section
from tests import confirm_map
from tests.test_fast_tracking import wheels
from tests.test_mapping import SIX, EIGHT, make_map, run, sequence
from tests.test_race import code, boundary


OVAL = Circuit(tuple(Section(*s) for s in (
    (33, "F"), (36, "S", True), (18, "R", True), (18, "R", True),
    (39, "S", True), (40, "S"), (17, "R", True), (20, "R", True), (34, "A"))))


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

    def tick(self, seconds=.1, gas=0., second=0.):
        end = self.now+seconds
        while self.now < end:
            self.now = min(end, self.now+.05)
            for p in self.players:
                p.sample(gas if p is self.a else second, 0., self.now)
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
            self.assertEqual([p.drive.target for p in self.players], [500, 500])
            self.section(piece)
        self.assertEqual([p.drive.target for p in self.players], [180, 180])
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

    def test_first_approach_discards_carried_distance_but_requires_optical_departure(self):
        approach = bytes.fromhex("10271f2200000000270107ff8146002c01")
        carried = bytes.fromhex("1129000000000000ff8146002c01b6009153")
        start = [(1., approach), (1.059, carried)]
        nav = RollingFormation(make_map())
        self.assertFalse(run(nav, start))
        self.assertFalse(nav.grid_approach())
        self.assertIsNone(nav.index)
        self.assertFalse(run(nav, [(1.7, code(33, 3))]))
        self.assertEqual(nav.index, 0)
        for frame in [(1.4, code(17)), (1.6, boundary(33)), (3.3, code(33))]:
            with self.assertRaisesRegex(ValueError, "Missing 33"):
                run(RollingFormation(make_map()), start+[frame])
        with self.assertRaises(ValueError):
            run(RollingFormation(make_map()), [(0., code(20)), (.5, boundary(20))]+start)

    def test_replay_on_eight_piece_oval_with_consecutive_identical_turns(self):
        # The saved hardware layout has right turns and reversed printed rows.
        route = OVAL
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
        self.assertEqual((a.target, b.target), (500, 180))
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
        self.assertEqual((a.target, b.target), (500, 500))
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

    def test_automatic_countdown_waits_for_stops_and_accepts_held_r2(self):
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
        start = self.r.since
        for expected in (3, 2, 1):
            self.assertEqual((self.r.phase, self.r.count()), ("Countdown", expected))
            self.assertTrue(all(not p.drive.armed and not p.drive.target for p in self.players))
            self.assertEqual(self.r.since, start)
            self.tick(1., gas=1.)
        self.assertEqual(self.r.phase, "Racing")
        self.assertTrue(all(p.drive.armed and not p.drive.automatic for p in self.players))
        self.tick(.05, gas=1)
        self.assertEqual((self.a.drive.target, self.b.drive.target), (1000, 0))

    def test_grid_acquisition_accepts_skull_fix_without_renewing_parked_deadline(self):
        d = self.b.drive
        d._notification(None, bytes.fromhex("053f00000001"))
        self.ready()
        self.tick(.585)
        d._notification(None, bytes.fromhex("053f00000000"))
        self.tick(.18)
        self.assertEqual((d.armed, d.target), (True, 180))
        d._notification(None, code(34, 2, 251))
        self.tick(.05)
        self.assertIsNone(d.acquire_deadline)
        self.assertTrue(d.armed)
        d._notification(None, w.packet(0x2b))
        self.assertFalse(any(q.drive.armed for q in self.players))

    def test_grid_parked_status_without_a_fix_still_stops(self):
        d = self.a.drive
        parked = bytes.fromhex("053f00000000")
        d._notification(None, parked)
        self.ready()
        for _ in range(3):
            self.tick(.3)
            d._notification(None, parked)
        self.tick(.12)
        self.assertFalse(any(q.drive.armed for q in self.players))
        self.assertIn("did not acquire", self.c.message)

    def test_verified_launch_can_bridge_only_the_initial_pair_of_short_exits(self):
        # Skull crossed both halves under R2 without reporting either code.
        exits = [(1., bytes.fromhex("112900003ab4b441ff00fa00e80329022322")),
                 (1.327, bytes.fromhex("112900003ab4b441ff00fa00e80387001717"))]
        first = bytes.fromhex("102711243ab4b441ee0247ff00fa000000")
        def course(grid=True):
            return Navigator(OVAL, staged=True, high_speed=True, racing=True, grid_start=grid)

        nav = course()
        self.assertFalse(run(nav, exits+[(1.567, first)]))
        self.assertEqual(nav.index, 1)
        self.assertIsNone(nav.departure_deadline)
        with self.assertRaises(ValueError):
            run(course(False), exits)
        for wrong in ((1.9, first), (1.56, code(36, 2, 700)), (1.56, code(17, 2, 700)),
                      (1.6, boundary(36))):
            with self.assertRaises(ValueError):
                run(course(), exits+[wrong])

    def test_turbo_tap_just_after_fault_cannot_select_a_scout(self):
        self.park()
        self.send(lambda lane: code(34, lane, 0))
        self.tick(4.)
        self.assertEqual(self.r.phase, "Racing")
        track = self.r.track
        drives = [p.drive for p in self.players]
        self.c.stop_all("Race stopped.")
        self.a.sample(1., 0., self.now)
        self.c.command(self.a, "square")
        self.assertEqual(self.r.phase, "Lobby")
        self.assertEqual(self.c.message, "Race stopped.")
        self.assertTrue(self.r.retry)
        self.assertIsNone(self.r.scout)
        self.assertIn("P1, release", self.r.hint(self.a))
        for d in drives:
            d.need_stop = False
        self.tick(2.)
        self.c.command(self.b, "square")
        self.c.command(self.a, "map")
        self.assertTrue(self.r.retry)
        self.assertIs(self.r.track, track)
        self.assertEqual([p.drive for p in self.players], drives)
        self.assertFalse(self.c.track_step or self.r.scout or self.r.entries)
        self.ready((2, 1))
        self.assertFalse(self.r.retry_reason)

    def test_noisy_turn_trims_one_car_and_rejoins_at_zero_credit(self):
        self.park()
        self.send(lambda lane: code(34, lane, 0))
        self.tick(4.)
        a, b = self.a.drive, self.b.drive
        self.tick(.05, 1., 1.)
        self.send(lambda lane: code(33, lane, 850))
        self.tick(.2, 1., 1.)
        self.send(lambda lane: boundary(33))
        self.tick(.2, 1., 1.)
        self.send(lambda lane: code(17, lane, 1000))
        self.tick(.2, 1., 1.)
        a.start_turbo()
        a._notification(None, wheels(35, 50))
        b._notification(None, boundary(17))
        self.assertTrue(a.armed and b.armed)
        self.assertEqual((a.target, b.target), (500, 1000))
        self.assertEqual(a.turbo_ready_at, self.now+5)
        self.assertIn("Finding stripe", self.r.status(self.a))
        for piece in SIX[2:]:
            self.tick(.2, 1., 1.)
            self.send(lambda lane: code(piece, lane, 700))
            self.tick(.2, 1., 1.)
            self.send(lambda lane: boundary(piece))
        self.assertEqual((a.target, b.target), (1000, 1000))
        self.tick(.2, 1., 1.)
        self.send(lambda lane: code(33, lane, 850))
        self.assertEqual((self.r.entries[1].laps, self.r.entries[2].laps), (0, 1))
        self.assertFalse(self.r.entries[1].course.rejoining)
        for piece in SIX:
            self.section(piece, .25)
        self.send(lambda lane: code(33, lane, 850))
        self.assertEqual((self.r.entries[1].laps, self.r.entries[2].laps), (1, 2))
        self.assertEqual(self.r.phase, "Racing")
        self.assertEqual([k for _, k, _ in self.rows if k in ("lap_unverified", "race_synced")],
                         ["lap_unverified", "race_synced"])

    def test_replay_can_end_during_reacquisition_before_any_new_boundary(self):
        replay = Replay(phase="Countdown", track=make_map())
        replay.receive(0, "armed", "yes")
        replay.receive(.01, "phase", "Racing")
        for at, packet in ((.1, code(33)), (.4, boundary(33)), (.6, code(17)), (1., wheels(35, 50))):
            replay.receive(at, "rx", packet.hex())
        self.assertTrue(replay.run.rejoining)
        replay.receive(1.1, "armed", "no")
        self.assertEqual(len(replay.reviews), 1)
        self.assertFalse(replay.passes)

    def test_thermo_stripe_and_next_straight_confirm_after_old_timeout(self):
        # Thermo's optical and wheel sequence on the eight-piece oval.
        # Clock in seconds relative to 2180 in the Thermo/Skull session.
        self.r.track = OVAL
        self.r.change("Countdown", "Ready")
        for player in self.players:
            drive = player.drive
            self.assertFalse(drive.arm())
            self.r.entries[player.number] = Entry(self.r.driving_course(drive, grid_start=True))
        self.r.change("Racing", "GO")
        a, b = self.a.drive, self.b.drive
        start = self.now
        replay = Replay(track=OVAL, phase="Countdown", grid_start=True)
        replay.receive(start, "armed", "yes")
        replay.receive(start, "phase", "Racing")

        def at(seconds, packet=None):
            self.tick(start + seconds - self.now, 1., float(seconds >= 3.121527))
            for d in (a, b):
                d.check_position(self.now)
            if packet:
                a._notification(None, packet)
                replay.receive(self.now, "rx", packet.hex())

        for seconds, packet in (
                (.212, wheels(34, 34)), (.511, wheels(23, 23)),
                (.721, code(36, 1, 1027, 64)), (1.111, wheels(56, 56)),
                (1.502, wheels(47, 34)), (1.922, wheels(47, 39)),
                (2.285, code(39, 1, 1406, 64)), (2.341, wheels(56, 57)),
                (2.671022, bytes.fromhex("102720289defb3418705070000fa007805")),
                (2.730986, wheels(56, 56))):
            at(seconds, packet)
        a.start_turbo()
        at(3.121527, wheels(49, 31))
        self.assertEqual((a.target, a.curve_limit, a.turbo_until), (500, 500, 0))
        original = a.curve_until
        at(3.422780, wheels(49, 37))
        at(3.871031, wheels(31, 33))
        self.assertEqual(a.curve_until, original)
        at(4.232158, bytes.fromhex("10270a219defb341fe01070000fa00f401"))
        self.assertFalse(self.r.entries[1].course.rejoining)
        self.assertGreater(a.curve_until, original)
        at(4.290978, wheels(22, 22))
        at(4.644646)  # Previous global STOP.
        self.assertGreater(self.now, original)
        self.assertEqual((self.r.phase, a.target, b.target), ("Racing", 500, 1000))
        at(4.684524, bytes.fromhex("102711249defb341f001470000fa00f401"))
        self.tick(.02, 1., 1.)
        self.assertEqual((a.curve_limit, a.target, b.target), (0, 1000, 1000))
        self.assertTrue(a.armed and b.armed)
        self.assertGreater(a.turbo_ready_at, self.now)
        self.assertEqual(self.r.entries[1].laps, 0)
        self.assertFalse(replay.passes or replay.run.assist or replay.run.rejoining)
        self.assertEqual(replay.run.index, 1)
        self.assertEqual(len(replay.reviews), 1)
        self.assertIn("lap unverified", replay.reviews[0])
        progress, = [v for _, k, v in self.rows if k == "curve_progress"]
        self.assertIn("piece 33", progress)

    def test_first_lap_turbo_uses_formation_only_to_assist_with_confirmed_return(self):
        # Skull's eight-piece route. A complete low-speed formation and launch
        # supply the wheel reference. The fix after the next bend is simulated.
        formation = RollingFormation(OVAL)
        frames = []
        for i, s in enumerate(OVAL.sections):
            first = bytearray(code(s.piece, 1 if s.reverse else 2, 300, 64 if s.reverse else 0))
            if s.kind in ("S", "R"):
                other = first.copy()
                other[2] += 1
                if s.reverse:
                    first, other = other, first
                frames.append((i+.1, first))
                first = other
            frames.append((i+.3, first))
            if s.kind != "A":
                frames.append((i+.6, wheels(44, 38) if s.kind == "R" else boundary(s.piece)))
        self.assertFalse(run(formation, frames))
        self.assertIsNone(formation.baseline(1))
        baseline = formation.baseline(2)
        self.assertIsNotNone(baseline)

        def launch(history=True, verified=True, sparse=False):
            nav = Navigator(OVAL, staged=True, high_speed=True, racing=True, grid_start=True,
                            assist=True, curve_samples=[[3, 6, 48, 39]]*3 if history else [])
            if verified:
                nav.formation = baseline
            packets = [
                (10.14, code(34, 2, 326)), (10.2, wheels(35, 34)),
                (10.475, code(33, 2, 843)), (10.533, wheels(23, 23)),
                (10.71, code(36, 1, 1007, 64)), (11.1, wheels(57, 57)),
                (11.49, wheels(47, 36)), (11.88, wheels(47, 37)),
                (12.3, code(39, 1, 1398, 64)), (12.36, wheels(58, 59))]
            for mark, speed in enumerate((1406, 1396, 1391)):
                fix = bytearray(code(40, 2, speed))
                fix[2] += mark
                packets.append((12.48+.106*mark, fix))
            packets += [(12.75, wheels(57, 56)), (13.111, wheels(49, 35))]
            if sparse:
                # Skull saw one code on the second 18 during formation.
                # During the race 39 was unread but both neighbors were seen.
                single = RollingFormation(OVAL)
                self.assertFalse(run(single, [(at, p) for at, p in frames if at != 3.1]))
                nav.formation = single.baseline(2)
                self.assertIsNotNone(nav.formation)
                packets[7:10] = [(11.78, code(18, 1, 994, 64)), (11.88, wheels(47, 36)),
                                 (12.272, wheels(57, 58))]
                packets[-1] = 13.1103, wheels(49, 34)
            self.assertFalse(run(nav, packets))
            return nav

        for history, verified in ((False, True), (True, False)):
            with self.assertRaisesRegex(ValueError, "Ambiguous wheel"):
                launch(history, verified)
        nav = launch()
        self.assertIsNotNone(nav.assist)
        self.assertEqual(nav.assist.slot, 6)
        self.assertFalse(run(nav, [(13.531, wheels(46, 36))]))
        late = bytearray(code(34, 2, 850))
        late[2] += 1
        self.assertFalse(run(nav, [(13.72, code(34, 2, 850)), (13.89, late), (13.93, wheels(35, 34))]))
        self.assertTrue(nav.needs_stripe)
        self.assertIsNone(nav.assist)
        self.assertTrue(run(nav, [(14.12, code(33, 2, 850))])[0].assisted)
        self.assertTrue(nav.fast.from_grid)
        self.assertEqual(nav.fast.reference[6], (44, 38))
        nav = launch(sparse=True)
        self.assertTrue(nav.assist)
        self.assertFalse(run(nav, [(13.502, wheels(46, 36)), (13.89, late), (13.93, wheels(35, 34))]))
        self.assertTrue(nav.needs_stripe)
        lap, = run(nav, [(14.12, code(33, 2, 850))])
        self.assertTrue(lap.assisted)
        self.assertEqual(lap.missed, 4)
        with self.assertRaisesRegex(ValueError, "Missing optical confirmation"):
            run(launch(), [(15., code(20, 1, 850, 64))])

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
