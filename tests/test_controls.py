"""Exercise real SDL mappings with in-process virtual gamepads. No BLE clients."""
import asyncio
import ctypes
import os
from pathlib import Path
import unittest

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"  # the dummy display has no focus
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import pygame as pg

from overdrive.__main__ import window
from overdrive.console import Console
from overdrive.inputs import Inputs, trigger
from overdrive.display import Display, SIZE, font

LIBRARY = Path(pg.__file__).parent / ".dylibs/libSDL2-2.0.0.dylib"


class InputTests(unittest.IsolatedAsyncioTestCase):
    def test_trigger_range(self):
        self.assertEqual(trigger(-1), 0)
        self.assertEqual(trigger(32767), 1)
        self.assertAlmostEqual(trigger(16384), .5, places=3)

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

    async def test_calibration_keys_start_mark_and_stop_on_focus_loss(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        log = []
        c = Console(True, lambda *row: log.append(row), calibrate=True)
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
            self.assertEqual(p.drive.target, 0)
            tap(pg.K_c)
            tap(pg.K_RETURN)
            self.assertFalse(p.drive.armed)
            self.assertTrue(any(kind == "trial_end" for tag,kind,value in log))
        finally:
            await c.shutdown()
            controls.close()
            font.cache_clear()
            pg.quit()

    @unittest.skipUnless(LIBRARY.is_file(), "Virtual pad test uses the macOS pygame wheel")
    async def test_four_virtual_controllers_mixed_fleet_and_hot_unplug(self):
        sdl = ctypes.CDLL(str(LIBRARY))
        sdl.SDL_JoystickOpen.restype = ctypes.c_void_p
        pg.display.init()
        pg.display.set_mode((500, 310))
        c = Console(True, pads_only=True)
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

        try:
            if pg.joystick.get_count():
                self.skipTest("Disconnect physical controllers for the virtual pad test")
            for _ in range(4):
                index = sdl.SDL_JoystickAttachVirtual(1, 6, 21, 1)
                self.assertGreaterEqual(index, 0)
                pointer = ctypes.c_void_p(sdl.SDL_JoystickOpen(index))
                self.assertTrue(pointer.value)
                virtual.append((index, pointer))
            await wait_for(lambda: len(controls.pads) == 4)
            for i, cursor in enumerate((0, 1, 3, 4)):
                for _ in range(cursor):
                    press(i, pg.CONTROLLER_BUTTON_DPAD_DOWN)
                press(i, pg.CONTROLLER_BUTTON_A)
            await wait_for(lambda: all(p.drive and p.drive.ready for p in c.players))
            drives = [p.drive for p in c.players]
            clients = [d._client for d in drives]
            self.assertEqual([d.vehicle.name for d in drives], ["Dynamo", "X52", "Freewheel", "X52 Ice"])
            for i in range(4):
                press(i, pg.CONTROLLER_BUTTON_A)
                axis(i, pg.CONTROLLER_AXIS_TRIGGERRIGHT, (.3, .45, .7, 1)[i])
            await wait_for(lambda: all(d.telemetry.measured for d in drives))
            self.assertEqual([client.target for client in clients], [120, 200, 340, 500])
            press(1, pg.CONTROLLER_BUTTON_DPAD_RIGHT)
            await wait_for(lambda: clients[1].lane == 2)
            self.assertEqual([client.lane for client in clients], [1, 2, 1, 1])
            axis(2, pg.CONTROLLER_AXIS_TRIGGERLEFT, 1)
            await wait_for(lambda: clients[2].target == 0)
            self.assertEqual([client.target for client in clients], [120, 200, 0, 500])
            unplug_last()
            await wait_for(lambda: all(client.target == 0 for client in clients))
            self.assertTrue(all(not d.armed for d in drives))
            self.assertFalse(c.players[3].pad)
            self.assertEqual(len(controls.pads), 3)
        finally:
            await c.shutdown()
            while virtual:
                unplug_last()
            controls.close()
            pg.quit()
