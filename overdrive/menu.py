"""Home, mode setup and offline reports share the driving display and inputs."""
from time import monotonic

import pygame as pg

from .calibration import DEFAULT_LAPS, DEFAULT_SPEED
from .calibration_view import control
from .display import (BG, CARD, SUB, BORDER, TEXT, MUTED, MINT, AMBER, COLORS,
                      box, text, tag, emblem, prompt, vehicle_icon)
from .drive import DEFAULT_TURBO_SECONDS, TURBO_COOLDOWN, TURBO_DURATIONS
from .inputs import ACTIONS, KEYS
from .protocol import DEFAULT_LIMIT, SPEED_LIMITS, TEST_SPEEDS, TURBO_SPEED
from .reports import Reports

MODES = {
    "race": ("Race", "Map the track, line up and race.", "Open race lobby"),
    "drive": ("Free drive", "Drive freely or check up to four drivers.", "Open free drive"),
    "calibrate": ("Calibration", "Test speeds, build a profile or record data.", "Open calibration"),
    "reports": ("Reports", "Review telemetry and track maps.", "View reports"),
}


def icon(s, mode, x, y, color):
    def line(ax, ay, bx, by):
        pg.draw.line(s, color, (x+ax, y+ay), (x+bx, y+by), 3)
    if mode == "race":
        line(-15, -16, -15, 18)
        for row in range(3):
            for col in range(4):
                if (row + col) % 2 == 0:
                    box(s, x-14+8*col, y-16+8*row, 8, 8, color, 0)
    elif mode == "drive":
        pg.draw.circle(s, color, (x, y), 19, 3)
        pg.draw.circle(s, color, (x, y), 6, 3)
        line(-18, -4, -5, -1)
        line(5, -1, 18, -4)
        line(0, 6, 0, 17)
    elif mode == "calibrate":
        for dy, dx in ((-12, -7), (0, 8), (12, -2)):
            line(-18, dy, 18, dy)
            pg.draw.circle(s, color, (x+dx, y+dy), 5)
    else:
        box(s, x-15, y-19, 31, 39, color, 5, 3)
        for dy in (-8, 0, 8):
            line(-8, dy, 3 if dy == 8 else 8, dy)


