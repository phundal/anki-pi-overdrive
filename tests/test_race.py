"""Replay optical reports and driver inputs without opening any radio."""
from time import monotonic
import struct
import unittest

from overdrive import protocol as wire
from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive
from overdrive.track import Navigator, Circuit, Section
from tests import confirm_map

LOOP = (33, 17, 18, 36, 20, 23, 34, 33)
MAP = Circuit(tuple(Section(p, k) for p, k in zip(LOOP, "FLLSLLA")))


def boundary(piece):
    wheel = {33: (22, 22), 34: (34, 34), 36: (55, 55), 39: (56, 56), 40: (56, 56)}
    return wire.packet(0x29, bytes(14) + bytes(wheel.get(piece, (39,46))))



def code(piece, lane=1, speed=260, flags=0):
    row = (0, 5, 10, 15)[lane]
    if piece in wire.CURVES:
        location = 2 * row + max(0, row - 10)
    else:
        location = row * {33: 1, 34: 2}.get(piece, 3)
    return wire.packet(0x27, struct.pack("<BBfHB", location, piece, wire.LANES[lane], speed, flags))


class CircuitTests(unittest.TestCase):
    def test_same_id_neighbor_needs_a_boundary(self):
        t, nav = wire.Telemetry(), Navigator()
        now = 1
        for piece in (33, 17, 17, 36, 18, 18, 34):
            t.feed(code(piece), now)
            self.assertIsNone(nav.position(t))
            self.assertIsNone(nav.position(t))
            t.feed(boundary(piece), now+.1)
            self.assertIsNone(nav.transition(t))
            now += .5
        t.feed(code(33), now)
        self.assertEqual(nav.position(t).evidence, "optical")
        self.assertIsNone(nav.position(t))
        self.assertEqual(len(nav.circuit.tiles), 6)

    def test_partial_circuit_to_find_line_does_not_count(self):
        t, nav = wire.Telemetry(), Navigator(MAP)
        for i, piece in enumerate((36, 20, 23, 34, 33)):
            t.feed(code(piece), 1+i)
            self.assertIsNone(nav.position(t))
            t.feed(boundary(piece), 1.2+i)
            self.assertIsNone(nav.transition(t))
        self.assertEqual(nav.index, 1)


