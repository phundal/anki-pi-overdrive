"""One Trackside window with SDL input and simulated vehicles only."""
import asyncio
from contextlib import chdir, redirect_stdout
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame as pg

from overdrive.__main__ import window
from overdrive.console import Console
from overdrive.display import Display, RED, SIZE, SUB, TEXT, face_button, font, prompt
from overdrive.drive import Drive
from overdrive.inputs import Inputs
from overdrive.menu import Menu
from overdrive.reports import Reports
from overdrive.session import Recorder
from overdrive.saved_track import TrackStore
from tests import confirm_map
from tests.test_mapping import make_map


class MenuTests(unittest.TestCase):
    def setUp(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        self.menu = Menu()
        self.view = Display()

    def tearDown(self):
        font.cache_clear()
        pg.quit()

    def test_two_driver_lobby_and_start_lights(self):
        c = Console(race=True, quick=True)
        confirm_map(c)
        for _ in range(2):
            c.attach("DualShock 4")
        self.view.draw(c)
        self.assertNotIn("lineup", [a for _, a in self.view.buttons])
        c.command(c.focus, "lineup")
        self.assertEqual(c.race.method, "Two-player formation")
        for elapsed, colors in ((0, (RED, SUB, SUB)), (1.49, (RED, SUB, SUB)),
                                (1.5, (SUB, "#ffdf49", SUB)), (2.99, (SUB, "#ffdf49", SUB)),
                                (3, (SUB, SUB, "#46ef88"))):
            c.race.change("Countdown" if elapsed < 3 else "Racing", "")
            c.race.since = 10 if elapsed < 3 else 13
            with patch("overdrive.display.monotonic", return_value=10+elapsed):
                self.view.draw(c)
            actual = [self.view.canvas.get_at((x, 321)) for x in (642, 720, 798)]
            self.assertEqual(actual, [pg.Color(color) for color in colors])

    def test_controller_symbols_in_home_garage_race_and_reports(self):
        with patch("overdrive.display.face_button", wraps=face_button) as draw:
            self.menu.draw(self.view, 1)
            self.assertEqual([call.args[0] for call in draw.call_args_list], ["Square", "Cross", "Circle"])
            c = Console(race=True)
            confirm_map(c)
            c.attach("DualShock 4")
            draw.reset_mock()
            self.view.draw(c)
            self.assertEqual({call.args[0] for call in draw.call_args_list},
                             {"Triangle", "Cross", "Circle", "Square"})
            with TemporaryDirectory() as root:
                with Recorder(Path(root)/"drive-1.csv", False) as trace:
                    trace("", "warning", "Press Square to scan.")
                draw.reset_mock()
                Reports(False, Path(root)).draw(self.view)
                self.assertEqual([call.args[0] for call in draw.call_args_list],
                                 ["Square", "Cross", "Circle"])

    def test_inline_icons_are_distinct_and_never_clipped_or_substituted_in_words(self):
        buttons = ("Cross", "Circle", "Square", "Triangle")
        icons = [face_button(name, 28) for name in buttons]
        self.assertEqual(len({pg.image.tobytes(icon, "RGBA") for icon in icons}), 4)
        for icon in icons:
            self.assertEqual(icon.get_at((0, 0)).a, 0)
            # Smooth scaling rounds alpha slightly differently by platform.
            self.assertGreaterEqual(icon.get_at((14, 14)).a, 250)
        canvas = self.view.canvas
        with patch("overdrive.display.face_button", wraps=face_button) as draw:
            label = "Enter to confirm. Crossing evidence."
            self.assertEqual(prompt(canvas, label, 0, 5, 18, TEXT), font(18, "body").size(label)[0])
            self.assertLessEqual(prompt(canvas, "Triangle to scan", 0, 5, 18, TEXT, limit=25), 25)
            draw.assert_not_called()
            self.assertEqual(prompt(canvas, "Cross", 0, 5, 18, TEXT, limit=28), 28)
            draw.assert_called_once_with("Cross", 28)

    def test_scaled_mouse_setup_and_return(self):
        viewport = pg.Rect(70, 100, 640, 400)

        def click(action):
            self.menu.draw(self.view, 1)
            rect = next(r for r, a in self.view.buttons if a == action)
            pos = viewport.x + rect.centerx//2, viewport.y + rect.centery//2
            return self.menu.event(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=pos, button=1), self.view, viewport)

        click(("source", 1))
        click(("pads", 1))
        self.assertEqual(self.menu.speed_limit, 1000)
        for speed in (500, 650, 800, 1000):
            click(("limit", speed))
            self.assertEqual(self.menu.speed_limit, speed)
        self.assertEqual(self.menu.turbo_seconds, 3)
        for seconds in (0, 1, 2, 3, 4, 5):
            click(("turbo", seconds))
            self.assertEqual(self.menu.turbo_seconds, seconds)
        for _ in range(4):
            click(("laps", -1))
        self.menu.draw(self.view, 1)
        self.assertNotIn(("laps", -1), [a for _, a in self.view.buttons])
        self.assertEqual((self.menu.laps, self.menu.demo, self.menu.pads_only), (1, True, True))
        self.assertEqual(click("open"), "open")
        click(("mode", "calibrate"))
        self.assertNotIn("limit", self.menu.fields)
        self.assertNotIn("turbo", self.menu.fields)
        self.assertEqual(self.menu.speed, 300)
        self.assertEqual((self.menu.mode, self.menu.cal_laps), ("calibrate", 5))
        self.assertEqual(click("open"), "open")
        with TemporaryDirectory() as root, chdir(root):
            click(("mode", "reports"))
            click("open")
            self.assertEqual(self.menu.reports.files, [])
            click("back")
            self.assertIsNone(self.menu.reports)
            self.assertFalse(Path("logs").exists())

    def test_controller_setup_and_keyboard_back(self):
        def press(button):
            event = pg.event.Event(pg.CONTROLLERBUTTONDOWN, button=button, instance_id=12)
            return self.menu.event(event, self.view, self.view.canvas.get_rect())

        press(pg.CONTROLLER_BUTTON_DPAD_DOWN)
        press(pg.CONTROLLER_BUTTON_A)
        press(pg.CONTROLLER_BUTTON_DPAD_RIGHT)
        press(pg.CONTROLLER_BUTTON_DPAD_DOWN)
        press(pg.CONTROLLER_BUTTON_DPAD_RIGHT)
        self.assertEqual((self.menu.mode, self.menu.demo, self.menu.pads_only), ("drive", True, True))
        press(pg.CONTROLLER_BUTTON_DPAD_DOWN)
        for _ in range(2):
            press(pg.CONTROLLER_BUTTON_DPAD_RIGHT)
            self.assertEqual(self.menu.speed_limit, 1000)
        for _ in range(3):
            press(pg.CONTROLLER_BUTTON_DPAD_LEFT)
        self.assertEqual(self.menu.speed_limit, 500)
        press(pg.CONTROLLER_BUTTON_DPAD_DOWN)
        for _ in range(3):
            press(pg.CONTROLLER_BUTTON_DPAD_LEFT)
        self.assertEqual(self.menu.turbo_seconds, 0)
        for _ in range(6):
            press(pg.CONTROLLER_BUTTON_DPAD_RIGHT)
        self.assertEqual(self.menu.turbo_seconds, 5)
        press(pg.CONTROLLER_BUTTON_B)
        self.assertEqual(self.menu.focus, "modes")
        for _ in range(5):
            press(pg.CONTROLLER_BUTTON_A)
        self.assertEqual(press(pg.CONTROLLER_BUTTON_A), "open")
        self.assertEqual(self.menu.event(pg.event.Event(pg.KEYDOWN, key=pg.K_ESCAPE),
                                         self.view, self.view.canvas.get_rect()), "quit")

    def test_race_start_selector_in_setup_and_lobby(self):
        self.menu.draw(self.view, 0)
        target = next(r for r,a in self.view.buttons if a == ("lineup", 1))
        viewport = self.view.canvas.get_rect()
        self.menu.event(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=target.center),
                        self.view, viewport)
        self.assertFalse(self.menu.quick)
        c = Console(True, race=True, quick=self.menu.quick)
        confirm_map(c)
        controls = Inputs(c)
        try:
            self.view.draw(c)
            switch = next(r for r,a in self.view.buttons if a == "lineup")
            controls.pointer(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=switch.center),
                             self.view, viewport)
            self.assertTrue(c.race.quick)
            controls.event(pg.event.Event(pg.KEYDOWN, key=pg.K_l))
            self.assertFalse(c.race.quick)
            self.assertEqual(c.race.track, make_map())
        finally:
            controls.close()

    def test_bumper_buttons_adjust_only_the_selected_car(self):
        c = Console(True, race=True, quick=True)
        confirm_map(c)
        p = c.focus
        p.drive = Drive(c.cars[0], c.stop_all)
        p.drive.ready = True
        controls = Inputs(c)
        try:
            self.view.draw(c)
            button = next(r for r, action in self.view.buttons if action == "earlier")
            controls.pointer(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=button.center),
                             self.view, self.view.canvas.get_rect())
            self.assertEqual(c.race.bumper(p), 50)
            controls.event(pg.event.Event(pg.KEYDOWN, key=pg.K_RIGHT))
            self.assertEqual(c.race.bumper(p), 45)
            self.assertFalse(p.drive.armed or p.drive.target or p.drive.request)
        finally:
            controls.close()

    def test_controller_stays_open_across_modes(self):
        controls = Inputs(None)
        pad = Mock()
        pad.name = "DualShock 4"
        controls.pads[42] = (pad, None, None)
        try:
            first = Console(True)
            controls.bind(first)
            self.assertIs(controls.pads[42][2], first.players[1])
            controls.bind(None)
            self.assertIsNone(controls.pads[42][2])
            second = Console(True, calibrate=True)
            controls.bind(second)
            self.assertIs(controls.pads[42][2], second.players[0])
            pad.quit.assert_not_called()
            controls.bind(None)
            controls.remove(42)
            pad.quit.assert_called_once()
        finally:
            controls.close()

    def test_reports_prefer_latest_attempt_and_keep_other_logs_browsable(self):
        with TemporaryDirectory() as root:
            directory = Path(root)
            with Recorder(directory/"drive-1.csv", False) as log:
                log("abc", "claim", "P1 Big Bang")
                for i in range(23):
                    log("", "warning", f"Warning {i}")
            with Recorder(directory/"drive-2.csv", False):
                pass
            (directory/"drive-3.csv").write_text("bad log")
            with Recorder(directory/"demo-1.csv", True) as log:
                log("demo", "claim", "P2 Dynamo")
            page = Reports(False, directory)
            self.assertEqual(page.index, 2)
            self.assertIn("Big Bang", " ".join(page.lines))
            page.action("down")
            self.assertGreater(page.offset, 0)
            page.draw(self.view)
            page.action("right")
            self.assertEqual(page.offset, 0)
            self.assertIn("0 vehicles", page.lines[0])
            page.action("right")
            self.assertIn("Could not read", page.lines[0])
            page.action("left")
            self.assertEqual(page.index, 1)
            self.assertIn("Dynamo", " ".join(Reports(True, directory).lines))


class WindowTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_modes_in_one_window(self):
        menu = Menu()
        sessions = []

        def create_console(*args, **kwargs):
            sessions.append(Console(*args, **kwargs))
            return sessions[-1]

        async def until(condition):
            async with asyncio.timeout(4):
                while not condition():
                    await asyncio.sleep(.01)

        def keys(*buttons):
            for key in buttons:
                pg.event.post(pg.event.Event(pg.KEYDOWN, key=key))

        async def navigate():
            await until(lambda: pg.display.get_init() and pg.display.get_caption()[0].endswith("Home"))
            self.assertFalse(sessions)
            self.assertFalse(Path("logs").exists())
            screen = pg.display.get_surface()
            TrackStore(".trackside", True).save(make_map())
            keys(pg.K_DOWN, pg.K_DOWN, pg.K_RETURN, pg.K_RIGHT, pg.K_RETURN, pg.K_RETURN)
            await until(lambda: sessions)
            c = sessions[0]
            self.assertTrue(c.calibrate and c.demo)
            self.assertIsNone(c.focus.drive)
            self.assertEqual(c.track_step, "review")
            keys(pg.K_RETURN, pg.K_LEFT, pg.K_RETURN)
            await until(lambda: c.focus.drive and c.focus.drive.ready)
            driver = c.focus.drive
            self.assertFalse(driver.armed)
            keys(pg.K_c, pg.K_RETURN)
            await until(lambda: driver._client.target > 0)
            pg.event.post(pg.event.Event(pg.CONTROLLERBUTTONDOWN,
                                         button=pg.CONTROLLER_BUTTON_BACK, instance_id=9))
            await until(lambda: pg.display.get_caption()[0].endswith("Home"))
            self.assertEqual(driver._client.target, 0)
            self.assertFalse(driver._client.is_connected)
            self.assertFalse(driver.armed)
            self.assertEqual((menu.cal_laps, menu.laps), (4, 5))
            result = next(Path("logs").glob("demo-*-analysis/attempts.csv"))
            self.assertIn("Session closed by operator", result.read_text())
            keys(pg.K_DOWN, pg.K_RETURN, pg.K_RETURN, pg.K_RETURN)
            await until(lambda: menu.reports)
            self.assertIn("Dynamo", " ".join(menu.reports.lines))
            keys(pg.K_ESCAPE, pg.K_DOWN, pg.K_RETURN, pg.K_LEFT, pg.K_RETURN, pg.K_LEFT,
                 pg.K_RETURN, pg.K_RETURN, pg.K_RIGHT, pg.K_RETURN, pg.K_RIGHT, pg.K_RETURN, pg.K_RETURN)
            await until(lambda: len(sessions) == 2)
            race = sessions[1]
            self.assertFalse(race.demo)
            self.assertEqual(race.track_step, "scout")
            self.assertEqual(race.race.laps, 4)
            self.assertEqual(race.speed_limit, 1000)
            self.assertEqual(race.turbo_seconds, 4)
            self.assertTrue(race.race.quick)
            self.assertIsNone(race.scanner)
            self.assertFalse(any(p.drive for p in race.players))
            self.assertIs(pg.display.get_surface(), screen)
            keys(pg.K_ESCAPE)
            await until(lambda: pg.display.get_caption()[0].endswith("Home"))
            keys(pg.K_DOWN, pg.K_RETURN, pg.K_RIGHT, pg.K_RETURN, pg.K_RETURN, pg.K_RETURN, pg.K_RETURN, pg.K_RETURN)
            await until(lambda: len(sessions) == 3 and sessions[2].players[0].drive.ready)
            free = sessions[2]
            self.assertIsNone(free.race)
            self.assertTrue(free.demo)
            self.assertEqual(free.track_step, "review")
            keys(pg.K_RETURN)
            await until(lambda: free.track_step is None)
            self.assertEqual(free.players[0].drive.speed_limit, 1000)
            self.assertEqual(free.players[0].drive.turbo_seconds, 4)
            self.assertFalse(free.players[0].drive.armed)
            viewport = pg.Rect((0, 0), SIZE).fit(screen.get_rect())
            pos = viewport.x + 679*viewport.width//1280, viewport.y + 41*viewport.height//800
            pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=pos))
            await until(lambda: pg.display.get_caption()[0].endswith("Home"))
            self.assertFalse(free.players[0].drive._client.is_connected)
            self.assertIn("Full throttle target 1000 mm/s", Reports(True).lines)
            self.assertIn("Turbo target up to 1400 mm/s for 4s", Reports(True).lines)
            self.assertIn("Turbo cooldown 5s", Reports(True).lines)
            pg.event.post(pg.event.Event(pg.QUIT))

        with (TemporaryDirectory() as root, chdir(root), redirect_stdout(io.StringIO()),
              patch("overdrive.menu.Menu", return_value=menu),
              patch("overdrive.__main__.Console", side_effect=create_console),
              patch("overdrive.discovery.scan") as scan):
            app = asyncio.create_task(window())
            try:
                await navigate()
                self.assertEqual(await asyncio.wait_for(app, 3), 0)
                scan.assert_not_called()
                self.assertEqual(len(list(Path("logs").glob("demo-*.csv"))), 2)
                self.assertEqual(len(list(Path("logs").glob("drive-*.csv"))), 1)
            finally:
                if not app.done():
                    pg.event.post(pg.event.Event(pg.QUIT))
                    await app
