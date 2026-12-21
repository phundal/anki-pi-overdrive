"""Exercise real SDL mappings with in-process virtual gamepads. No BLE clients."""
import asyncio
import ctypes
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import Mock

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import pygame as pg

from overdrive.__main__ import window
from overdrive.console import Console
from overdrive.drive import Drive
from overdrive.inputs import Inputs, trigger
from overdrive.session import Recorder, summarize
from overdrive.display import Display, SIZE, font
from tests import confirm_map

LIBRARY = Path(pg.__file__).parent / ".dylibs/libSDL2-2.0.0.dylib"


class InputTests(unittest.IsolatedAsyncioTestCase):
    def test_trigger_range(self):
        self.assertEqual(trigger(-1), 0)
        self.assertEqual(trigger(32767), 1)
        self.assertAlmostEqual(trigger(16384), .5, places=3)

    def test_keyboard_boost_only_in_practice_and_focus_loss_stops_it(self):
        for pads_only in (True, False):
            c = Console(True, pads_only=pads_only)
            confirm_map(c)
            p = c.attach("DualShock 4") if pads_only else c.focus
            p.drive = d = Drive(c.cars[0], c.stop_all)
            d.ready = True
            p.sample(0, 0, monotonic())
            c.choose(p)
            p.sample(1, 0, monotonic())
            inputs = Inputs(c)
            try:
                inputs.event(pg.event.Event(pg.KEYDOWN, key=pg.K_b))
                self.assertEqual(d.target, 1000 if pads_only else 1400)
                inputs.event(pg.event.Event(pg.WINDOWFOCUSLOST))
                self.assertEqual((d.target, d.turbo_until, d.armed), (0, 0, False))
            finally:
                inputs.close()

    async def test_window_connects_disarmed_then_quits_cleanly(self):
        c = Console(True)
        async def close():
            while not c.players[0].drive or not c.players[0].drive.ready:
                await asyncio.sleep(.02)
            self.assertFalse(c.players[0].drive.armed)
            pg.event.post(pg.event.Event(pg.QUIT))
        await asyncio.wait_for(asyncio.gather(window(c), close()), 5)
        self.assertFalse(c.players[0].drive._client.is_connected)

    async def test_live_keyboard_cannot_command_a_vehicle(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        controls = Inputs(Console())
        try:
            c = controls.console
            c.attach("Controller")
            controls.event(pg.event.Event(pg.KEYDOWN, key=pg.K_RETURN))
            self.assertIsNone(c.scanner)
            controls.event(pg.event.Event(pg.WINDOWFOCUSLOST))
            self.assertFalse(controls.active)
            self.assertTrue(c.warning)
            view = Display()
            view.draw(c)
            rect = pg.Rect(100, 50, 640, 400)
            self.assertEqual(view.hit((570, 71), rect), "scan")
            self.assertEqual(view.hit((681, 71), rect), "stop")
            self.assertIsNone(view.hit((2, 2), rect))
        finally:
            controls.close()
            font.cache_clear()
            pg.quit()

    async def test_fixed_calibration_continues_across_focus_changes(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        log = []
        c = Console(True, lambda *row: log.append(row), calibrate=True)
        confirm_map(c)
        controls = Inputs(c)

        def tap(key):
            controls.event(pg.event.Event(pg.KEYDOWN, key=key))

        try:
            tap(pg.K_2)
            tap(pg.K_DOWN)
            tap(pg.K_RETURN)
            p = c.players[1]
            async with asyncio.timeout(3):
                while not p.drive.ready:
                    await asyncio.sleep(.01)
            controls.sample()
            tap(pg.K_c)
            self.assertFalse(p.drive.armed)
            tap(pg.K_RETURN)
            self.assertTrue(p.drive.automatic)
            self.assertEqual(p.drive.target, 300)
            tap(pg.K_2)
            self.assertEqual(len(c.race.marks[2]), 1)
            self.assertEqual(c.race.entries[2].laps, 0)
            Display().draw(c)
            controls.event(pg.event.Event(pg.WINDOWFOCUSLOST))
            tap(pg.K_2)
            tap(pg.K_s)
            for _ in range(10):
                await asyncio.sleep(.05)
                controls.sample()
                c.poll()
            self.assertFalse(controls.active)
            self.assertEqual(len(c.race.marks[2]), 1)
            self.assertFalse(c.warning)
            self.assertEqual(c.race.phase, "Sampling")
            self.assertEqual(p.drive.target, 300)
            self.assertTrue(p.drive.armed)
            controls.event(pg.event.Event(pg.WINDOWFOCUSGAINED))
            self.assertEqual([v for _, k, v in log if k == "focus"], ["background", "foreground"])
            self.assertTrue(p.drive.armed)
            tap(pg.K_SPACE)
            self.assertEqual(p.drive.target, 0)
            self.assertFalse(p.drive.armed)
            controls.event(pg.event.Event(pg.WINDOWFOCUSLOST))
            tap(pg.K_c)
            tap(pg.K_RETURN)
            self.assertEqual(c.race.phase, "Lobby")
            self.assertFalse(p.drive.armed)
            self.assertTrue(any(kind == "trial_end" for tag,kind,value in log))
        finally:
            await c.shutdown()
            controls.close()
            font.cache_clear()
            pg.quit()

    def test_background_calibration_preserves_brake_and_unplug_stops(self):
        for stop in ("brake", "unplugged"):
            with self.subTest(stop=stop):
                c = Console(True, lambda *event: None, calibrate=True)
                confirm_map(c)
                p = c.attach("DualShock 4")
                p.drive = d = Drive(c.cars[0], c.stop_all, c.trace)
                d.ready = True
                controls = Inputs(c)
                pad = Mock()
                pad.get_axis.return_value = 0
                controls.pads[7] = (pad, None, p)
                try:
                    controls.sample()
                    c.command(p, "prepare")
                    c.command(p, "confirm")
                    controls.event(pg.event.Event(pg.WINDOWFOCUSLOST))
                    pad.get_axis.side_effect = lambda axis: 32767 if axis == pg.CONTROLLER_AXIS_TRIGGERRIGHT else 0
                    controls.sample()
                    controls.event(pg.event.Event(pg.CONTROLLERBUTTONDOWN, instance_id=7,
                                                  button=pg.CONTROLLER_BUTTON_A))
                    c.poll()
                    self.assertEqual((d.armed, d.target, p.gas), (True, 300, 0))
                    self.assertFalse(c.race.marks[p.number])
                    if stop == "brake":
                        pad.get_axis.side_effect = None
                        pad.get_axis.return_value = 32767
                    else:
                        pad.attached.return_value = False
                    controls.sample()
                    c.poll()
                    self.assertFalse(d.armed)
                    self.assertEqual(d.target, 0)
                    self.assertIn(stop, c.message)
                finally:
                    controls.close()

    def test_delayed_focus_event_preserves_calibration_watchdog_stop(self):
        events = []
        c = Console(True, lambda *row: events.append(row), calibrate=True)
        confirm_map(c)
        p = c.focus
        p.drive = d = Drive(c.cars[0], c.stop_all, c.trace)
        d.ready = True
        controls = Inputs(c)
        try:
            controls.sample()
            c.command(p, "prepare")
            c.command(p, "confirm")
            self.assertTrue(d.armed)
            d.last_input -= 1
            controls.sample()
            controls.event(pg.event.Event(pg.WINDOWFOCUSLOST))
            controls.event(pg.event.Event(pg.WINDOWFOCUSGAINED))
            self.assertFalse(d.armed)
            self.assertIn("Input stalled", c.message)
            self.assertEqual([v for _, k, v in events if k == "trial_end"], [c.message])
        finally:
            controls.close()

    def test_calibration_scout_still_stops_on_focus_loss(self):
        c = Console(True, lambda *event: None, calibrate=True)
        p = c.focus
        p.drive = d = Drive(c.cars[0], c.stop_all, c.trace)
        d.ready = True
        controls = Inputs(c)
        try:
            controls.sample()
            c.command(p, "map")
            c.command(p, "confirm")
            self.assertEqual(c.mapper.phase, "Scanning")
            self.assertTrue(d.armed)
            controls.event(pg.event.Event(pg.WINDOWFOCUSLOST))
            self.assertFalse(d.armed)
            self.assertEqual(d.target, 0)
            self.assertIn("Window inactive", c.message)
        finally:
            controls.close()

    async def test_mouse_only_settings_review_start_and_cancel(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        log = []
        c = Console(True, lambda *row: log.append(row), calibrate=True)
        confirm_map(c)
        controls, view = Inputs(c), Display()
        # Deliberately offset and scale the TV viewport.
        screen = pg.Rect(75, 50, 640, 400)

        def point(kind, x, y):
            pos = (screen.x + x//2, screen.y + y//2)
            controls.pointer(pg.event.Event(kind, pos=pos, button=1), view, screen)

        def click(action):
            view.draw(c)
            rect = next(rect for rect, name in view.buttons if name == action)
            point(pg.MOUSEBUTTONDOWN, *rect.center)
            point(pg.MOUSEBUTTONUP, *rect.center)

        try:
            r = c.race
            click(("step", "laps", 1))
            click(("step", "speed", -1))
            self.assertEqual((r.laps, r.speed), (6, 299))
            click("defaults")
            self.assertEqual((r.laps, r.speed), (5, 300))
            point(pg.MOUSEBUTTONDOWN, 550, 305)
            point(pg.MOUSEMOTION, 1240, 301)
            point(pg.MOUSEBUTTONUP, 1240, 301)
            self.assertEqual(r.laps, 20)
            click(("slider", "speed"))
            self.assertEqual(r.speed, 250)
            click(("select", 10))
            click("connect")
            async with asyncio.timeout(3):
                while not c.focus.drive.ready:
                    await asyncio.sleep(.01)
            controls.sample()
            click("track")
            click("map")
            self.assertEqual(r.phase, "Scan setup")
            click("back")
            click("use_track")
            click("prepare")
            d = c.focus.drive
            self.assertFalse(d.armed)
            view.draw(c)
            self.assertFalse(view.sliders)
            point(pg.MOUSEBUTTONDOWN, 860, 470)
            point(pg.MOUSEBUTTONUP, 680, 470)
            self.assertFalse(d.armed)
            click("back")
            click(("step", "laps", -1))
            click("prepare")
            controls.sample()
            click("start_run")
            self.assertEqual(r.phase, "Sampling")
            self.assertTrue(d.automatic)
            self.assertEqual(d.target, 250)
            r.set_value("laps", 1)
            c.command(c.focus, "right")
            self.assertEqual((r.laps, r.speed), (19, 250))
            self.assertIn((d.vehicle.tag, "trial", "19 250"), log)
            click("mark")
            self.assertEqual(len(r.marks[1]), 1)
            click("stop")
            self.assertEqual(r.phase, "Lobby")
            self.assertFalse(d.armed)
            self.assertEqual((r.laps, r.speed), (19, 250))
        finally:
            await c.shutdown()
            controls.close()
            font.cache_clear()
            pg.quit()

    async def test_data_collection_settings_and_background_stop(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        c = Console(True, lambda *event: None, calibrate=True)
        confirm_map(c)
        controls, view = Inputs(c), Display()

        def click(action):
            view.draw(c)
            rect = next(r for r, name in view.buttons if name == action)
            for kind in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
                controls.pointer(pg.event.Event(kind, pos=rect.center, button=1), view, view.canvas.get_rect())

        try:
            click(("mode", "Data collection"))
            click(("step", "collect_speed", 1))
            self.assertEqual(c.race.collect_speed, 850)
            rail = view.sliders["collect_speed"]
            for kind in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
                controls.pointer(pg.event.Event(kind, pos=rail.center, button=1), view, view.canvas.get_rect())
            self.assertEqual(c.race.collect_speed, 1150)
            controls.event(pg.event.Event(pg.KEYDOWN, key=pg.K_RIGHT))
            click("connect")
            d = c.focus.drive
            async with asyncio.timeout(3):
                while not d.ready:
                    await asyncio.sleep(.01)
            controls.sample()
            click("prepare")
            self.assertFalse(d.armed)
            click("start_run")
            controls.event(pg.event.Event(pg.WINDOWFOCUSLOST))
            for _ in range(12):
                await asyncio.sleep(.05)
                controls.sample()
                c.poll()
            view.draw(c)
            self.assertEqual((d.collecting, d._client.target), (True, 1200))
            controls.event(pg.event.Event(pg.CONTROLLERBUTTONDOWN, button=pg.CONTROLLER_BUTTON_START))
            self.assertFalse(d.armed)
            async with asyncio.timeout(2):
                while d._client.target:
                    await asyncio.sleep(.01)
            controls.event(pg.event.Event(pg.WINDOWFOCUSGAINED))
            click(("mode", "Fixed speed"))
            self.assertEqual((c.race.mode, c.race.speed, c.race.laps), ("Fixed speed", 300, 5))
        finally:
            await c.shutdown()
            controls.close()
            font.cache_clear()
            pg.quit()

    async def test_progressive_setup_and_profile_after_reopening(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        folder = self.enterContext(TemporaryDirectory())
        c = Console(True, lambda *event: None, calibrate=True, storage=folder)
        confirm_map(c)
        controls, view = Inputs(c), Display()

        def click(action):
            view.draw(c)
            rect = next(r for r, name in view.buttons if name == action)
            for kind in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
                controls.pointer(pg.event.Event(kind, pos=rect.center, button=1), view, view.canvas.get_rect())

        try:
            click(("mode", "Progressive"))
            self.assertTrue(c.race.progressive)
            click(("ceiling", 1500))
            self.assertEqual(c.race.planned_laps, 15)
            controls.event(pg.event.Event(pg.KEYDOWN, key=pg.K_LEFT))
            self.assertEqual((c.race.ceiling, c.race.planned_laps), (1400, 13))
            controls.event(pg.event.Event(pg.KEYDOWN, key=pg.K_LEFT))
            self.assertEqual(c.race.ceiling, 1200)
            click(("select", 5))
            click("connect")
            p = c.focus
            async with asyncio.timeout(2):
                while not p.drive.ready:
                    await asyncio.sleep(.01)
            controls.sample()
            click("prepare")
            self.assertFalse(p.drive.armed)
            click("start_run")
            self.assertTrue(p.drive.testing)
            self.assertEqual(p.drive.target, 800)
            view.draw(c)
            controls.event(pg.event.Event(pg.WINDOWFOCUSLOST))
            controls.sample()
            c.poll()
            self.assertTrue(p.drive.testing)
            self.assertEqual(p.drive.target, 800)
            controls.event(pg.event.Event(pg.CONTROLLERBUTTONDOWN, button=pg.CONTROLLER_BUTTON_START))
            self.assertFalse(p.drive.armed)
            view.draw(c)
            await c.shutdown()
            reopened = Console(True, calibrate=True, storage=folder)
            confirm_map(reopened)
            reopened.command(reopened.focus, "test_mode")
            reopened.focus.cursor = 5
            view.draw(reopened)
            history = reopened.race.profiles.on_track(reopened.cars[5], reopened.mapper.track)
            self.assertEqual(len(history), 1)
            self.assertIn("Test stopped", history[0]["result"])
            self.assertEqual(history[0]["laps"], [])
        finally:
            await c.shutdown()
            controls.close()
            font.cache_clear()
            pg.quit()

    def test_settings_keys_and_controller_bounds(self):
        pg.display.init()
        pg.display.set_mode(SIZE)
        c = Console(True, calibrate=True)
        confirm_map(c)
        controls = Inputs(c)
        try:
            for key in (pg.K_LEFT, pg.K_TAB, pg.K_LEFT):
                controls.event(pg.event.Event(pg.KEYDOWN, key=key))
            self.assertEqual((c.race.laps, c.race.speed), (4, 299))
            c.race.set_value("speed", 0)
            c.race.set_value("laps", 0)
            self.assertEqual((c.race.laps, c.race.speed), (1, 200))
            c.race.set_value("speed", 999)
            c.race.set_value("laps", 999)
            self.assertEqual((c.race.laps, c.race.speed), (20, 300))
            controls.pads[99] = (None, None, c.focus)
            for button in (pg.CONTROLLER_BUTTON_LEFTSHOULDER, pg.CONTROLLER_BUTTON_DPAD_LEFT):
                controls.event(pg.event.Event(pg.CONTROLLERBUTTONDOWN, instance_id=99, button=button))
            self.assertEqual(c.race.speed, 299)
        finally:
            controls.pads.pop(99, None)
            controls.close()
            pg.quit()

    @unittest.skipUnless(LIBRARY.is_file(), "Virtual pad test uses the macOS pygame wheel")
    async def test_four_virtual_controllers_mixed_fleet_and_hot_unplug(self):
        sdl = ctypes.CDLL(str(LIBRARY))
        sdl.SDL_JoystickOpen.restype = ctypes.c_void_p
        pg.display.init()
        pg.display.set_mode((500, 310))
        path = Path(self.enterContext(TemporaryDirectory())) / "drivers.csv"
        trace = self.enterContext(Recorder(path, True))
        c = Console(True, trace, pads_only=True, speed_limit=500)
        confirm_map(c)
        controls = Inputs(c)
        virtual = []

        def pump():
            events = pg.event.get()
            controls.sample()
            for event in events:
                controls.event(event)
            c.poll()

        async def wait_for(condition):
            async with asyncio.timeout(3):
                while True:
                    pump()
                    if condition():
                        break
                    await asyncio.sleep(.012)

        def press(i, button):
            pointer = virtual[i][1]
            for state in (1, 0):
                self.assertEqual(sdl.SDL_JoystickSetVirtualButton(pointer, button, state), 0)
                pump()

        def axis(i, axis_index, value):
            raw = ctypes.c_short(round(value * 65535) - 32768)
            self.assertEqual(sdl.SDL_JoystickSetVirtualAxis(virtual[i][1], axis_index, raw), 0)

        def unplug_last():
            index, pointer = virtual.pop()
            sdl.SDL_JoystickDetachVirtual(index)
            sdl.SDL_JoystickClose(pointer)
            pump()

        def plug_in():
            index = sdl.SDL_JoystickAttachVirtual(1, 6, 21, 1)
            self.assertGreaterEqual(index, 0)
            pointer = ctypes.c_void_p(sdl.SDL_JoystickOpen(index))
            self.assertTrue(pointer.value)
            virtual.append((index, pointer))

        try:
            if pg.joystick.get_count():
                self.skipTest("Disconnect physical controllers for the virtual pad test")
            for _ in range(4):
                plug_in()
            await wait_for(lambda: len(controls.pads) == 4)
            self.assertEqual([p.cursor for p in c.players], [0, 1, 2, 3])
            press(0, pg.CONTROLLER_BUTTON_RIGHTSHOULDER)
            self.assertTrue(c.check_view)
            for i, cursor in enumerate((0, 1, 3, 4)):
                for _ in range(cursor - c.players[i].cursor):
                    press(i, pg.CONTROLLER_BUTTON_DPAD_DOWN)
                self.assertEqual(c.players[i].cursor, cursor)
                press(i, pg.CONTROLLER_BUTTON_A)
                if i in (0, 1):
                    group = c.players[:i+1]
                    await wait_for(lambda: all(p.drive and p.drive.ready for p in group))
                    press(0, pg.CONTROLLER_BUTTON_LEFTSHOULDER)
                    self.assertTrue(c.checking)
                    self.assertTrue(c.stopped)
                    for j in range(len(group)):
                        press(j, pg.CONTROLLER_BUTTON_A)
                        axis(j, pg.CONTROLLER_AXIS_TRIGGERRIGHT, .45)
                    await wait_for(lambda: all(s.joint_reports >= 2 for s in c.check.drivers.values()))
                    press(0, pg.CONTROLLER_BUTTON_START)
                    for j in range(len(group)):
                        axis(j, pg.CONTROLLER_AXIS_TRIGGERRIGHT, 0)
                    await wait_for(lambda: c.stopped)
                    self.assertFalse(c.checking)
                    self.assertGreater(c.check.duration, 0)
            await wait_for(lambda: all(p.drive and p.drive.ready for p in c.players))
            drives = [p.drive for p in c.players]
            clients = [d._client for d in drives]
            self.assertEqual([d.vehicle.name for d in drives], ["Dynamo", "X52", "Freewheel", "X52 Ice"])
            press(0, pg.CONTROLLER_BUTTON_LEFTSHOULDER)
            self.assertTrue(c.checking)
            self.assertTrue(all(not d.armed for d in drives))
            for i in range(4):
                press(i, pg.CONTROLLER_BUTTON_A)
                axis(i, pg.CONTROLLER_AXIS_TRIGGERRIGHT, (.3, .45, .7, 1)[i])
            stats = list(c.check.drivers.values())
            await wait_for(lambda: all(s.joint_reports and s.telemetry.measured for s in stats))
            self.assertEqual([client.target for client in clients], [120, 200, 340, 500])
            press(3, pg.CONTROLLER_BUTTON_X)
            await wait_for(lambda: clients[3].target == 1400)
            self.assertEqual([client.target for client in clients], [120, 200, 340, 1400])
            self.assertEqual([s.boosts for s in stats], [0, 0, 0, 1])
            press(1, pg.CONTROLLER_BUTTON_DPAD_RIGHT)
            await wait_for(lambda: clients[1].lane == 2)
            self.assertEqual([client.lane for client in clients], [1, 2, 1, 1])
            for i in (0, 2, 3):
                press(i, pg.CONTROLLER_BUTTON_DPAD_RIGHT)
            await wait_for(lambda: all(s.lane_matches == 1 for s in stats))
            self.assertEqual(clients[3].target, 1400)
            axis(3, pg.CONTROLLER_AXIS_TRIGGERRIGHT, 0)
            await wait_for(lambda: clients[3].target == 0)
            axis(3, pg.CONTROLLER_AXIS_TRIGGERRIGHT, 1)
            await wait_for(lambda: clients[3].target == 500)
            for _ in range(2):
                for i in (2, 0, 1, 3):
                    axis(i, pg.CONTROLLER_AXIS_TRIGGERLEFT, 1)
                    await wait_for(lambda: clients[i].target == 0)
                    expected = [120, 200, 340, 500]
                    expected[i] = 0
                    self.assertEqual([client.target for client in clients], expected)
                    axis(i, pg.CONTROLLER_AXIS_TRIGGERLEFT, 0)
                    await wait_for(lambda: clients[i].target > 0)
            await wait_for(lambda: all(s.telemetry.measured for s in stats))
            for i in range(4):
                press(i, pg.CONTROLLER_BUTTON_DPAD_LEFT)
            await wait_for(lambda: all(s.lane_matches == 2 for s in stats))
            self.assertEqual([client.lane for client in clients], [1, 1, 1, 1])
            press(0, pg.CONTROLLER_BUTTON_X)
            await wait_for(lambda: clients[0].target == 350)
            self.assertEqual([client.target for client in clients], [350, 200, 340, 500])
            unplug_last()
            self.assertEqual(len(controls.pads), 3)
            self.assertFalse(c.players[3].pad)
            plug_in()
            pump()  # Slot four is still waiting for disconnect to finish.
            await wait_for(lambda: all(client.target == 0 for client in clients))
            self.assertTrue(all(not d.armed for d in drives))
            self.assertFalse(any(d.turbo_until for d in drives))
            await wait_for(lambda: c.players[3].pad)
            self.assertIsNone(c.players[3].drive)
            self.assertEqual(len(controls.pads), 4)
            self.assertFalse(c.checking)
            self.assertIn("unplugged", c.check.reason)
            for s in stats:
                self.assertEqual((s.brakes, s.lane_presses, s.lanes), (2, 2, 2))
            report = summarize(path)
            for check, drivers in enumerate((1, 2, 4), 1):
                self.assertIn(f"Check {check} · {drivers} driver", report)
                self.assertIn(f"reporting {drivers}/{drivers}", report)
            self.assertEqual(report.count("2 brake writes"), 4)
            self.assertEqual(report.count("2 target lanes observed"), 4)
            self.assertIn("Player 4 unplugged", report)
            self.assertIn("final stop writes 4/4", report)
        finally:
            await c.shutdown()
            while virtual:
                unplug_last()
            controls.close()
            pg.quit()
