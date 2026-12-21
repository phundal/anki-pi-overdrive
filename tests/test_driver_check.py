import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from time import monotonic
import unittest

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame as pg

from overdrive import protocol as wire
from overdrive.console import Console
from overdrive.display import Display, SIZE, font
from overdrive.inputs import Inputs
from overdrive.reports import Reports
from overdrive.session import DriverCheck, Recorder, summarize
from tests import confirm_map
from tests.test_drive import until


def position(lane):
    return wire.packet(0x27, struct.pack("<BBfHB", lane * 15, 40, 0., 300, 0))


class DriverMeasurementTests(unittest.TestCase):
    def test_partial_overlap_gaps_and_no_reports_when_stopped(self):
        trial = DriverCheck([("a", "P1"), ("b", "P2")], 0)
        a, b = trial.drivers.values()
        for tag in ("a", "b"):
            trial.record(0, tag, "tx", wire.STOP.hex())
            trial.record(0, tag, "armed", "yes")
        trial.record(1, "a", "tx", wire.speed(300).hex())
        trial.record(1.5, "a", "rx", position(1).hex())
        trial.record(2, "b", "tx", wire.speed(300).hex())
        trial.record(2.1, "b", "rx", wire.packet(0x17).hex())
        trial.record(2.2, "a", "rx", (position(1) + position(2)).hex())
        trial.record(2.5, "a", "tx", wire.STOP.hex())
        trial.record(2.75, "b", "rx", position(1).hex())
        trial.record(3, "a", "tx", wire.speed(300).hex())
        trial.record(3.1, "a", "tx", wire.speed(400).hex())
        trial.record(3.5, "b", "lost", "disconnect")
        trial.finish(3.6, "Link lost")
        self.assertAlmostEqual(trial.duration, 1.)
        self.assertAlmostEqual(a.max_gap, .7)
        self.assertAlmostEqual(b.max_gap, .75)
        self.assertEqual((a.joint_reports, b.joint_reports), (2, 0))
        self.assertEqual((a.brakes, b.brakes, b.losses), (1, 0, 1))
        self.assertIn("reporting 1/2", trial.summary(1))
        trial.record(3.7, "a", "tx", wire.STOP.hex())
        trial.record(4, "b", "claim", "P2")
        trial.record(4.1, "b", "tx", wire.STOP.hex())
        self.assertEqual(trial.stops_written, {"a"})

    def test_match_one_lane_per_write_and_only_until_stop(self):
        trial = DriverCheck([("a", "P1")], 0)
        trial.record(0, "a", "armed", "yes")
        trial.record(.1, "a", "tx", wire.speed(300).hex())
        trial.record(.2, "a", "tx", wire.lane_change(2).hex())
        trial.record(.3, "a", "rx", position(1).hex())
        self.assertEqual(trial.drivers["a"].lane_matches, 0)
        trial.record(.4, "a", "rx", (position(2) * 2).hex())
        trial.record(.8, "a", "tx", wire.lane_change(1).hex())
        trial.record(.9, "a", "tx", wire.speed(0).hex())
        trial.record(1., "a", "rx", position(1).hex())
        trial.finish(1., "End")
        s = trial.drivers["a"]
        self.assertEqual((s.brakes, s.lanes, s.lane_matches), (0, 2, 1))

    def test_lane_tap_is_not_confirmed_by_boundary_jitter(self):
        trial = DriverCheck([("a", "P1")], 0)
        trial.record(0, "a", "armed", "yes")
        trial.record(.1, "a", "rx", position(1).hex())
        trial.record(.2, "a", "tx", wire.lane_change(2).hex())
        boundary = wire.packet(0x27, struct.pack("<BBfHB", 24, 40, 0., 300, 0))
        trial.record(.3, "a", "rx", boundary.hex())
        self.assertEqual(trial.drivers["a"].lane_matches, 0)
        trial.record(.4, "a", "rx", position(2).hex())
        self.assertEqual(trial.drivers["a"].lane_matches, 1)

    def test_incomplete_recording_and_duplicate_tags(self):
        with self.assertRaises(ValueError):
            DriverCheck([("a", "P1"), ("a", "P2")], 0)
        with TemporaryDirectory() as folder:
            path = Path(folder)/"drive-trial.csv"
            with Recorder(path, False) as log:
                log("", "check_start", json.dumps([["a", "P1"]]))
                log("a", "tx", wire.speed(300).hex())
            report = summarize(path)
            self.assertIn("Incomplete recording", report)
            self.assertIn("no final stop write", report)


class DriverCheckTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory/"demo-trial.csv"
        trace = self.enterContext(Recorder(self.path, True))
        self.c = Console(True, trace, pads_only=True)
        self.addAsyncCleanup(self.c.shutdown)
        self.p = self.c.attach("Pad")

    async def test_requires_track_ready_vehicle_and_fresh_manual_input(self):
        c, p = self.c, self.p
        c.command(p, "check_view")
        self.assertFalse(c.check_view)
        confirm_map(c)
        c.command(p, "check_view")
        c.start_check()
        self.assertFalse(c.checking)
        c.choose(p)
        c.start_check()
        self.assertFalse(c.checking)
        await until(lambda: p.drive.ready)
        p.sample(1, 0, monotonic())
        c.start_check()
        self.assertFalse(c.checking)
        p.sample(0, 0, monotonic())
        c.choose(p)
        self.assertFalse(p.drive.armed)
        c.start_check()
        self.assertTrue(c.checking)
        self.assertFalse(p.drive.armed)
        c.command(p, "map")
        c.command(p, "track")
        c.command(p, "check_view")
        self.assertIsNone(c.track_step)
        self.assertTrue(c.check_view)
        other = c.attach("Pad")
        c.choose(other)
        self.assertIsNone(other.drive)
        c.choose(p)
        self.assertTrue(p.drive.armed)
        c.command(p, "release")
        self.assertFalse(c.checking)
        self.assertFalse(p.drive.armed)

    async def test_four_cars_link_loss_and_fresh_reconnect(self):
        c = self.c
        confirm_map(c)
        for _ in range(3):
            c.attach("Pad")
        for p, index in zip(c.players, (5, 6, 7, 8)):
            p.cursor = index
            c.choose(p)
        await until(lambda: all(p.drive.ready for p in c.players))
        c.command(self.p, "check_view")
        for p in c.players:
            p.sample(0, 0, monotonic())
        c.start_check()
        for p in c.players:
            c.choose(p)
            p.sample(.7, 0, monotonic())
        await until(lambda: all(s.joint_reports for s in c.check.drivers.values()))
        lost = c.players[1]
        client = lost.drive._client
        with self.assertLogs("overdrive", level="WARNING"):
            client.is_connected = False
            client.disconnected(client)
            await lost.task
        c.poll()
        await until(lambda: c.stopped)
        self.assertFalse(c.checking)
        self.assertIsNone(lost.drive)
        self.assertEqual(len(c.check.stops_written), 3)
        self.assertTrue(all(not p.drive or p.drive._client.target == 0 for p in c.players))
        c.choose(lost)
        await until(lambda: lost.drive.ready)
        self.assertFalse(lost.drive.armed)
        self.assertEqual(lost.drive._client.target, 0)
        report = " ".join(Reports(True, self.directory).lines)
        self.assertIn("reporting 4/4", report)
        self.assertIn("losses 1", report)
        self.assertIn("final stop writes 3/4", report)
        self.assertIn("no final stop write", report)

    async def test_scaled_mouse_start_keyboard_stop_and_home(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        self.addCleanup(pg.quit)
        self.addCleanup(font.cache_clear)
        c, p = self.c, self.p
        confirm_map(c)
        controls, view = Inputs(c), Display()
        self.addCleanup(controls.close)
        viewport = pg.Rect(60, 80, 640, 400)

        def click(action):
            view.draw(c)
            rect = next(rect for rect, name in view.buttons if name == action)
            pos = viewport.x + rect.centerx//2, viewport.y + rect.centery//2
            controls.pointer(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=pos), view, viewport)

        click("check_view")
        c.choose(p)
        await until(lambda: p.drive.ready)
        p.sample(0, 0, monotonic())
        click("check_start")
        view.draw(c)
        self.assertTrue(c.stopped and c.checking)
        controls.event(pg.event.Event(pg.KEYDOWN, key=pg.K_SPACE))
        await until(lambda: c.stopped)
        self.assertFalse(c.checking)
        p.sample(0, 0, monotonic())
        controls.event(pg.event.Event(pg.KEYDOWN, key=pg.K_c))
        self.assertTrue(c.checking)
        await c.shutdown()
        self.assertIn("Session closed by operator", summarize(self.path))