class Menu:
    def __init__(self):
        self.mode = "race"
        self.quick = True
        self.demo = self.pads_only = False
        self.laps = self.cal_laps = DEFAULT_LAPS
        self.speed = DEFAULT_SPEED
        self.speed_limit = DEFAULT_LIMIT
        self.turbo_seconds = DEFAULT_TURBO_SECONDS
        self.focus = "modes"
        self.reports = None
        self.warning = ""

    @property
    def fields(self):
        fields = ["modes", "source"]
        if self.mode == "race":
            fields.extend(("laps", "lineup"))
        if self.mode in ("race", "drive"):
            if self.demo:
                fields.append("pads")
            fields.extend(("limit", "turbo"))
        return fields + ["open"]

    def event(self, event, view, viewport):
        action = None
        if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
            action = view.hit(event.pos, viewport)
        elif event.type == pg.KEYDOWN and not getattr(event, "repeat", False):
            action = {pg.K_ESCAPE: "back", pg.K_PAGEUP: "up", pg.K_PAGEDOWN: "down"}.get(
                event.key, KEYS.get(event.key))
        elif event.type == pg.CONTROLLERBUTTONDOWN:
            action = "back" if event.button == pg.CONTROLLER_BUTTON_BACK else ACTIONS.get(event.button)
        elif event.type == pg.MOUSEWHEEL and event.y and self.reports:
            action = "up" if event.y > 0 else "down"
        if action:
            return self.action(action)

    def action(self, action):
        if action in ("quit", "tv"):
            return action
        if action in ("back", "release"):
            if self.reports:
                self.reports = None
            elif self.focus == "modes" and action == "back":
                return "quit"
            self.focus = "modes"
            return
        if self.reports:
            self.reports.action(action)
            return
        if isinstance(action, tuple):
            field, value = action
            if field == "mode":
                self.mode, self.focus = value, "modes"
            elif field == "limit":
                self.speed_limit, self.focus = value, field
            elif field == "turbo":
                self.turbo_seconds, self.focus = value, field
            else:
                self.focus = field
                self.adjust(value)
        elif self.focus == "modes" and action in ("up", "down"):
            modes = list(MODES)
            self.mode = modes[(modes.index(self.mode) + (1 if action == "down" else -1)) % len(modes)]
        elif action in ("left", "right"):
            if self.focus == "modes" or self.focus == "open":
                self.focus = "source" if action == "right" else "modes"
            else:
                self.adjust(1 if action == "right" else -1)
        elif action == "open" or (action == "confirm" and self.focus == "open"):
            self.warning = ""
            self.focus = "modes"
            if self.mode == "reports":
                self.reports = Reports(self.demo)
            else:
                return "open"
        elif action in ("up", "down", "confirm"):
            fields = self.fields
            self.focus = fields[(fields.index(self.focus) + (-1 if action == "up" else 1)) % len(fields)]

    def adjust(self, direction):
        if self.focus == "source":
            self.demo = direction > 0
        elif self.focus == "pads":
            self.pads_only = direction > 0
        elif self.focus == "laps":
            self.laps = max(1, self.laps + direction)
        elif self.focus == "lineup":
            self.quick = direction < 0
        elif self.focus == "limit":
            index = SPEED_LIMITS.index(self.speed_limit) + direction
            if 0 <= index < len(SPEED_LIMITS):
                self.speed_limit = SPEED_LIMITS[index]
        elif self.focus == "turbo":
            index = TURBO_DURATIONS.index(self.turbo_seconds) + direction
            if 0 <= index < len(TURBO_DURATIONS):
                self.turbo_seconds = TURBO_DURATIONS[index]

    def draw(self, view, pads, *, slots=None, identifying=None):
        s = view.canvas
        s.fill(BG)
        view.buttons.clear()
        view.sliders.clear()
        emblem(s)
        text(s, "TRACKSIDE", 90, 23, 29, TEXT, "bold")
        tag(s, " /  REPORTS" if self.reports else " /  HOME", 267, 31, MINT)
        view.button("F   TV", 1017, 21, 82, "tv")
        control(view, "Quit", 1111, 21, 137, "quit", height=40)
        box(s, 32, 81, 1216, 1, BORDER, 0)
        if pads:
            slots = slots or list(range(1, pads+1))
            now = monotonic()
            x = 991 - (57*len(slots) + 55)
            text(s, "L3  Find my pad", x-19, 31, 17, MUTED, right=True)
            for i, number in enumerate(slots):
                hue = COLORS[number-1]
                active = (identifying or {}).get(number, 0) > now
                width = 103 if i == 0 else 48
                box(s, x, 23, width, 36, hue if active else SUB, 8)
                text(s, f"P{number}" + ("  Menu" if i == 0 else ""), x+13, 31, 17,
                     BG if active else hue, "bold")
                x += width + 9
        elif not self.reports:
            text(s, "0 CONTROLLERS", 991, 32, 15, MUTED, "mono", right=True)
        if self.reports:
            self.reports.draw(view)
            return s
        text(s, "Choose a mode", 34, 114, 33, TEXT, "bold")
        for i, (key, (name, description, _)) in enumerate(MODES.items()):
            y = 181 + 136*i
            chosen = self.mode == key
            hue = COLORS[i]
            rect = pg.Rect(32, y, 506, 120)
            view.buttons.append((rect, ("mode", key)))
            box(s, *rect, SUB if chosen else CARD)
            if chosen:
                box(s, *rect, hue if self.focus == "modes" else BORDER, 12, 2)
                pg.draw.lines(s, hue, False, [(502,y+52), (510,y+60), (502,y+68)], 3)
            icon(s, key, 87, y+60, hue)
            text(s, name, 135, y+25, 26, hue if chosen else TEXT, "bold")
            text(s, description, 135, y+65, 19, MUTED)
        self.setup(view)
        box(s, 32, 739, 1216, 1, BORDER, 0)
        hint = "Arrows / D-pad   Navigate and adjust      Enter / Cross   Select      Esc / Circle   Back"
        prompt(s, self.warning or hint, 34, 758, 18, AMBER if self.warning else MUTED, limit=1210)
        return s

    def setup(self, view):
        s = view.canvas
        label, _, button = MODES[self.mode]
        hue = COLORS[list(MODES).index(self.mode)]
        box(s, 568, 111, 680, 598, CARD)
        tag(s, "SESSION HISTORY" if self.mode == "reports" else "SESSION SETUP", 604, 144, hue)
        text(s, label, 602, 172, 38, TEXT, "bold")
        for i in range(2):
            sprite = pg.transform.rotate(vehicle_icon(hue if i == 0 else MUTED, False, 32), -90)
            s.blit(sprite, (1141 - i*36, 137+i*37))
        box(s, 604, 241, 608, 1, BORDER, 0)

        fields = self.fields
        start, pitch, height = 276, 80, 48
        if self.mode == "race":
            start, pitch, height = (253, 51, 39) if self.demo else (258, 57, 44)
        elif self.mode == "drive" and self.demo:
            start, pitch, height = 266, 63, 48

        def row(field, name, choices=None, selected=False):
            y = start + pitch * (fields.index(field) - 1)
            if self.focus == field:
                box(s, 594, y-6, 628, height+12, TEXT, 11, 2)
            text(s, name, 610, y+height//2-12, 20, TEXT, "bold")
            if choices:
                step = 408 // len(choices)
                for i, title in enumerate(choices):
                    color = AMBER if field == "source" and i else MINT
                    value = title if field in ("limit", "turbo") else (1 if i else -1)
                    if field == "turbo":
                        title = f"{title} s" if title else "Off"
                    control(view, str(title), 812+i*step, y, step-10, (field, value),
                            color if i == selected else SUB, BG if i == selected else TEXT, height=height)
            else:
                control(view, "−", 812, y, 88, ("laps", -1), enabled=self.laps > 1, height=height)
                control(view, "+", 1122, y, 88, ("laps", 1), height=height)
                text(s, str(self.laps), 1028, y+height//2-18, 29, TEXT, "bold", right=True)

        row("source", "Session type" if self.mode == "reports" else "Vehicles",
            ("Real cars", "Simulator"), self.demo)
        if "laps" in fields:
            row("laps", "Scored laps")
            row("lineup", "Race start", ("Quick Lineup", "Formation Lap"), not self.quick)
        if "pads" in fields:
            row("pads", "Controls", ("Keyboard P1", "Controllers only"), self.pads_only)
        if "limit" in fields:
            row("limit", "Top speed (mm/s)", SPEED_LIMITS, SPEED_LIMITS.index(self.speed_limit))
            row("turbo", "Turbo duration", TURBO_DURATIONS, TURBO_DURATIONS.index(self.turbo_seconds))
        if self.mode == "race":
            lines = ("Two drivers draw lanes 2 and 3 and run one formation lap.",
                     "One shared map. Rescan in the lobby if the layout changes.")
        elif self.mode == "reports":
            lines = ("Browse saved sessions, including interrupted runs.",
                     "The newest vehicle attempt opens first.")
        elif self.mode == "calibrate":
            fixed = f"{self.cal_laps} lap{'s' if self.cal_laps != 1 else ''} · {self.speed} mm/s"
            progressive = f"{TEST_SPEEDS.start} mm/s start"
            for i, (name, value) in enumerate((("FIXED SPEED", fixed), ("PROGRESSIVE", progressive))):
                x = 606+i*312
                box(s, x, 356, 292, 116, BG, 10)
                tag(s, name, x+21, 375)
                text(s, value, x+20, 405, 26, TEXT, "bold", limit=255)
            lines = ("Choose a test after checking the track.",
                     "Data collection records at one speed with no lap target.")
        elif self.demo:
            lines = ("Connect a controller for each player." if self.pads_only
                     else "Player 1 uses the keyboard. Other players can join with controllers.",
                     "Press D or R1 in Free drive to compare drivers.")
        else:
            lines = ("Connect a PS4 controller for each player.",
                     "Press D or R1 in Free drive to compare drivers.")
        if "turbo" in fields and self.turbo_seconds:
            key = "B" if self.demo and not self.pads_only else "Square"
            lines = (lines[0], f"Hold the accelerator and tap {key} for up to {TURBO_SPEED} mm/s. "
                               f"Cooldown {TURBO_COOLDOWN}s.")
        y = (554 if self.demo else 542) if self.mode == "race" else 522
        for i, line in enumerate(lines):
            prompt(s, line, 606, y+i*26, 18, MUTED, limit=606)
        if self.focus == "open":
            box(s, 598, 609, 620, 72, TEXT, 11, 2)
        control(view, button, 604, 615, 608, "open", hue, BG, height=60)