class RaceTests(unittest.TestCase):
    def setUp(self):
        self.c = Console(race=True, laps=1)
        self.r = self.c.race
        confirm_map(self.c, MAP)
        self.p1 = self.player(8)

    def player(self, model):
        p = self.c.attach("DS4")
        d = Drive(Vehicle(f"test{model}", model, None), self.c.stop_all)
        p.drive = d
        d.ready = True
        d.on_position = lambda t: self.r.position(p, t)
        d.on_transition = lambda t: self.r.transition(p, t)
        p.sample(0, 0, monotonic())
        return p

    def press(self, player):
        self.c.command(player, "confirm")

    def send(self, player, sequence, lane=1):
        for idx, x in enumerate(sequence):
            if not player.drive.armed:
                break
            course = self.r.entries[player.number].course
            if course.last_exit is not None:
                course.last_exit -= .6
            # An exit follows each section except the final stripe where we park.
            data = code(x, lane)
            if idx < len(sequence)-1:
                data += boundary(x)
            player.drive._notification(None, data)

    def settle(self):
        for p in self.r.drivers:
            d = p.drive
            d.need_stop = False
            d.telemetry.last_motion -= 1
            entry = self.r.entries[p.number]
            d._notification(None, code(34 if entry.assigned is not None else 33, entry.lane, 0))
            p.sample(0, 0, monotonic())
        self.r.since -= 1
        self.c.poll()

    def park_pair_car(self, player):
        entry = self.r.entries[player.number]
        self.send(player, LOOP[:-1], entry.assigned)
        self.assertIsNotNone(entry.brake_at)
        entry.brake_at = monotonic()
        self.c.poll()
        self.assertTrue(entry.arrived)

    def form(self):
        self.press(self.p1)
        self.send(self.p1, LOOP)
        self.assertEqual(self.r.phase, "Lineup")
        self.settle()

    def fast_final_lap(self):
        self.r.laps = 2
        self.form()
        self.press(self.p1)
        self.c.poll()
        self.r.since -= 3.1
        self.p1.drive.telemetry.last_motion -= 3.1
        self.c.poll()
        self.assertEqual(self.r.phase, "Racing")
        self.send(self.p1, LOOP)
        entry = self.r.entries[1]
        for piece in LOOP[:-1]:
            entry.course.last_exit -= .5
            packet = boundary(piece)
            if piece == 36:
                first = code(36, speed=800)
                second = bytearray(first)
                second[2] += 1
                packet = first + second + packet
            elif piece == 34:
                packet = code(34, speed=800) + packet
            self.p1.drive._notification(None, packet)
        self.assertTrue(entry.course.needs_stripe)
        self.assertEqual(entry.laps, 1)
        self.assertIsNone(self.r.winner)
        return entry

    def test_fast_finish_waits_for_stripe(self):
        entry = self.fast_final_lap()
        self.p1.drive._notification(None, code(33, speed=800))
        self.assertEqual((self.r.winner, entry.laps, entry.recovered), (1, 2, 1))

    def test_fast_finish_can_cross_into_another_lane(self):
        entry = self.fast_final_lap()
        d = self.p1.drive
        d.telemetry.lateral.request(2, monotonic())
        self.assertIsNone(self.r.winner)
        d._notification(None, code(33, lane=2, speed=800))
        self.assertEqual((self.r.winner, entry.laps, entry.recovered, entry.lane), (1, 2, 1, 2))

    def test_unconfirmed_fast_finish_reacquires_without_a_winner(self):
        entry = self.fast_final_lap()
        entry.course.stripe_time -= .51
        self.c.poll()
        self.assertTrue(self.p1.drive.armed)
        self.assertIsNone(self.r.winner)
        self.assertIn("optical 33", entry.course.rejoining)
        self.assertEqual(entry.laps, 1)

    def test_wait_for_every_driver_and_every_arrival(self):
        p2 = self.player(16)
        self.press(self.p1)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.p1.drive.armed)
        p2.sample(1, 0, monotonic())
        self.press(p2)
        self.assertFalse(p2.drive.armed)
        p2.sample(0, 0, monotonic())
        self.press(p2)
        self.assertEqual(self.r.phase, "Formation")
        for p in (self.p1, p2):
            self.assertEqual(p.drive.target, 500)
            p.sample(1, 0, monotonic())
            self.c.command(p, "square")
            self.assertEqual(p.drive.target, 500)
            self.assertFalse(p.drive.turbo_until)
            self.c.command(p, "right")
            self.assertEqual(p.drive.request, 0)
        self.assertEqual({e.assigned for e in self.r.entries.values()}, {1, 2})
        self.park_pair_car(self.p1)
        self.assertEqual(self.p1.drive.target, 0)
        self.assertEqual(self.r.phase, "Formation")
        self.assertTrue(p2.drive.automatic)
        self.press(self.p1)
        self.assertFalse(self.p1.drive.armed)
        self.park_pair_car(p2)
        self.assertEqual(self.r.phase, "Lineup")
        self.assertFalse(any(e.laps for e in self.r.entries.values()))
        self.press(self.p1)
        self.assertFalse(self.r.entries[1].confirmed)
        self.settle()
        self.assertEqual(self.r.phase, "Countdown")
        self.assertFalse(any(p.drive.armed for p in (self.p1, p2)))
        self.c.command(p2, "square")
        self.assertFalse(p2.drive.turbo_until)
        self.r.since -= 3.1
        for p in (self.p1, p2):
            p.drive.telemetry.last_motion -= 3.1
        self.c.poll()
        self.assertEqual(self.r.phase, "Racing")
        self.assertTrue(all(p.drive.armed and not p.drive.target for p in (self.p1, p2)))
        self.send(p2, [34, 33], 2)
        self.assertEqual(self.r.entries[2].laps, 0)
        p2.sample(1, 0, monotonic())
        self.assertEqual(p2.drive.target, 1000)
        self.c.command(p2, "square")
        self.assertEqual(p2.drive.target, 1400)
        self.send(p2, LOOP, 2)
        self.assertEqual(self.r.winner, 2)
        self.assertTrue(all(not p.drive.armed for p in (self.p1, p2)))
        self.assertFalse(p2.drive.turbo_until)
        self.press(self.p1)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.r.entries)
        self.assertIsNone(self.r.winner)

    def test_manual_check_blocks_wrong_lane_and_off_line(self):
        self.form()
        d = self.p1.drive
        for packet in (code(33, 0, 0), code(36, 1, 0)):
            d._notification(None, packet)
            self.press(self.p1)
            self.c.poll()
            self.assertEqual(self.r.phase, "Lineup")
            d.telemetry.last_position -= 10
            d.telemetry.last_speed -= 10
            self.press(self.p1)
            self.c.poll()
            self.assertEqual(self.r.phase, "Lineup")
        d._notification(None, code(33, 1, 0))
        self.press(self.p1)
        self.c.poll()
        self.assertEqual(self.r.phase, "Countdown")
        d._notification(None, code(17, 1, 200))
        self.c.poll()
        self.assertEqual(self.r.phase, "Lineup")
        self.assertFalse(d.armed)

    def test_released_throttle_during_countdown_does_not_launch_or_cancel(self):
        self.form()
        self.press(self.p1)
        self.c.poll()
        self.p1.sample(.9, 0, monotonic())
        self.c.poll()
        self.assertEqual(self.r.phase, "Countdown")
        self.assertEqual(self.p1.drive.target, 0)
        self.p1.sample(0, 0, monotonic())
        self.r.since -= 3.2
        self.p1.drive.telemetry.last_motion -= 3.2
        self.c.poll()
        self.assertEqual(self.r.phase, "Racing")
        self.assertEqual(self.p1.drive.target, 0)

    def test_abort_on_missing_corner_or_approach(self):
        for route in ((33, 17, 36), (33, 34), (33, 17, 18, 36, 20, 23, 33),
                      (34, 17), (17, 18, 36, 20, 23, 17)):
            with self.subTest(route=route):
                self.setUp()
                self.press(self.p1)
                self.send(self.p1, route)
                self.assertEqual(self.r.phase, "Lobby")
                self.assertFalse(self.p1.drive.armed)
                self.assertTrue(self.c.warning)

    def test_late_controller_blocks_start(self):
        self.form()
        self.c.attach("Extra DS4")
        self.press(self.p1)
        self.c.poll()
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.p1.drive.armed)

    def test_no_countdown_without_a_line_reading(self):
        self.press(self.p1)
        self.send(self.p1, LOOP[:-1])
        self.r.since -= 46
        self.c.poll()
        self.assertEqual(self.r.phase, "Lobby")
        self.assertEqual(self.p1.drive.target, 0)
        self.assertIsNone(self.r.winner)

    def test_missing_approach_code_blocks_automatic_lineup(self):
        self.press(self.p1)
        self.send(self.p1, LOOP[:-2])
        nav = self.r.entries[1].course
        for piece in (23, 34):
            nav.last_exit -= .6
            self.p1.drive._notification(None, boundary(piece))
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.p1.drive.armed)
        self.assertIn("approach", self.c.message)

    def test_uncertain_finish_order_stops_for_review(self):
        p2 = self.player(16)
        for p in (self.p1, p2):
            self.press(p)
        self.park_pair_car(self.p1)
        self.park_pair_car(p2)
        self.settle()
        self.r.since -= 3.1
        for p in (self.p1, p2):
            p.drive.telemetry.last_motion -= 3.1
        self.c.poll()
        self.send(self.p1, LOOP[:-1])
        self.r.entries[1].course.last_exit -= .6
        self.p1.drive._notification(None, boundary(34))
        self.send(p2, LOOP, 2)
        self.assertEqual(self.r.phase, "Review")
        self.assertIsNone(self.r.winner)
        self.assertTrue(all(not p.drive.armed for p in (self.p1, p2)))

    def test_reverse_flag_and_telemetry_gap(self):
        self.press(self.p1)
        self.p1.drive._notification(None, code(33, flags=0x20))
        self.assertFalse(self.p1.drive.armed)
        self.setUp()
        self.press(self.p1)
        self.send(self.p1, LOOP[:-1])
        self.r.entries[1].last_fix -= 3
        self.send(self.p1, [33])
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.p1.drive.armed)

    def test_drivers_can_use_the_same_lane_after_go(self):
        p2 = self.player(15)
        for p in (self.p1, p2):
            self.press(p)
        self.park_pair_car(self.p1)
        self.park_pair_car(p2)
        self.settle()
        self.r.since -= 3.1
        for p in (self.p1, p2):
            p.drive.telemetry.last_motion -= 3.1
        self.c.poll()
        self.assertEqual(self.r.phase, "Racing")
        self.send(p2, [33, 17], 2)
        self.send(self.p1, LOOP[:4], 1)
        self.send(self.p1, LOOP[3:6], 2)
        self.assertEqual([e.lane for e in self.r.entries.values()], [2, 2])
        self.assertEqual(self.r.phase, "Racing")
        self.send(self.p1, LOOP[5:], 1)
        self.assertEqual((self.r.winner, self.r.entries[1].laps, self.r.entries[2].laps), (1, 1, 0))

    def test_shared_lane_stops_all_during_formation(self):
        p2 = self.player(15)
        p3 = self.player(14)
        self.press(self.p1)
        self.press(p2)
        self.press(p3)
        self.send(self.p1, [33])
        self.send(p2, [33])
        self.assertEqual(self.r.phase, "Lobby")
        self.assertTrue(all(not p.drive.armed for p in (self.p1, p2)))

    def test_brake_and_controller_loss_cancel_formation(self):
        p2 = self.player(16)
        self.press(self.p1)
        self.press(p2)
        p2.sample(0, 1, monotonic())
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.p1.drive.armed)
        for p in (self.p1, p2):
            p.drive.need_stop = False
            p.sample(0, 0, monotonic())
            self.press(p)
        self.assertTrue(self.p1.drive.armed)
        self.c.detach(p2)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.p1.drive.armed)

    def test_stop_clears_confirmation(self):
        self.form()
        self.press(self.p1)
        self.c.poll()
        self.c.stop_all()
        self.assertFalse(self.r.entries)
        self.assertFalse(self.p1.drive.armed)
        self.assertEqual(self.r.phase, "Lobby")

    def test_startup_regression_from_ground_shock(self):
        d = self.p1.drive
        d._notification(None, bytes.fromhex("053f00000000"))
        self.press(self.p1)
        d._notification(None, bytes.fromhex("07362800ee020000"))
        self.assertTrue(d.armed)
        d._notification(None, bytes.fromhex("053f01000000"))
        self.assertTrue(d.armed)
        d._notification(None, bytes.fromhex("053f00000000"))
        self.assertFalse(d.armed)
