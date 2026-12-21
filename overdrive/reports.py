"""Read saved sessions inside Trackside, with no live console or radio."""
from pathlib import Path
import textwrap

import pygame as pg

from .calibration_view import control
from .display import BG, CARD, TEXT, MUTED, MINT, AMBER, SUB, box, prompt, text, tag
from .map_view import review_surface
from .replay import session_report


class Reports:
    PAGE = 17

    def __init__(self, demo, directory=Path("logs")):
        self.source = "Simulator" if demo else "Real cars"
        self.files = sorted(directory.glob("demo-*.csv" if demo else "drive-*.csv"), reverse=True)
        # Prefer the last vehicle attempt over an empty lobby. Keep both browsable.
        self.index = next((i for i, path in enumerate(self.files) if self.has_vehicle(path)), 0)
        self.load()

    @staticmethod
    def has_vehicle(path):
        try:
            with path.open("rb") as f:
                return any(b",claim," in line for line in f)
        except OSError:
            return False

    def load(self):
        self.offset = 0
        self.preview = None
        self.show_map = False
        self.lines = []
        if not self.files:
            return
        path = self.files[self.index]
        try:
            _, summary, best = session_report(path)
            for line in summary.splitlines():
                self.lines.extend(textwrap.wrap(line, 106, subsequent_indent="    "))
            if best:
                self.preview = pg.transform.smoothscale(review_surface(best), (880, 550))
        except Exception as exc:
            self.lines = ["Could not read this session.", str(exc)]

    @property
    def bottom(self):
        return max(0, len(self.lines) - self.PAGE)

    def action(self, action):
        if action in ("left", "right"):
            index = self.index + (1 if action == "left" else -1)
            if 0 <= index < len(self.files):
                self.index = index
                self.load()
        elif action == "confirm" and self.preview:
            self.show_map = not self.show_map
        elif action in ("up", "down") and not self.show_map:
            delta = (self.PAGE - 1) * (1 if action == "down" else -1)
            self.offset = min(self.bottom, max(0, self.offset + delta))

    def draw(self, view):
        s = view.canvas
        control(view, "Home", 901, 21, 104, "back", SUB, MINT, height=40)
        text(s, self.source, 34, 109, 25, TEXT, "bold")
        if not self.files:
            box(s, 32, 171, 1216, 551, CARD)
            text(s, "No saved sessions yet", 72, 221, 30, TEXT, "bold")
            text(s, "Open a driving mode, then return Home to review its log here.", 72, 275, 21, MUTED)
            return
        text(s, self.files[self.index].name, 205, 116, 17, MUTED, "mono", limit=465)
        tag(s, f"{self.index + 1} / {len(self.files)}", 688, 116)
        control(view, "Older", 794, 100, 128, "left", enabled=self.index + 1 < len(self.files))
        control(view, "Newer", 934, 100, 128, "right", enabled=self.index > 0)
        control(view, "Summary" if self.show_map else "Track map", 1074, 100, 174, "confirm",
                MINT, BG, enabled=bool(self.preview))
        if self.show_map:
            s.blit(self.preview, (200, 163))
        else:
            box(s, 32, 163, 1216, 550, CARD)
            for i, line in enumerate(self.lines[self.offset:self.offset + self.PAGE]):
                heading = (i + self.offset == 0 or line.startswith(("Trial ", "Check "))
                           or " · " in line and line.startswith("P"))
                hue = AMBER if "Review " in line else MINT if heading else TEXT
                prompt(s, line, 56, 183 + i*30, 17, hue, "mono", limit=1168)
            if self.bottom:
                control(view, "Page up", 940, 733, 144, "up", enabled=self.offset > 0)
                control(view, "Page down", 1096, 733, 152, "down", enabled=self.offset < self.bottom)
        prompt(s, "Left / Right   Session      Up / Down   Page      Enter / Cross   Map      Esc / Circle   Home",
               34, 744, 18, MUTED, limit=890)
