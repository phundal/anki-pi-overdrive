"""Pygame view for the drive tests. Draws no information about unrelated BLE devices."""
from __future__ import annotations

from functools import lru_cache
from math import ceil
import re
from time import monotonic

import pygame as pg

from .console import COLOR_NAMES, PLAYER_COLORS as COLORS
from .drive import TURBO_COOLDOWN
from .protocol import LANES

SIZE = 1280, 800
BG = "#0c1016"
CARD = "#161c25"
SUB = "#202935"
BORDER = "#303b49"
TEXT = "#f4f7fa"
MUTED = "#a0adbd"
DIM = "#7d8da3"
MINT = "#63efc5"
AMBER = "#ffca75"
RED = "#ff796e"
PAINT = ("#fb7348", "#78afff", "#fbbf41", "#5ddcba", "#d8beff", "#e76b65")
FACE_BUTTON = re.compile(r"\b(Cross|Circle|Square|Triangle)\b")


@lru_cache(maxsize=24)
def face_button(name, diameter):
    """Draw the DualShock shapes at high resolution, independent of installed fonts."""
    icon = pg.Surface((120, 120), pg.SRCALPHA)
    pg.draw.circle(icon, "#8796a9", (60, 60), 60)
    pg.draw.circle(icon, "#101722", (60, 60), 55)
    if name == "Cross":
        for a, b in (((35, 35), (85, 85)), ((35, 85), (85, 35))):
            pg.draw.line(icon, "#85bdff", a, b, 13)
    elif name == "Circle":
        pg.draw.circle(icon, "#ff807d", (60, 60), 36, 10)
    elif name == "Square":
        pg.draw.rect(icon, "#ffa3d8", (29, 29, 62, 62), width=10, border_radius=4)
    elif name == "Triangle":
        pg.draw.polygon(icon, MINT, [(60, 19), (102, 91), (18, 91)])
        pg.draw.polygon(icon, "#101722", [(60, 38), (85, 81), (35, 81)])
    return pg.transform.smoothscale(icon, (diameter, diameter))


@lru_cache(maxsize=60)
def font(size, style):
    families = {"mono": "menlo,dejavusansmono,monospace",
                "big": "dincondensed,impact,dejavusans",
                "body": "helveticaneue,arial,dejavusans",
                "bold": "arial,dejavusans"}
    return pg.font.Font(pg.font.match_font(families[style], bold=style == "bold"), size)


def box(s, x, y, w, h, color, radius=12, border=0):
    pg.draw.rect(s, color, (x, y, w, h), width=border, border_radius=radius)


def text(s, value, x, y, size=19, color=TEXT, style="body", *, right=False, limit=None):
    face = font(size, style)
    value = str(value)
    if limit and face.size(value)[0] > limit:
        while value and face.size(value + "…")[0] > limit:
            value = value[:-1]
        value += "…"
    rendered = face.render(value, True, color)
    s.blit(rendered, (x - rendered.get_width() if right else x, y))
    return rendered.get_width()


