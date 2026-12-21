"""Replay optical reports and driver inputs without opening any radio."""
from time import monotonic
import struct
import unittest

from overdrive import protocol as wire
from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive
from overdrive.race import Oval

LOOP = (33, 17, 18, 36, 20, 23, 34, 33)


def code(piece, lane=1, speed=260, flags=0):
    row = (0, 5, 10, 15)[lane]
    if piece in wire.CURVES:
        location = 2 * row + max(0, row - 10)
    else:
        location = row * {33: 1, 34: 2}.get(piece, 3)
    return wire.packet(0x27, struct.pack("<BBfHB", location, piece, wire.LANES[lane], speed, flags))


class CircuitTests(unittest.TestCase):
    def test_same_id_neighbor_needs_a_boundary(self):
        t, oval = wire.Telemetry(), Oval()
        def observe(piece):
            t.feed(code(piece), monotonic())
            return oval.observe(t)
        for piece in (33, 33, 17, 17, 17):
            self.assertFalse(observe(piece))
        self.assertEqual(oval.turns, 1)
        t.feed(wire.packet(0x29, bytes([17, 17, 0, 0, 0, 0, 0])), monotonic())
        for piece in (17, 36, 36, 20, 23, 34, 34):
            self.assertFalse(observe(piece))
        self.assertTrue(observe(33))
        self.assertFalse(observe(33))

    def test_partial_circuit_to_find_line_does_not_count(self):
        t, oval = wire.Telemetry(), Oval()
        for piece in (36, 20, 23, 34, 33, 33):
            t.feed(code(piece), monotonic())
            self.assertFalse(oval.observe(t))
        self.assertTrue(oval.anchored)
        for piece in (17, 18, 36, 39, 40, 20, 23, 34, 33):
            t.feed(code(piece), monotonic())
            self.assertEqual(oval.observe(t), piece == 33)


class RaceTests(unittest.TestCase):
    def setUp(self):
        self.c = Console(race=True, laps=1)
        self.r = self.c.race
        self.p1 = self.player(8)

    def player(self, model):
        p = self.c.attach("DS4")
        d = Drive(Vehicle(f"test{model}", model, None), self.c.stop_all)
        p.drive = d
        d.ready = True
        d.on_position = lambda t: self.r.position(p, t)
        p.sample(0, 0, monotonic())
        return p

    def press(self, player):
        self.c.command(player, "confirm")

    def send(self, player, sequence, lane=1):
        # Exercise coalesced reports, including both halves of the line.
        player.drive._notification(None, b"".join(code(x, lane) for x in sequence))

    def settle(self):
        for p in self.r.drivers:
            d = p.drive
            d.need_stop = False
            d.telemetry.last_motion -= 1
            d._notification(None, code(33, self.r.entries[p.number].lane, 0))
            p.sample(0, 0, monotonic())
        self.r.since -= 1
        self.c.poll()

    def form(self):
        self.press(self.p1)
        self.send(self.p1, LOOP)
        self.assertEqual(self.r.phase, "Lineup")
        self.settle()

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
            self.assertEqual(p.drive.target, 300)
            p.sample(1, 0, monotonic())
            self.assertEqual(p.drive.target, 300)
            self.c.command(p, "right")
            self.assertEqual(p.drive.request, 0)
        self.send(self.p1, LOOP[:-1])
        self.assertEqual(self.p1.drive.target, 180)
        self.send(self.p1, [33])
        self.assertEqual(self.p1.drive.target, 0)
        self.assertEqual(self.r.phase, "Formation")
        self.assertTrue(p2.drive.automatic)
        self.press(self.p1)
        self.assertFalse(self.p1.drive.armed)
        self.send(p2, LOOP, 2)
        self.assertEqual(self.r.phase, "Lineup")
        self.assertFalse(any(e.laps for e in self.r.entries.values()))
        self.press(self.p1)
        self.assertFalse(self.r.entries[1].confirmed)
        self.settle()
        self.press(self.p1)
        self.c.poll()
        self.assertEqual(self.r.phase, "Lineup")
        self.press(p2)
        self.c.poll()
        self.assertEqual(self.r.phase, "Countdown")
        self.assertFalse(any(p.drive.armed for p in (self.p1, p2)))
        self.r.since -= 3.1
        for p in (self.p1, p2):
            p.drive.telemetry.last_motion -= 3.1
        self.c.poll()
        self.assertEqual(self.r.phase, "Racing")
        self.assertTrue(all(p.drive.armed and not p.drive.target for p in (self.p1, p2)))
        self.send(p2, [34, 33, 33], 2)
        self.assertEqual(self.r.entries[2].laps, 0)
        p2.sample(.6, 0, monotonic())
        self.assertGreater(p2.drive.target, 0)
        self.send(p2, LOOP, 2)
        self.assertEqual(self.r.winner, 2)
        self.assertTrue(all(not p.drive.armed for p in (self.p1, p2)))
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

    def test_throttle_during_countdown_cannot_launch(self):
        self.form()
        self.press(self.p1)
        self.c.poll()
        self.p1.sample(.9, 0, monotonic())
        self.r.since -= 3.2
        self.c.poll()
        self.assertEqual(self.r.phase, "Lineup")
        self.assertEqual(self.p1.drive.target, 0)
        self.p1.sample(0, 0, monotonic())
        self.c.poll()
        self.assertEqual(self.r.phase, "Lineup")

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

    def test_shared_lane_stops_all(self):
        p2 = self.player(15)
        self.press(self.p1)
        self.press(p2)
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
