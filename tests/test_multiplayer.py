"""Controller identity, shared menu ownership and independent garage choices."""
import asyncio
import os
from time import monotonic
import unittest
from unittest.mock import Mock, call, patch

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import pygame as pg

from overdrive.console import Console
from overdrive.display import COLORS, Display, SIZE, font
from overdrive.inputs import Inputs, LIGHT_BARS, light_bar
from overdrive.menu import Menu
from tests import confirm_map


class MultiplayerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        pg.display.init()
        pg.display.set_mode(SIZE)
        pg.font.init()
        self.addCleanup(pg.quit)
        self.addCleanup(font.cache_clear)
        self.view = Display()
        self.inputs = Inputs(None)
        self.addCleanup(self.inputs.close)
        self.led = self.enterContext(patch("overdrive.inputs.light_bar", return_value=False))
        self.pads = [Mock(), Mock()]
        for pad, instance in zip(self.pads, (73, 18)):
            pad.name = "DualShock 4"
            pad.as_joystick.return_value.get_instance_id.return_value = instance
            pad.get_axis.return_value = 0
        with (patch("overdrive.inputs.controller.is_controller", return_value=True),
              patch("overdrive.inputs.controller.Controller", side_effect=self.pads)):
            self.inputs.add(0)
            self.inputs.add(1)

    def session(self, *, race=True):
        self.c = Console(True, race=race, pads_only=True)
        self.addAsyncCleanup(self.c.shutdown)
        confirm_map(self.c)
        self.inputs.bind(self.c)
        self.inputs.sample()
        self.a, self.b = self.c.players[:2]

    def press(self, number, button, menu=None):
        event = pg.event.Event(pg.CONTROLLERBUTTONDOWN, instance_id=(73, 18)[number-1], button=button)
        consumed = self.inputs.event(event)
        if not consumed and menu:
            menu.event(event, self.view, self.view.canvas.get_rect())
        return consumed

    def test_home_and_track_controls_follow_menu_pad_only(self):
        menu = Menu()
        self.assertTrue(self.press(2, pg.CONTROLLER_BUTTON_DPAD_DOWN, menu))
        self.assertEqual(menu.mode, "race")
        self.press(1, pg.CONTROLLER_BUTTON_DPAD_DOWN, menu)
        self.assertEqual(menu.mode, "drive")
        self.session()
        self.c.review_track()
        self.assertTrue(self.press(2, pg.CONTROLLER_BUTTON_A))
        self.assertEqual(self.c.track_step, "review")
        self.press(1, pg.CONTROLLER_BUTTON_A)
        self.assertIsNone(self.c.track_step)
        for button in (pg.CONTROLLER_BUTTON_Y, pg.CONTROLLER_BUTTON_X, pg.CONTROLLER_BUTTON_BACK):
            self.assertTrue(self.press(2, button))
        self.assertIsNone(self.c.scanner)
        self.assertIsNone(self.c.track_step)
        self.assertIsNone(self.b.drive)
        self.assertGreater(self.b.menu_hint_until, monotonic())
        self.assertFalse(self.press(1, pg.CONTROLLER_BUTTON_BACK))

    def test_identify_with_no_led_is_local_and_never_selects(self):
        self.session()
        self.led.assert_has_calls([call(73, 1), call(18, 2)] * 2)
        self.assertTrue(self.press(2, pg.CONTROLLER_BUTTON_LEFTSTICK))
        self.pads[1].rumble.assert_called_once()
        self.pads[0].rumble.assert_not_called()
        self.assertGreater(self.b.identify_until, monotonic())
        self.assertEqual(self.a.identify_until, 0)
        self.assertIs(self.c.focus, self.a)
        self.assertFalse(any(p.drive for p in self.c.players))
        surface = self.view.draw(self.c)
        self.assertEqual(surface.get_at((840, 586)), pg.Color(COLORS[1]))
        self.assertEqual(surface.get_at((416, 586)), pg.Color("#161c25"))
        self.assertEqual(surface.get_at((45, 185)), pg.Color(COLORS[0]))
        self.assertEqual(surface.get_at((45, 228)), pg.Color(COLORS[1]))

    def test_disconnect_promotes_remaining_pad_without_renumbering(self):
        self.session()
        self.inputs.remove(73)
        self.assertIs(self.c.host, self.b)
        self.assertIs(self.c.focus, self.b)
        self.assertFalse(self.press(2, pg.CONTROLLER_BUTTON_BACK))
        self.inputs.bind(None)
        menu = Menu()
        self.press(2, pg.CONTROLLER_BUTTON_DPAD_DOWN, menu)
        self.assertEqual(menu.mode, "drive")
        self.session(race=False)
        self.assertIs(self.inputs.pads[18][2], self.b)
        self.led.assert_called_with(18, 2)

    async def test_shared_row_distinct_claims_and_ready_state(self):
        self.session()
        self.assertEqual((self.a.cursor, self.b.cursor), (0, 1))
        self.press(2, pg.CONTROLLER_BUTTON_DPAD_UP)
        self.assertEqual((self.a.cursor, self.b.cursor), (0, 0))
        row = self.view.draw(self.c)
        self.assertEqual(row.get_at((45, 178)), pg.Color(COLORS[0]))
        self.assertEqual(row.get_at((45, 191)), pg.Color(COLORS[1]))
        self.press(1, pg.CONTROLLER_BUTTON_A)
        self.press(2, pg.CONTROLLER_BUTTON_A)
        self.assertIsNone(self.b.drive)
        self.assertIs(self.c.owner(self.c.cars[0]), self.a)
        self.press(2, pg.CONTROLLER_BUTTON_DPAD_DOWN)
        self.press(2, pg.CONTROLLER_BUTTON_A)
        self.assertIs(self.c.focus, self.a)
        self.assertIs(self.c.owner(self.c.cars[1]), self.b)
        async with asyncio.timeout(3):
            while not (self.a.drive.ready and self.b.drive.ready):
                await asyncio.sleep(.01)
        self.inputs.sample()
        self.press(1, pg.CONTROLLER_BUTTON_A)
        self.press(2, pg.CONTROLLER_BUTTON_B)
        self.assertTrue(self.b.drive.closing)
        self.assertFalse(self.a.drive.closing)
        await asyncio.wait_for(self.b.task, 2)
        self.c.poll()
        self.assertIsNone(self.b.drive)
        self.assertEqual(list(self.c.race.entries), [1])
        self.assertTrue(self.c.stopped)

    async def test_rescan_keeps_selections_by_vehicle_even_after_reordering(self):
        self.session()
        self.press(2, pg.CONTROLLER_BUTTON_DPAD_DOWN)
        original = self.c.cars
        with patch("overdrive.console.simulator.fleet", return_value=original[::-1]):
            self.press(1, pg.CONTROLLER_BUTTON_Y)
            await self.c.scanner
        self.assertEqual([self.c.cars[p.cursor] for p in (self.a, self.b)], [original[0], original[2]])
        self.c.cars = []
        self.press(1, pg.CONTROLLER_BUTTON_Y)
        await self.c.scanner
        self.assertEqual((self.a.cursor, self.b.cursor), (0, 1))

    async def test_both_pads_drive_but_only_host_can_switch_panels(self):
        self.session(race=False)
        self.press(2, pg.CONTROLLER_BUTTON_RIGHTSHOULDER)
        self.assertFalse(self.c.check_view)
        for i in (1, 2):
            self.press(i, pg.CONTROLLER_BUTTON_A)
        async with asyncio.timeout(3):
            while not (self.a.drive.ready and self.b.drive.ready):
                await asyncio.sleep(.01)
        self.inputs.sample()
        for i in (1, 2):
            self.press(i, pg.CONTROLLER_BUTTON_A)
        self.pads[1].get_axis.side_effect = lambda axis: 32767 if axis == pg.CONTROLLER_AXIS_TRIGGERRIGHT else 0
        self.inputs.sample()
        self.press(2, pg.CONTROLLER_BUTTON_X)
        self.assertEqual((self.a.drive.target, self.b.drive.target), (0, 1400))
        self.assertIs(self.c.focus, self.a)
        self.view.draw(self.c)
        self.press(2, pg.CONTROLLER_BUTTON_START)
        self.assertFalse(self.a.drive.armed or self.b.drive.armed)


class LightBarTests(unittest.TestCase):
    def test_only_updates_matching_sdl_instance_if_supported(self):
        lookup, supported, write = Mock(return_value=501), Mock(return_value=1), Mock(return_value=0)
        with patch("overdrive.inputs._led_api", return_value=(lookup, supported, write)):
            self.assertTrue(light_bar(18, 2))
            lookup.assert_called_once_with(18)
            write.assert_called_once_with(501, *LIGHT_BARS[1])
            supported.return_value = 0
            self.assertFalse(light_bar(18, 2))
            lookup.return_value = None
            self.assertFalse(light_bar(73, 1))
            self.assertEqual(write.call_count, 1)
        with patch("overdrive.inputs._led_api", return_value=None):
            self.assertFalse(light_bar(18, 2))