def prompt(s, value, x, y, size, color, style="body", *, limit=None):
    """Render controller prompts inline. Keep the underlying log messages readable."""
    parts = FACE_BUTTON.split(value)
    if len(parts) == 1:
        return text(s, value, x, y, size, color, style, limit=limit)
    face = font(size, style)
    diameter = size + 10
    widths = [diameter if i % 2 else face.size(part)[0] for i, part in enumerate(parts)]
    # Reserve the ellipsis before drawing so a button is always shown whole.
    room = sum(widths)
    if limit is not None and room > limit:
        room = limit - face.size("…")[0]
        if room < 0:
            return 0
    cursor = x
    for i, (part, width) in enumerate(zip(parts, widths)):
        if cursor - x + width > room:
            if i % 2:
                part = ""
            while part and cursor - x + face.size(part)[0] > room:
                part = part[:-1]
            cursor += text(s, part.rstrip() + "…", cursor, y, size, color, style)
            break
        if i % 2:
            s.blit(face_button(part, diameter), (cursor, y + (face.get_height() - diameter + 1)//2))
        elif part:
            text(s, part, cursor, y, size, color, style)
        cursor += width
    return cursor - x


def tag(s, name, x, y, color=MUTED):
    text(s, name, x, y, 15, color, "mono")


def driving_controls(c, keyboard):
    controls = ("Up  Gas     Down  Brake     Left / Right  Lane" if keyboard else
                "R2  Gas     L2  Brake     D-pad  Lane")
    if c.turbo_seconds:
        key = "B" if keyboard else "Square"
        controls += f"     {key}  Turbo {c.turbo_seconds}s · Cooldown {TURBO_COOLDOWN}s"
    stop = "Space" if keyboard else "Options / Space"
    return controls + f"     {stop}  " + ("End check and stop all" if c.checking else "Stop all")


def emblem(s):
    for row in range(4):
        for col in range(4):
            if (col + row) % 2 == 0:
                x, y = 40 + col * 10 - row * 2, 23 + row * 9
                pg.draw.polygon(s, MINT, [(x, y), (x + 10, y), (x + 8, y + 9), (x - 2, y + 9)])


@lru_cache(maxsize=36)
def vehicle_icon(color, truck, width):
    # Original schematic, nose up. Draw at three times display resolution.
    h = 274 if truck else 178
    s = pg.Surface((270, h * 3), pg.SRCALPHA)
    def rect(x, y, w, height, fill, r=2):
        box(s, x * 3, y * 3, w * 3, height * 3, fill, r * 3)
    def poly(coords, fill):
        pg.draw.polygon(s, fill, [(x * 3, y * 3) for x, y in coords])
    dark = "#0d141d"
    glass = "#21364a"
    for y in ([30, 86, 114, 213, 237] if truck else [36, 118]):
        for x in (2, 78):
            rect(x, y, 10, 24, "#07090e")
    if truck:
        rect(10, 9, 70, 110, dark, 8)
        rect(9, 6, 72, 82, color, 7)
        rect(13, 23, 64, 22, glass, 4)
        rect(42, 23, 5, 22, dark)
        rect(20, 53, 50, 20, "#233143", 5)
        rect(6, 100, 78, 168, dark, 7)
        rect(10, 101, 70, 162, color, 6)
        rect(15, 109, 60, 146, "#354356", 4)
        for y in range(115, 252, 9):
            rect(19, y, 52, 3, "#47586c")
        rect(39, 108, 12, 150, color)
    else:
        poly([(9, 35),(20, 12),(32, 6),(58, 6),(70, 12),(81, 35),
              (77, 98),(82, 122),(78, 161),(60, 170),(30, 170),
              (12, 161),(8, 122),(13, 98)], color)
        rect(38, 7, 14, 158, "#edf6f6", 1)
        rect(44, 7, 3, 158, color, 1)
        for x in (18, 58):
            for i in range(3):
                rect(x, 35 + 5 * i, 14, 2, dark)
        poly([(14, 63),(30, 53),(60, 53),(76, 63),(75, 130),(15, 130)], dark)
        poly([(16, 65),(29, 56),(61, 56),(74, 65),(64, 80),(26, 80)], glass)
        poly([(17, 65),(30, 57),(38, 57),(22, 76)], "#445b70")
        rect(24, 82, 42, 32, color, 5)
        rect(38, 82, 14, 32, "#f5faf9")
        rect(44, 82, 3, 32, color, 1)
        poly([(27, 115),(63, 115),(73, 137),(17, 137)], glass)
        rect(5, 150, 80, 8, dark)
    for x in (15, 60):
        rect(x, 12 if truck else 18, 15, 6, "#fffdda")
        rect(x, h - 14, 15, 5, "#ff4949")
    return pg.transform.smoothscale(s, (width, round(width * h / 90)))


def lane_label(t, now):
    mm = t.lateral.display_mm(now)
    if mm is None or now-t.last_position > 1.2:
        return ""
    lane = f"LANE {t.tracked_lane+1}"
    if t.lateral.pending is not None:
        lane += f"→{t.lateral.pending+1}?"
    return f"{lane}  {mm:+.1f} mm"


def road(s, x, y, w, h, vehicle, lane, distance, color, lateral_mm=None):
    box(s, x, y, w, h, "#29323d", 5)
    for edge in (x+3, x+w-12):
        box(s, edge, y, 9, h, "#576575", 0)
        for dy in range(-25 + int(distance) % 50, h, 50):
            box(s, edge, y+max(dy, 0), 9, min(h, dy+25)-max(dy, 0), "#c1cccf", 0)
    span = (w - 36) / 4
    for i in range(4):
        center = int(x + 18 + span * (i + 0.5))
        if i == lane:
            box(s, center-int(span/2)+2, y, int(span)-4, h, "#24423f", 0)
        if i:
            for dy in range(-21 + int(distance) % 39, h, 39):
                box(s, center-int(span/2), y+max(0, dy), 2, min(h, dy+21)-max(0, dy), "#717d8a", 0)
        text(s, i+1, center-6, y+h-36, 19, MINT if lane == i else MUTED, "mono")
    if lane is not None and vehicle:
        mm = LANES[lane] if lateral_mm is None else lateral_mm
        center = round(x + w/2 + mm * span / (LANES[1]-LANES[0]))
        icon = vehicle_icon(color, vehicle.truck, 61)
        s.blit(icon, icon.get_rect(center=(center, y+h//2-10)))
    if lane is None:
        box(s, x+44, y+h//2-19, w-88, 38, BG, 7)
        tag(s, "NO LANE FIX", x+(w-100)//2, y+h//2-9)


def gauge(s, x, y, name, value, hue):
    tag(s, name, x, y)
    text(s, f"{value:.0%}", x+157, y-2, 17, hue, "mono", right=True)
    box(s, x, y+28, 158, 8, BORDER, 4)
    if value:
        box(s, x, y+28, max(3, int(158*value)), 8, hue, 4)


class Display:
    def __init__(self):
        self.canvas = pg.Surface(SIZE)
        self.distance = 0.0
        self.previous = monotonic()
        self.buttons = []
        self.sliders = {}

    def button(self, caption, x, y, w, action, color=SUB, ink=TEXT):
        self.buttons.append((pg.Rect(x, y, w, 40), action))
        box(self.canvas, x, y, w, 40, color, 8)
        text(self.canvas, caption, x+14, y+9, 17, ink, "bold")

    def hit(self, point, rect):
        if not rect.collidepoint(point):
            return None
        pos = ((point[0]-rect.x)*SIZE[0]/rect.w, (point[1]-rect.y)*SIZE[1]/rect.h)
        return next((action for area, action in self.buttons if area.collidepoint(pos)), None)

    def garage(self, console, player):
        s = self.canvas
        box(s, 32, 98, 361, 554, CARD)
        text(s, "Garage", 54, 118, 25, TEXT, "bold")
        multi = console.multiplayer
        heading = "L3  Find my pad" if console.host else f"{len(console.cars)} FOUND"
        text(s, heading, 369, 124, 17, MUTED, "bold" if console.host else "mono", right=True)
        if not console.cars:
            for radius in (80, 54, 28):
                pg.draw.circle(s, BORDER, (211, 308), radius, 2)
            pg.draw.line(s, MINT, (211,308), (264,251), 3)
            pg.draw.circle(s, MINT, (238,279), 6)
            pg.draw.circle(s, DIM, (162,323), 4)
            title = "Scanning…" if console.scanner else "No vehicles yet"
            text(s, title, 65, 428, 23, TEXT, "bold")
            text(s, "Wake a vehicle and choose", 65, 469, 19, MUTED)
            text(s, "Cars or press S to find it.", 65, 496, 19, MUTED)
            return
        cursors = [p for p in console.players if p.pad and not p.drive] if multi else []
        start = max(0, min(player.cursor-5, len(console.cars)-11))
        visible = list(range(start, min(start+11, len(console.cars))))
        if multi and len(console.cars) > 11:
            # Pin outlying choices without scrolling another driver's row off the TV.
            pinned = {p.cursor for p in console.players if p.pad}
            visible = sorted(pinned | set([i for i in visible if i not in pinned][:11-len(pinned)]))
        for row, idx in enumerate(visible):
            car = console.cars[idx]
            y = 165 + 43 * row
            owner = console.owner(car)
            hovering = [p for p in cursors if p.cursor == idx]
            chosen = bool(owner or hovering) if multi else idx == player.cursor
            stripes = ([owner] if owner else []) + hovering if multi else [player]
            if chosen:
                box(s, 44, y, 337, 40, SUB, 7)
                for i, driver in enumerate(stripes):
                    box(s, 44, y+6+i*28//len(stripes), 4, 28//len(stripes), COLORS[driver.number-1], 2)
            if not player.drive:
                self.buttons.append((pg.Rect(44, y, 337, 40), ("select", idx)))
            icon = pg.transform.rotate(vehicle_icon(PAINT[idx%6], car.truck, 13 if car.truck else 17), -90)
            s.blit(icon, icon.get_rect(center=(78,y+20)))
            if multi and chosen:
                # Outlined badges are independent cursors. Solid means claimed.
                right = 371
                for driver in reversed(stripes):
                    hue = COLORS[driver.number-1]
                    taken = driver is owner
                    right -= 37
                    box(s, right, y+7, 36, 26, hue, 6, 0 if taken else 2)
                    text(s, f"P{driver.number}", right+7, y+10, 16, BG if taken else hue, "bold")
                    right -= 4
                if right > 286:
                    text(s, "DOCKED" if car.charging else car.tag, right-4, y+12, 14,
                         AMBER if car.charging else MUTED, "mono", right=True)
                    right -= 62
                text(s, car.name, 111, y+8, 18, TEXT, "bold", limit=right-114)
                continue
            text(s, car.name, 111, y+8, 18, TEXT, "bold" if chosen else "body", limit=148)
            if owner:
                tag(s, f"P{owner.number}", 338, y+11, COLORS[owner.number-1])
            else:
                text(s, "DOCKED" if car.charging else car.tag, 367, y+12, 14,
                     AMBER if car.charging else MUTED, "mono", right=True)

    def details(self, c, p, now):
        s = self.canvas
        if c.track_step:
            from .track_view import panel
            panel(self, c, p, now)
            return
        if c.check_view:
            from .check_view import panel
            panel(self, c, now)
            return
        if c.calibrate and c.race.phase in ("Lobby", "Test setup"):
            from .calibration_view import lobby, review
            if c.race.phase == "Lobby":
                lobby(self, c, p)
            else:
                review(self, c)
            return
        if c.race and (c.race.phase in ("Scanning", "Sampling") or c.race.track):
            from .map_view import race_panel
            race_panel(self, c, now)
            return
        box(s, 413, 98, 835, 419, CARD)
        d = p.drive
        car = d.vehicle if d else (c.cars[p.cursor] if c.cars else None)
        t = d.telemetry if d else None
        fresh = t and t.last_position and now - t.last_position < 1.2
        accent = COLORS[p.number-1]
        measured = t.measured if t and t.last_speed and now - t.last_speed < 1.5 else None
        if measured:
            self.distance += min(0.1, now-self.previous) * measured * .46
        self.previous = now
        tag(s, f"PLAYER {p.number}   /   " + ("TRUCK" if car and car.truck else "CAR" if car else "SETUP"), 440, 125, accent)
        if not c.race and c.stopped:
            self.button("Track map", 677, 113, 115, "track", SUB, MINT)
        text(s, car.name if car else ("Race" if c.race else "Free drive"),
             438, 151, 38, TEXT, "bold", limit=365)
        if not car:
            lines = ["1    Connect a PS4 controller by USB.",
                     "2    Scan with S or Triangle.",
                     "3    Choose a vehicle with the D-pad.",
                     "4    Press Cross to connect."]
            for n, line in enumerate(lines):
                prompt(s, line, 442, 238+n*46, 20, MUTED)
        else:
            label = "Not connected" if not d else ("Releasing" if d.closing else d.label)
            if c.race and d and d.ready and not d.closing:
                label = c.race.status(p)
            text(s, label, 440, 205, 19, MINT if d and d.armed else AMBER, "bold")
            width = text(s, "—" if measured is None else measured, 437, 235,
                         78, TEXT, "big", limit=200)
            tag(s, "MM/S", 447+width, 283)
            target = d.target if d else 0
            limit = d.effective_limit if d else c.speed_limit
            tag(s, f"TARGET  {target} / {limit}", 440, 325)
            if d and d.turbo_until > now:
                tag(s, "TURBO", 633, 325, AMBER)
            gauge(s, 440, 365, "R2  GAS", p.gas, accent)
            gauge(s, 633, 365, "L2  BRAKE", p.brake, RED)
        box(s, 440, 429, 352, 1, BORDER, 0)
        for x, label, value in [
            (440,"FIRMWARE", str(t.firmware) if t and t.firmware else "—"),
            (570,"BATTERY", f"{t.mv/1000:.2f} V" if t and t.mv is not None else "—"),
            (701,"PIECE", str(t.piece) if fresh else "—")]:
            tag(s, label, x, 445)
            text(s, value, x, 467, 20, TEXT, "bold")
        position = lane_label(t, now) if fresh else ""
        tag(s, position or "LANE POSITION", 839, 125, MINT if position else MUTED)
        text(s, f"{t.reports if t else 0} REPORTS", 1221, 125, 14, MUTED, "mono", right=True)
        road(s, 839, 165, 382, 326, car, t.tracked_lane if fresh else None,
             self.distance, PAINT[p.cursor%6], t.lateral.display_mm(now) if fresh else None)

    def slots(self, console, now):
        s = self.canvas
        drivers = [p for p in console.players if p.pad]
        pair = not console.calibrate and len(drivers) == 2
        width = 409 if pair else 196
        for slot, player in enumerate(drivers if pair else console.players):
            i = player.number - 1
            x = 413 + slot * (width + 17)
            d = player.drive
            hue = COLORS[i] if player.pad else DIM
            identify = now < player.identify_until
            denied = now < player.menu_hint_until and console.host
            colored = player.pad and player.pad != "Keyboard"
            box(s, x, 535, width, 117, SUB if identify else CARD)
            if identify or (console.multiplayer and player.pad) or console.focus is player:
                box(s, x, 535, width, 117, hue, 10, 5 if identify else 2)
            self.buttons.append((pg.Rect(x,535,width,117), ("focus",i)))
            box(s, x+16, 547, 40, 26, hue if player.pad else SUB, 6)
            text(s, f"P{i+1}", x+25, 550, 16, BG if player.pad else DIM, "bold")
            if pair and colored:
                name = COLOR_NAMES[i] + ("   /   Menu" if player is console.host else "")
                text(s, name, x+66, 549, 18, hue, "bold")
            low = d and d.telemetry.battery_low
            device = "KEYS" if player.pad == "Keyboard" else "CONTROLLER" if colored else "OPEN"
            if colored and not pair:
                device = COLOR_NAMES[i].upper() + (" · MENU" if player is console.host else "")
            color = MUTED
            if d and d.armed and not d.automatic and d.turbo_seconds:
                if d.turbo_until > now:
                    remaining = d.turbo_until - now
                    device, color = f"TURBO {ceil(remaining*10)/10:.1f}s", AMBER
                    fraction = remaining / d.turbo_seconds
                elif d.turbo_ready_at > now:
                    remaining = d.turbo_ready_at - now
                    device, color = f"COOLDOWN {ceil(remaining*10)/10:.1f}s", COLORS[1]
                    fraction = 1 - remaining / TURBO_COOLDOWN
                else:
                    device, color = "TURBO READY", MINT
                    fraction = 1
                box(s, x+16, 638, width-32, 4, BORDER, 2)
                box(s, x+16, 638, max(2, round((width-32)*fraction)), 4, color, 2)
            if denied:
                device, color = f"P{console.host.number} MENU", AMBER
            if identify:
                device, color = "YOUR PAD", hue
            text(s, "LOW BATTERY" if low else device, x+width-16, 551, 14,
                 AMBER if low else color, "mono", right=True, limit=width-79)
            unused = console.calibrate and console.race.phase != "Lobby" and not d
            label = "Unused" if unused else "Choose car" if player.pad else "No controller"
            preview = (console.cars[player.cursor] if console.multiplayer and player.pad
                       and not d and console.cars and not console.scanner else None)
            if preview:
                label = preview.name
            text(s, d.vehicle.name if d else label,
                 x+16, 578, 21 if pair else 19, TEXT if player.pad else DIM, "bold", limit=width-32)
            detail = d.label if d else ("Select with D-pad" if player.pad else "Connect via USB")
            if preview:
                owner = console.owner(preview)
                detail = (f"Taken by P{owner.number}" if owner else "On charger" if preview.charging
                          else f"Choosing · {preview.tag}")
                if owner or preview.charging:
                    hue = AMBER
            if console.track_step and console.host and colored and player is not console.host and not d:
                label, detail = "Waiting for track", f"P{console.host.number} checks the map"
            if console.calibrate and not d:
                detail = "" if unused else f"Key {i+1} to select"
            if console.track_step and d and d.ready:
                detail = console.mapper.status(player) if console.mapper.phase != "Lobby" else d.label
            elif console.race and d and d.ready:
                detail = console.race.status(player)
            elif d and d.armed:
                detail = f"{d.target} mm/s target"
            if d and d.curve_limit:
                detail = f"Curve assist · {d.target} mm/s"
                hue = AMBER
            action = ""
            manual = pair and d and d.armed and not d.automatic
            if pair and not console.track_step and console.mapper.phase == "Lobby":
                if preview and not console.owner(preview) and not preview.charging:
                    action = "Connect"
                elif d and d.ready and not d.closing and console.race:
                    detail = "Ready" if player.number in console.race.entries else "Connected"
                    action = "Cancel" if player.number in console.race.entries else "Ready"
            text(s, detail, x+16, 610, 16, hue, limit=width-(178 if manual or action else 32))
            if manual:
                for j, (label, amount, ink) in enumerate((("R2", player.gas, COLORS[i]),
                                                          ("L2", player.brake, RED))):
                    left = x+width-157 + 76*j
                    text(s, label, left, 609, 15, MUTED, "mono")
                    box(s, left+24, 615, 42, 7, BORDER, 3)
                    if amount:
                        box(s, left+24, 615, max(2, round(42*amount)), 7, ink, 3)
            elif action:
                key = "Enter" if player.pad == "Keyboard" else "Cross"
                prompt(s, f"{key}  {action}", x+width-135, 609, 17, TEXT, "bold")

    def draw(self, c):
        s = self.canvas
        s.fill(BG)
        self.buttons.clear()
        self.sliders.clear()
        emblem(s)
        text(s, "TRACKSIDE", 90, 23, 29, TEXT, "bold")
        if c.track_step:
            mode = "CALIBRATION" if c.calibrate else "RACE" if c.race else "FREE DRIVE"
            tag(s, f" /  {mode}   ·   TRACK CHECK", 267, 31, MINT)
        elif c.calibrate:
            tag(s, f" /  CALIBRATION   ·   {c.race.phase.upper()}", 267, 31, MINT)
        elif c.race:
            phase = "RETRY" if c.race.retry else c.race.phase.upper()
            tag(s, f" /  {phase}   ·   {c.race.laps} LAP" + ("S" if c.race.laps != 1 else ""),
                267, 31, MINT)
        else:
            tag(s, " /  DRIVER CHECK" if c.check_view else " /  FREE DRIVE", 267, 31)
            if not c.checking:
                self.button("Free drive" if c.check_view else "Driver check", 477, 21, 148, "check_view", SUB, MINT)
        self.button("Home", 637, 21, 84, "home", SUB, MINT)
        badge = "SIMULATOR" if c.demo else "BLUETOOTH LE"
        pg.draw.circle(s, AMBER if c.demo else MINT, (747, 42), 5)
        tag(s, badge, 762, 33, AMBER if c.demo else MINT)
        self.button("S   Cars", 901, 21, 104, "scan")
        self.button("F   TV", 1017, 21, 82, "tv")
        self.button("Space   Stop", 1111, 21, 137, "stop", "#48272d", "#ffaaa2")
        box(s, 32, 81, 1216, 1, BORDER, 0)
        p = c.focus
        self.garage(c,p)
        now = monotonic()
        self.details(c, p, now)
        self.slots(c, now)
        box(s, 32, 670, 1216, 58, SUB, 10)
        d = p.drive
        warn = c.warning and (monotonic() - c.message_time < 6 or not d)
        if c.track_step:
            from .track_view import instructions
            instructions(self, c, p, warn)
            return s
        if c.check_view:
            from .check_view import instructions
            instructions(self, c, warn)
            return s
        if c.race and c.race.retry and (not warn or c.message == c.race.retry_reason):
            hint, warn = c.race.hint(p), False
        elif c.race and c.race.phase != "Lobby":
            warn = c.warning and monotonic() - c.message_time < 2
            hint = c.message if warn else c.race.hint(p)
        elif warn:
            hint = c.message
        elif c.scanner:
            hint = "Scanning nearby vehicles…"
        elif c.multiplayer and c.host and not c.cars:
            hint = f"P{c.host.number} presses Triangle to find cars. Press L3 on your pad to see your color."
        elif c.multiplayer and c.cars and any(q.pad and not q.drive for q in c.players) and c.stopped:
            hint = "Each player moves their own badge with Up / Down. Press Cross to connect. Solid badges are taken."
        elif c.multiplayer and c.race and c.race.phase == "Lobby" and all(
                q.drive and q.drive.ready and not q.drive.closing for q in c.race.drivers):
            hint = (f"{len(c.race.entries)}/{len(c.race.drivers)} ready. Clear the track. "
                    "Each driver presses Cross to ready up. The last press starts all cars.")
        elif not p.pad:
            hint = "Connect a PS4 controller by USB. Press S to scan."
        elif not c.cars:
            hint = "Wake a vehicle, then press S or Triangle to scan."
        elif d and d.closing:
            hint = "Stopping and releasing the vehicle…"
        elif d and not d.ready:
            hint = f"{d.label}…"
        elif c.race and d:
            hint = c.race.hint(p)
        elif d and d.armed:
            hint = (c.message if "lane change" in c.message and monotonic() - c.message_time < 1
                    else "Driving enabled. Press Space or Options to stop all vehicles.")
        elif d:
            hint = ("Release the arrows and press Enter to arm the test drive." if p.pad == "Keyboard"
                    else "Place the vehicle on the track. Release both triggers and press Cross to arm.")
        else:
            hint = ("Select with Up / Down and press Enter to connect." if p.pad == "Keyboard"
                    else "Choose a vehicle with Up / Down and press Cross to connect.")
        if c.calibrate and not warn and c.race.phase == "Lobby" and not c.scanner:
            if c.race.progressive and c.race.profiles.error:
                hint, warn = c.race.profiles.error, True
            elif c.race.single_vehicle and len(c.race.drivers) > 1:
                hint = "Release all but one vehicle to run this test."
            elif c.race.single_vehicle and c.race.drivers and not d:
                hint = "Select the connected player's card to review the test, or release its vehicle to switch."
            elif not c.cars:
                hint = "Choose your settings, then click Find cars to discover nearby vehicles."
            elif not d:
                hint = f"Choose a car from the garage and click Connect P{p.number}."
        hint_width = 1175
        if c.calibrate:
            from .calibration_view import control
            if c.race.phase == "Complete":
                control(self, "New test", 903, 677, 155, "back", MINT, BG)
                hint_width = 830
            if c.race.phase in ("Sampling", "Complete") and p.number in c.race.entries:
                control(self, f"Mark P{p.number}", 1072, 677, 160, "mark", MINT, BG, enabled=c.race.can_mark(p))
                hint_width = min(hint_width, 1000)
        prompt(s, hint, 52, 686, 20, AMBER if warn else TEXT, "bold", limit=hint_width)
        controls = ("Up  Gas     Down  Brake     Left / Right  Lane     Enter  Connect / arm     Backspace  Release"
                    if p.pad == "Keyboard" else
                    "R2  Gas     L2  Brake     D-pad  Lane     Cross  Connect / arm     Circle  Release     Triangle  Scan")
        if c.race:
            controls = ("T  Map track     Enter  Confirm / ready     Up  Gas     Down  Brake     Left / Right  Lane     Backspace  Release"
                        if p.pad == "Keyboard" else
                        "Square  Map track     Cross  Confirm / ready     Triangle  Cars     R2  Gas     L2  Brake     D-pad  Lane     Circle  Release")
            if c.race.phase == "Lobby" and c.race.track:
                controls = ("T  Rescan track     L  Lineup method     Enter  Connect / ready     Backspace  Release"
                            if p.pad == "Keyboard" else
                            "Square  Rescan track     L1  Lineup method     Cross  Connect / ready     Triangle  Cars     Circle  Release")
                if d and c.race.can_adjust_bumper(p):
                    controls = ("T  Rescan     L  Lineup method     Left / Right  Brake earlier / later     Enter  Ready     Backspace  Release"
                                if p.pad == "Keyboard" else
                                "Square  Rescan     L1  Lineup method     D-pad left / right  Brake earlier / later     Cross  Ready     Circle  Release")
            elif c.race.phase == "Lineup":
                controls = ("Left / Right  Brake earlier / later next time     Enter  Confirm     Space  Stop"
                            if p.pad == "Keyboard" else
                            "D-pad left / right  Brake earlier / later next time     Cross  Confirm     Options  Stop")
            if c.race.pair and c.race.phase == "Lobby" and c.race.track:
                controls = ("T  Rescan     Enter  Connect / ready     Backspace  Release     Space  Stop"
                            if p.pad == "Keyboard" else
                            "Square  Rescan     Cross  Connect / ready     Triangle  Cars     Circle  Release     Options  Stop")
            if c.race.retry:
                controls = ("Enter  Ready / cancel     Space  Return to lobby" if p.pad == "Keyboard" else
                            "Cross  Ready / cancel     Options  Return to lobby     Circle  Release car")
            if c.race.phase == "Countdown" or (c.race.pair and c.race.phase in ("Formation", "Lineup")):
                controls = ("Up  Launch on green     Space  Stop all" if p.pad == "Keyboard" else
                            "R2  Launch on green     Options / Space  Stop all")
        if d and d.armed and not d.automatic and (not c.race or c.race.phase == "Racing"):
            controls = driving_controls(c, p.pad == "Keyboard")
        if c.calibrate:
            controls = ("1–4  Mark crossing     M  Mark selected     Space  Stop all"
                        if c.race.phase in ("Sampling", "Complete") else
                        "P / R3  Test type     Left / Right  Speed     C / R1  Review     Enter / Cross  Confirm"
                        if c.race.collecting else
                        "P / R3  Test type     Left / Right  Ceiling     C / R1  Review     Enter / Cross  Confirm"
                        if c.race.progressive else
                        "P / R3  Test type     1–4  Slot     Tab / L1  Setting     Left / Right  Adjust     C  Review     Enter  Confirm")
        prompt(s, controls, 34, 751, 18, MUTED, limit=1030)
        text(s, "Esc / Share   Home", 1246, 751, 18, MUTED, right=True)
        return s
