"""Calibration controls in the TV canvas, shared by mouse, keyboard and pad."""
import pygame as pg

from .calibration import LIMITS, MAX_SECONDS, MODES
from .performance import CEILINGS, GOALS, near_target
from .protocol import TEST_SPEEDS
from .display import BG, CARD, SUB, BORDER, TEXT, MUTED, DIM, MINT, AMBER, COLORS, PAINT
from .display import box, text, tag, vehicle_icon, font


def control(view, label, x, y, width, action, fill=SUB, ink=TEXT, *, enabled=True, height=44):
    rect = pg.Rect(x, y, width, height)
    if enabled:
        view.buttons.append((rect, action))
    box(view.canvas, *rect, fill if enabled else "#1d252f", 8)
    glyph = font(17, "bold").render(label, True, ink if enabled else DIM)
    view.canvas.blit(glyph, glyph.get_rect(center=rect.center))


def setting(view, r, x, field, title):
    s = view.canvas
    y, width = 178, 379
    low, high = LIMITS[field]
    value = getattr(r, field)
    selected = r.field == field
    box(s, x, y, width, 153, BG, 10)
    box(s, x, y, width, 153, "#427969" if selected else BORDER, 10, 2)
    tag(s, title, x+19, y+13, MINT if selected else MUTED)
    text(s, f"{low}–{high}", x+width-19, y+13, 15, MUTED, "mono", right=True)
    glyph = font(46, "bold").render(str(value), True, TEXT)
    s.blit(glyph, glyph.get_rect(center=(x+width//2, y+73)))
    for delta, bx in ((-1, x+20), (1, x+width-78)):
        enabled = low <= value + delta <= high
        rect = pg.Rect(bx, y+49, 58, 48)
        if enabled:
            view.buttons.append((rect, ("step", field, delta)))
        box(s, *rect, SUB if enabled else CARD, 8)
        cx, cy = rect.center
        color = TEXT if enabled else "#495768"
        pg.draw.line(s, color, (cx-9,cy), (cx+9,cy), 3)
        if delta > 0:
            pg.draw.line(s, color, (cx,cy-9), (cx,cy+9), 3)
    rail = pg.Rect(x+28, y+124, width-56, 6)
    knob = rail.x + round(rail.width * (value-low) / (high-low))
    box(s, *rail, BORDER, 3)
    if knob > rail.x:
        box(s, rail.x, rail.y, knob-rail.x, rail.height, MINT, 3)
    pg.draw.circle(s, MINT, (knob,rail.centery), 10)
    pg.draw.circle(s, BG, (knob,rail.centery), 4)
    view.sliders[field] = rail
    view.buttons.append((rail.inflate(28, 32), ("slider", field)))
    view.buttons.append((pg.Rect(x+85, y+40, width-170, 62), ("field", field)))


def speed_settings(view, r, car):
    s = view.canvas
    tag(s, "CEILING  /  MM/S", 442, 177, MINT)
    detail = (f"1 lap at {r.ceiling} mm/s" if r.planned_laps == 1 else
              f"{TEST_SPEEDS.start} start   ·   +{TEST_SPEEDS.step} per lap")
    text(s, detail, 441, 199, 18, TEXT, "bold")
    step = 508 // len(CEILINGS)
    for i, speed in enumerate(CEILINGS):
        chosen = speed == r.ceiling
        control(view, str(speed), 720+step*i, 176, step-9, ("ceiling", speed),
                MINT if chosen else SUB, BG if chosen else TEXT, height=47)
    box(s, 440, 237, 780, 100, BG, 10)
    runs = r.profiles.on_track(car, r.track)
    tag(s, "VEHICLE PROFILE   /   THIS TRACK", 458, 250, MUTED)
    if not runs:
        text(s, "No speed tests on this layout yet." if car else "Select a vehicle to see its profile.",
             457, 282, 19, TEXT, "bold")
        return
    laps = [row for run in runs for row in run["laps"]]
    best = max((row["target_mm_s"] for row in laps if near_target(row)), default=None)
    text(s, f"Best within 5% of target    {best or '—'} mm/s", 457, 276, 19, TEXT, "bold")
    for i, goal in enumerate(GOALS):
        hits = sum(row["target_mm_s"] == goal and near_target(row) for row in laps)
        x = 914 + i*147
        tag(s, f"{goal} MM/S", x, 250)
        text(s, f"{hits} lap" + ("s" if hits != 1 else ""), x, 275, 18, MINT if hits else MUTED, "bold")
    last = runs[-1]
    end = last.get("interrupted")
    at = end.get("target_mm_s") if isinstance(end, dict) else last.get("ceiling")
    text(s, f"Last target {at} mm/s   ·   {last['result']}", 457, 306, 16, AMBER if end else MUTED, limit=747)


def lobby(view, c, p):
    s, r, d = view.canvas, c.race, p.drive
    box(s, 413, 98, 835, 419, CARD)
    text(s, "Run settings", 440, 119, 28, TEXT, "bold")
    car = d.vehicle if d else c.cars[p.cursor] if c.cars else None
    for i, label in enumerate(MODES):
        selected = label == r.mode
        control(view, label, 684+182*i, 117, 172, None if selected else ("mode", label),
                MINT if selected else SUB, BG if selected else TEXT, height=38)
    if r.collecting:
        setting(view, r, 440, "collect_speed", "TARGET SPEED  /  MM/S")
        box(s, 841, 178, 379, 153, BG, 10)
        tag(s, "ONE VEHICLE   /   CONSTANT SPEED", 860, 192, MINT)
        text(s, "Record until you stop", 859, 218, 23, TEXT, "bold")
        text(s, "No lap target or curve assist.", 859, 255, 18, TEXT)
        text(s, f"Stay with the car. {MAX_SECONDS//60} min maximum.", 859, 286, 17, AMBER)
    elif r.progressive:
        speed_settings(view, r, car)
    else:
        control(view, "Restore defaults", 790, 448, 176, "defaults")
        setting(view, r, 440, "laps", "LAPS PER CAR")
        setting(view, r, 841, "speed", "SPEED  /  MM/S")
    ready = d and d.ready and not (d.closing or d.lost or d.need_stop)
    if car:
        icon = pg.transform.rotate(vehicle_icon(PAINT[p.cursor%6], car.truck, 18 if car.truck else 23), -90)
        s.blit(icon, icon.get_rect(center=(480,382)))
        text(s, f"P{p.number}   {car.name}", 539, 353, 21, COLORS[p.number-1], "bold", limit=300)
        if r.single_vehicle:
            tag(s, car.tag, 860, 358, MUTED)
        if d:
            info = "Connected" if ready else d.label
            t = d.telemetry
            if t.mv:
                info += f"    {t.mv/1000:.2f} V"
            if t.firmware:
                info += f"    FW {t.firmware}"
        else:
            info = "Already connected" if c.owner(car) else "Ready to connect"
        text(s, info, 539, 385, 16, MUTED, limit=325)
    else:
        text(s, "Scanning for vehicles…" if c.scanner else "Find a vehicle", 441, 352, 21, TEXT, "bold")
        text(s, "Wake the car and remove it from the charger.", 441, 384, 17, MUTED)
    count = len(r.drivers)
    tag(s, f"{count} CONNECTED", 1107, 354, MINT if count else MUTED)
    status = f"{len(r.track.tiles)} pieces confirmed"
    text(s, status, 1219, 384, 17, MUTED, right=True)
    box(s, 440, 423, 780, 1, BORDER, 0)
    if d:
        control(view, f"Release P{p.number}", 440, 448, 162, "release", enabled=not d.closing)
    elif car:
        control(view, f"Connect P{p.number}", 440, 448, 162, "connect",
                enabled=not c.scanner and not c.owner(car) and not car.charging and not (r.single_vehicle and count))
    else:
        control(view, "Find cars", 440, 448, 162, "scan", enabled=not c.scanner)
    control(view, "Track map", 615, 448, 162, "track", enabled=c.stopped)
    review = (count == 1 and bool(d) if r.single_vehicle else count > 0) and all(
        q.drive.ready and not (q.drive.armed or q.drive.closing or q.drive.need_stop or q.drive.lost)
        for q in r.drivers)
    control(view, "Review run", 1015, 448, 205, "prepare", MINT, BG, enabled=review)


def review(view, c):
    s, r = view.canvas, c.mapper
    scan = r.phase == "Scan setup"
    cars = [c.players[r.scout-1]] if scan else r.drivers
    box(s, 413, 98, 835, 419, CARD)
    text(s, "Review track scan" if scan else "Review calibration", 440, 120, 28, TEXT, "bold")
    tag(s, "MOTORS DISARMED", 1080, 128, MINT)
    box(s, 440, 171, 780, 1, BORDER, 0)
    if scan:
        plan = "1 scan lap    /    300 to 180 mm/s"
    elif r.collecting:
        plan = f"Data collection    /    {r.collect_speed} mm/s"
    elif r.progressive:
        plan = (f"1 lap at {r.ceiling} mm/s" if r.planned_laps == 1 else
                f"{TEST_SPEEDS.start} → {r.ceiling} mm/s    /    +{TEST_SPEEDS.step} per lap")
    else:
        plan = f"{r.laps} lap{'s' if r.laps != 1 else ''} per car    /    {r.speed} mm/s"
    text(s, plan, 440, 192, 23, MINT, "bold")
    for i, q in enumerate(cars):
        y = 247 + i*39
        tag(s, f"P{q.number}", 442, y+3, COLORS[q.number-1])
        text(s, q.drive.vehicle.name, 490, y, 19, TEXT, "bold", limit=260)
    if not scan:
        from .map_view import draw_map
        draw_map(s, pg.Rect(829,182,390,225), r.track.tiles)
        if r.single_vehicle:
            detail = (f"NO CURVE ASSIST   /   {MAX_SECONDS//60} MIN MAX" if r.collecting
                      else f"{r.planned_laps} VERIFIED LAP{'S' if r.planned_laps > 1 else ''}")
            tag(s, detail, 441, 290, MINT)
            text(s, "Place only this vehicle at the stripe.", 440, 320, 18, TEXT)
            text(s, "Clear the track and the space around it.", 440, 349, 18, TEXT)
            text(s, "Stop if it slides or misses the track.", 440, 378, 18, AMBER)
        text(s, "Cars keep moving when you switch apps.", 440, 400, 16, AMBER, "bold")
    else:
        battery = cars[0].drive.telemetry
        voltage = f"{battery.mv/1000:.2f} V" if battery.mv is not None else "Unknown"
        tag(s, f"BATTERY   {voltage}", 441, 297, AMBER if battery.battery_low else MUTED)
        if battery.battery_low:
            text(s, "Low battery reported", 440, 332, 20, AMBER, "bold")
            text(s, "Recharge or choose a charged scout.", 440, 363, 18, TEXT)
        tag(s, "BEFORE MOVING", 862, 208, AMBER)
        lines = ["Only the scout on the track.", "Place it just before the stripe.",
                 "It will stop after the scan."]
        for i, line in enumerate(lines):
            text(s, line, 862, 250+i*35, 18, TEXT)
    box(s, 440, 423, 780, 1, BORDER, 0)
    # The start button must never overlap the previous Review or Map button.
    control(view, "Back", 440, 448, 124, "back")
    control(view, "Start scan" if scan else "Start run", 798, 448, 192,
            "start_scan" if scan else "start_run", AMBER, BG)
    text(s, "Starts movement", 1007, 460, 17, AMBER, "bold")
