"""Manual turbo through the normal input, safety and simulated BLE paths."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

from overdrive import protocol as wire
from overdrive.console import Console
from overdrive.drive import CRAWL_SPEED, Drive
from overdrive.session import Recorder, summarize
from overdrive.simulator import fleet
from overdrive.track import CurveAssist
from tests import confirm_map
from tests.test_drive import until


class TurboTests(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch("overdrive.drive.monotonic", return_value=10.0))

    def manual(self, **settings):
        d = Drive(fleet()[0], self.fail, **settings)
        d.ready = True
        d.sample(0, 0, 10)
        self.assertEqual(d.arm(), "")
        return d

    def test_tap_needs_gas_and_cannot_extend_or_reset_position_timeout(self):
        d = self.manual()
        d.start_turbo()
        self.assertEqual((d.target, d.turbo_until), (0, 0))
        d.sample(1, 0, 10)
        self.assertEqual(d.target, 1000)
        d.start_turbo()
        self.assertEqual((d.target, d.turbo_until), (1400, 13))
        for step in range(1, 12):
            self.clock.return_value = 10 + step/4
            d.sample(.628, 0, self.clock())
            d.start_turbo()
            self.assertEqual((d.target, d.turbo_until, d.started), (840, 13, 10))
        d.sample(.628, 0, 13)
        self.assertEqual((d.target, d.turbo_until, d.effective_limit), (600, 0, 1000))
        for step in range(20):
            self.clock.return_value = 13 + step/4
            d.sample(1, 0, self.clock())
            d.start_turbo()
            self.assertEqual((d.target, d.turbo_until, d.turbo_ready_at), (1000, 0, 18))
        self.clock.return_value = 18
        d.sample(1, 0, self.clock())
        self.assertEqual(d.target, 1000)
        d.start_turbo()
        self.assertEqual((d.target, d.turbo_until, d.started), (1400, 21, 10))

    def test_cooldown_is_independent_and_expiry_uses_original_deadline(self):
        a, b = self.manual(turbo_seconds=1), self.manual()
        a.sample(1, 0, 10)
        a.start_turbo()
        for now in (10.3, 10.6, 10.9, 11.2):
            self.clock.return_value = now
            for d in (a, b):
                d.sample(1, 0, now)
        a.start_turbo()
        b.start_turbo()
        self.assertEqual((a.target, a.turbo_ready_at, b.target), (1000, 16, 1400))

    def test_brake_release_and_stop_cancel_without_resuming(self):
        for gas, brake in ((1, .08), (.07, 0)):
            d = self.manual(speed_limit=500, turbo_seconds=5)
            d.sample(1, 0, 10)
            d.start_turbo()
            self.assertEqual((d.target, d.turbo_until), (1400, 15))
            d.sample(gas, brake, 10)
            d.start_turbo()
            self.assertEqual((d.target, d.turbo_until), (0, 0))
            d.sample(1, 0, 10)
            d.start_turbo()
            self.assertEqual(d.turbo_ready_at, 15)
            self.assertEqual(d.target, 500)
        d = self.manual()
        d.sample(1, 0, 10)
        d.start_turbo()
        d.stop()
        d.start_turbo()
        self.assertEqual((d.target, d.turbo_until), (0, 0))
        self.assertEqual(d.turbo_ready_at, 15)

    def test_boost_returns_to_each_preset_and_can_be_disabled(self):
        for limit in (500, 650, 800, 1000):
            d = self.manual(speed_limit=limit, turbo_seconds=1)
            d.sample(1, 0, 10)
            self.assertFalse(d.start_turbo())
            self.assertEqual(d.target, 1400)
            for i in range(1, 5):
                d.sample(1, 0, 10+i/4)
            self.assertEqual((d.target, d.turbo_until), (limit, 0))
            d = self.manual(speed_limit=limit, turbo_seconds=0)
            d.sample(1, 0, 10)
            self.assertTrue(d.start_turbo())
            self.assertEqual((d.target, d.turbo_until), (limit, 0))
        for value in (-1, .5, 6):
            with self.assertRaises(ValueError):
                self.manual(turbo_seconds=value)
        with self.assertRaises(ValueError):
            self.manual(speed_limit=1400)

    def test_earlier_sessions_retain_their_original_turbo_limit(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "old.csv"
        with Recorder(path, True) as trace:
            trace("", "speed_limit", "650")
            trace("", "turbo_seconds", "2")
        self.assertIn("Turbo target up to 800 mm/s for 2s", summarize(path))
        self.assertNotIn("cooldown", summarize(path))

    def test_slow_recovery_cancels_turbo_and_blocks_new_boosts(self):
        d = self.manual()
        d.sample(1, 0, 10)
        d.start_turbo()
        d.telemetry.on_track = True
        d.telemetry.last_position = 10
        d.mapped_progress(11)
        d.check_position(11.5)
        self.assertTrue(d.recovering)
        self.clock.return_value = 11.5
        d.start_turbo()
        self.assertEqual((d.target, d.turbo_until), (CRAWL_SPEED, 0))

    def test_automatic_motion_takes_priority(self):
        d = self.manual()
        d.sample(1, 0, 10)
        d.start_turbo()
        d.formation_speed(300)
        d.start_turbo()
        self.assertEqual((d.target, d.turbo_until), (300, 0))

    def test_curve_assist_cancels_queued_lane_and_boost_until_confirmed(self):
        d = self.manual()
        d.sample(1, 0, 10)
        d.start_turbo()
        self.assertEqual(d.target, 1400)
        d.request = 1
        d.curve_assist(CurveAssist(1, 1, -22.5, 11.25))
        self.assertEqual((d.target, d.turbo_until, d.request), (850, 0, 0))
        d.start_turbo()
        self.assertEqual((d.target, d.turbo_until), (850, 0))
        d.curve_assist(None)
        d.sample(1, 0, 10)
        self.assertEqual((d.target, d.turbo_until), (1000, 0))
        d.start_turbo()
        self.assertEqual((d.target, d.turbo_ready_at), (1000, 15))
        d.curve_assist(CurveAssist(1, 1, -22.5, 11.25))
        d.stop()
        self.assertEqual((d.curve_limit, d.curve_resume, d.target), (0, 0, 0))

    def test_square_still_opens_and_cancels_scan_setup(self):
        c = Console(True, race=True)
        p = c.focus
        p.drive = d = Drive(c.cars[0], self.fail)
        d.ready = True
        c.command(p, "square")
        self.assertEqual(c.race.phase, "Scan setup")
        c.command(p, "square")
        self.assertEqual(c.race.phase, "Lobby")
        c.command(p, "turbo")
        self.assertEqual((d.target, d.turbo_until), (0, 0))


class TurboWriterTests(unittest.IsolatedAsyncioTestCase):
    async def test_writer_expires_between_samples_and_records_activation(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "turbo.csv"
        trace = self.enterContext(Recorder(path, True))
        c = Console(True, trace, turbo_seconds=1)
        self.addAsyncCleanup(c.shutdown)
        confirm_map(c)
        p = c.focus
        c.choose(p)
        d = p.drive
        await until(lambda: d.ready)
        p.sample(0, 0, monotonic())
        c.choose(p)
        p.sample(1, 0, monotonic())
        await until(lambda: d._client.target == 1000)
        c.command(p, "square")
        await until(lambda: d._client.target == 1400)
        self.assertEqual(d._client.acceleration, 2100)
        deadline = d.turbo_until
        while monotonic() < deadline - .2:
            p.sample(1, 0, monotonic())
            await asyncio.sleep(.02)
        last = d.last_input
        await until(lambda: d._client.target == 1000)
        self.assertGreaterEqual(monotonic(), deadline)
        self.assertEqual((d.last_input, d._client.acceleration), (last, 1500))
        self.assertTrue(d.armed)
        self.assertEqual(d.turbo_ready_at, deadline + 5)
        c.command(p, "square")
        self.assertEqual(d.target, 1000)
        while monotonic() < d.turbo_ready_at:
            p.sample(1, 0, monotonic())
            await asyncio.sleep(.03)
        self.assertEqual(d._client.target, 1000)
        c.command(p, "square")
        await until(lambda: d._client.target == 1400)
        p.sample(1, 1, monotonic())
        await until(lambda: d._client.target == 0)
        self.assertEqual(d._client.written[-1], wire.STOP)
        self.assertFalse(d.turbo_until)
        report = summarize(path)
        self.assertIn("Full throttle target 1000 mm/s", report)
        self.assertIn("Turbo target up to 1400 mm/s for 1s", report)
        self.assertIn("Turbo cooldown 5s", report)
        self.assertIn("2 turbo activations", report)
        self.assertIn(",turbo,expired", path.read_text())
        self.assertIn(",turbo,brake", path.read_text())
