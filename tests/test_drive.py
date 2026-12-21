import asyncio
import tempfile
import unittest
from pathlib import Path
from time import monotonic

from overdrive import protocol as wire
from overdrive.console import Console
from overdrive.drive import Drive
from overdrive.simulator import Simulator, fleet
from overdrive.session import Recorder, summarize
from tests import confirm_map


async def until(condition, timeout=2.5):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


class DriveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.c = Console(demo=True)
        confirm_map(self.c)
        self.p = self.c.players[0]
        self.addAsyncCleanup(self.c.shutdown)

    async def connect(self, p=None):
        p = p or self.p
        self.c.command(p, "confirm")
        await until(lambda: p.drive.ready)
        p.sample(0, 0, monotonic())
        return p.drive

    async def moving(self):
        d = await self.connect()
        self.c.choose(self.p)
        self.p.sample(0.65, 0, monotonic())
        await until(lambda: d.telemetry.measured)
        return d

    async def test_handshake_arm_brakes_and_stop(self):
        d = await self.connect()
        self.assertEqual(d.telemetry.firmware, 11866)
        self.assertEqual(d.telemetry.mv, 4070)
        self.assertFalse(d.armed)
        self.assertEqual(d._client.target, 0)
        self.p.sample(.8, 0, monotonic())
        self.c.choose(self.p)
        self.assertFalse(d.armed)
        self.p.sample(.02, .01, monotonic())
        self.c.choose(self.p)
        self.assertTrue(d.armed)
        self.p.sample(1, 0, monotonic())
        await until(lambda: d._client.target == 1000)
        self.assertEqual(d._client.acceleration, 1500)
        self.p.sample(1, 1, monotonic())
        await until(lambda: d._client.target == 0)
        self.assertEqual(d._client.written[-1], wire.STOP)
        self.c.stop_all()
        self.p.sample(1, 0, monotonic())
        self.assertFalse(d.armed)
        self.assertEqual(d.target, 0)

    async def test_speed_presets_and_automatic_movement(self):
        for limit, accel in ((500, 750), (650, 975), (800, 1200), (1000, 1500)):
            with self.subTest(limit=limit):
                c = Console(True, speed_limit=limit)
                confirm_map(c)
                self.addAsyncCleanup(c.shutdown)
                p = c.players[0]
                c.choose(p)
                await until(lambda: p.drive.ready)
                p.sample(0, 0, monotonic())
                c.choose(p)
                client = p.drive._client
                p.sample(.07, 0, monotonic())
                self.assertEqual(p.drive.target, 0)
                p.sample(.535, 0, monotonic())
                self.assertLessEqual(abs(p.drive.target - limit/2), 5)
                p.sample(1, 0, monotonic())
                await until(lambda: client.target == limit)
                self.assertEqual(client.acceleration, accel)
                p.sample(1, 1, monotonic())
                await until(lambda: client.target == 0)
                self.assertEqual(client.written[-1], wire.STOP)
                p.sample(0, 0, monotonic())
                p.drive.formation_speed(300)
                p.sample(1, 0, monotonic())
                await until(lambda: client.target == 300)
                self.assertEqual(client.acceleration, 750)
                p.drive.formation_speed(500)
                await until(lambda: client.target == 500)
                self.assertEqual(client.acceleration, 750)
                with self.assertRaises(ValueError):
                    p.drive.formation_speed(501)
                c.stop_all()
                await until(lambda: client.target == 0)

    async def test_one_press_one_lane_and_opposite(self):
        d = await self.moving()
        self.c.command(self.p, "right")
        self.c.command(self.p, "right")
        await until(lambda: d._client.lane == 2)
        self.assertEqual(len([x for x in d._client.written if x[1] == 0x25]), 1)
        await until(lambda: d.telemetry.lane == 2)
        d.last_lane -= .5
        self.c.command(self.p, "left")
        await until(lambda: d._client.lane == 1)

    async def test_stale_or_boundary_reading_inhibits_lateral_motion(self):
        d = await self.moving()
        before = len(d._client.written)
        d.telemetry.last_position -= 1
        d.request = 1
        await d._steer(monotonic())
        self.assertIn("reading", d.label)
        d.telemetry.last_position = monotonic()
        d.telemetry.optical = -67.5
        d.request = -1
        await d._steer(monotonic())
        self.assertEqual(d.label, "Track edge")
        self.assertEqual(len(d._client.written), before)

    async def test_controller_timeout_and_recovery(self):
        d = await self.moving()
        await until(lambda: not d.armed and not d._client.target)
        self.assertIn("timed out", self.c.message)
        self.c.choose(self.p)
        self.assertFalse(d.armed)
        self.p.sample(0, 0, monotonic())
        self.c.choose(self.p)
        self.assertTrue(d.armed)
        self.assertEqual(d.target, 0)

    async def test_position_watchdog(self):
        d = await self.moving()
        d._client.task.cancel()
        d.started = d.telemetry.last_position = monotonic() - 2.2
        await until(lambda: not d.armed and not d._client.target)
        self.assertIn("position", self.c.message)

    async def test_off_track_event(self):
        d = await self.moving()
        d._notification(None, wire.packet(0x2b))
        self.assertFalse(d.armed)
        await until(lambda: not d._client.target)

    async def test_reconnect_does_not_rearm(self):
        d = await self.moving()
        self.c.command(self.p, "release")
        await self.p.task
        self.assertEqual(d._client.written[-3:], [wire.STOP, wire.LIGHT_OFF, wire.DISABLE])
        self.c.poll()
        self.assertIsNone(self.p.drive)
        new = await self.connect()
        self.assertIsNot(new, d)
        self.assertFalse(new.armed)
        self.assertEqual(new.target, 0)

    async def test_exclusive_claim_and_docked_vehicle(self):
        await self.connect()
        other = self.c.attach("DualShock 4")
        other.cursor = self.p.cursor
        self.c.choose(other)
        self.assertIsNone(other.drive)
        self.assertIn("claimed", self.c.message)
        from dataclasses import replace
        self.c.cars[1] = replace(self.c.cars[1], charging=True)
        other.cursor = 1
        self.c.choose(other)
        self.assertIsNone(other.drive)
        self.assertIn("charger", self.c.message)
        self.c.scan()
        self.assertIsNone(self.c.scanner)

    async def test_wrong_service_blocks_even_shutdown_writes(self):
        d = Drive(fleet()[0], self.c.stop_all)
        client = Simulator(0, disconnected_callback=d._disconnect)
        client.services.get_service = lambda _: None
        with self.assertLogs("overdrive", level="WARNING"):
            await d.run(lambda *a, **k: client, asyncio.Lock())
        self.assertEqual(client.written, [])
        self.assertFalse(client.is_connected)
        self.assertFalse(d.ready)

    async def test_link_loss_stops_other_drivers(self):
        p2 = self.c.attach("DualShock 4")
        p2.cursor = 1
        d1 = await self.connect()
        d2 = await self.connect(p2)
        for p in (self.p, p2):
            self.c.choose(p)
            p.sample(.8, 0, monotonic())
        await until(lambda: d1._client.target and d2._client.target)
        with self.assertLogs("overdrive", level="WARNING"):
            d2._client.is_connected = False
            d2._client.disconnected(d2._client)
            await p2.task
        await until(lambda: d1._client.target == 0)
        self.assertFalse(d1.armed)
        self.c.poll()
        self.assertIsNone(p2.drive)
        self.assertTrue(self.c.warning)
        self.assertIn("disconnected. Verify it stopped.", self.c.message)

    async def test_reports_compare_selected_target_with_vehicle_readings(self):
        def position(speed):
            return wire.packet(0x27, bytes(6) + speed.to_bytes(2, "little"))

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trial.csv"
            with Recorder(path, True) as trace:
                Console(True, trace, speed_limit=800)
                trace("car", "claim", "P1 Dynamo")
                trace("car", "rx", "053f01000100")
                trace("car", "rx", "053f01000100")
                trace("car", "tx", wire.speed(300).hex())
                trace("car", "rx", position(304).hex())
                trace("car", "tx", wire.speed(800).hex())
                trace("car", "rx", (position(780) + position(810) + wire.packet(0x36, bytes(6))).hex())
                trace("car", "tx", wire.STOP.hex())
                trace("car", "rx", position(0).hex())
            report = summarize(path)
            self.assertEqual(report.count("Low battery reported by vehicle"), 1)
            self.assertIn("Full throttle target 800 mm/s", report)
            self.assertIn("median reported speed 795 mm/s (2 position reports)", report)
            self.assertIn("peak 810 mm/s", report)

    async def test_trace_and_summary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trial.csv"
            with Recorder(path, True) as trace:
                self.c.trace = trace
                await self.moving()
                self.c.stop_all()
                await self.c.shutdown()
            report = summarize(path)
            self.assertIn("simulation", report)
            self.assertIn("P1 Dynamo  firmware 11866", report)
            self.assertIn("1 speed writes", report)
            self.assertIn("0 link losses", report)
            with self.assertRaises(FileExistsError):
                with Recorder(path, False):
                    pass
