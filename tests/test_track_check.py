"""Shared disarmed track check. Feed actual protocol frames without radio access."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame as pg

from overdrive.console import Console
from overdrive.display import Display, SIZE, font
from overdrive.drive import Drive
from overdrive.inputs import Inputs
from overdrive.saved_track import TrackStore
from overdrive.simulator import fleet
from tests.test_mapping import EIGHT, SIX, make_map
from tests.test_race import boundary, code


MODES = ({}, {"race": True}, {"calibrate": True})


class TrackCheckTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.
        for module in ("drive", "race", "calibration"):
            self.enterContext(patch(f"overdrive.{module}.monotonic", lambda: self.now))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = TrackStore(self.root, False)
        self.events = []

    def open(self, options):
        c = Console(storage=self.root, trace=lambda *row: self.events.append(row), **options)
        p = c.focus if c.calibrate else c.attach("Pad")
        p.drive = d = Drive(fleet()[0], c.stop_all, c.trace)
        d.ready = True
        d.on_position = lambda t: c.mapper.position(p, t)
        d.on_transition = lambda t: c.mapper.transition(p, t)
        p.sample(0, 0, self.now)
        return c, p

    def feed(self, c, p, pieces):
        for piece in pieces:
            self.now += .2
            p.sample(0, 0, self.now)
            p.drive._notification(None, code(piece) + boundary(piece))
            c.poll()

    def test_no_mode_can_skip_scan_or_count_it_as_a_lap(self):
        for options in MODES:
            with self.subTest(options=options):
                c, p = self.open(options)
                self.assertEqual(c.track_step, "scout")
                c.command(p, "prepare")
                c.command(p, "confirm")
                self.assertEqual(c.mapper.phase, "Lobby")
                self.assertFalse(p.drive.armed)
                c.command(p, "map")
                self.assertFalse(p.drive.armed)
                self.assertEqual(c.mapper.phase, "Scan setup")
                c.command(p, "confirm")
                self.assertEqual(p.drive.target, 300)
                self.feed(c, p, SIX)
                self.assertEqual(c.mapper.track, make_map())
                self.assertEqual(c.track_step, "review")
                self.assertTrue(c.new_scan)
                self.assertFalse(p.drive.target or p.drive.armed)
                self.assertFalse(c.mapper.entries)
                c.command(p, "confirm")
                self.assertEqual(c.track_step, "review", "wait for the stop command")
                p.drive.need_stop = False
                c.poll()
                self.assertIsNone(self.store.load())
                c.command(p, "confirm")
                self.assertIsNone(c.track_step)
                self.assertFalse(p.drive.armed)
                c.poll()
                for mode in MODES:
                    reopened = Console(storage=self.root, **mode)
                    self.assertEqual(reopened.mapper.track, make_map())
                    self.assertEqual(reopened.track_step, "review")
                    self.assertFalse(reopened.new_scan)
                    self.assertEqual(Console(True, storage=self.root, **mode).track_step, "scout")
                self.store.path.unlink()
        self.assertFalse(any(kind in ("lap", "detected", "trial") for _, kind, _ in self.events))

    def test_existing_map_needs_only_confirmation_and_never_starts_motion(self):
        self.store.save(make_map())
        for options in MODES:
            with self.subTest(options=options):
                c, p = self.open(options)
                c.command(p, "prepare")
                self.assertEqual(c.mapper.phase, "Lobby")
                c.command(p, "confirm")
                self.assertIsNone(c.track_step)
                self.assertFalse(p.drive.armed)
                if c.calibrate:
                    c.command(p, "prepare")
                    self.assertEqual(c.mapper.phase, "Test setup")
                else:
                    c.command(p, "confirm")
                    self.assertTrue(p.drive.armed)
                    c.command(p, "track")
                    self.assertIsNone(c.track_step)
        self.assertFalse(any(event == "phase" and value == "Scanning" for _, event, value in self.events))

    def test_cancel_failed_and_unapproved_rescans_preserve_accepted_map(self):
        self.store.save(make_map())
        for options in MODES:
            with self.subTest(options=options):
                c, p = self.open(options)
                c.command(p, "map")
                c.command(p, "back")
                self.assertEqual(c.track_step, "review")
                c.command(p, "map")
                c.command(p, "confirm")
                self.feed(c, p, [33, 17, 40])
                p.drive._notification(None, code(34) + boundary(34))
                self.assertTrue(c.warning)
                self.assertFalse(p.drive.armed)
                self.assertEqual(c.mapper.track, make_map())
                p.drive.need_stop = False
                p.sample(0, 0, self.now)
                c.command(p, "map")
                c.command(p, "confirm")
                self.feed(c, p, EIGHT)
                p.drive.need_stop = False
                c.poll()
                self.assertEqual(c.mapper.track, make_map(EIGHT))
                self.assertEqual(self.store.load(), make_map())
                self.assertEqual(Console(storage=self.root, **options).mapper.track, make_map())

    def test_unreadable_map_requires_scan_in_free_drive(self):
        self.store.path.write_text("truncated")
        c, p = self.open({})
        self.assertIsNone(c.mapper.track)
        self.assertEqual(c.track_step, "scout")
        c.command(p, "confirm")
        self.assertFalse(p.drive.armed)

    def test_scaled_mouse_buttons_and_live_progress_in_all_modes(self):
        pg.display.init()
        pg.font.init()
        pg.display.set_mode(SIZE)
        self.addCleanup(pg.quit)
        self.addCleanup(font.cache_clear)
        view = Display()
        rect = pg.Rect(60, 80, 640, 400)
        for options in MODES:
            with self.subTest(options=options):
                c, p = self.open(options)
                inputs = Inputs(c)
                try:
                    def click(name):
                        view.draw(c)
                        area = next(r for r, a in view.buttons if a == name)
                        pos = (rect.x + area.centerx//2, rect.y + area.centery//2)
                        for event in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
                            inputs.pointer(pg.event.Event(event, button=1, pos=pos), view, rect)
                        return area

                    review = click("map")
                    start = click("start_scan")
                    self.assertFalse(review.colliderect(start))
                    self.assertTrue(p.drive.automatic)
                    self.feed(c, p, SIX[:3])
                    with patch("overdrive.map_view.draw_map") as live:
                        view.draw(c)
                        self.assertEqual(len(live.call_args.args[2]), 3)
                    self.feed(c, p, SIX[3:])
                    p.drive.need_stop = False
                    with patch("overdrive.track_view.draw_map") as preview:
                        click("use_track")
                        self.assertEqual(preview.call_args.args[2], make_map().tiles)
                    self.assertIsNone(c.track_step)
                    self.assertFalse(p.drive.armed)
                finally:
                    inputs.close()
