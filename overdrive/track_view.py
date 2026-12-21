"""Shared track check before Race, Free drive and Calibration."""
import pygame as pg

from .calibration_view import control, review
from .display import BG, CARD, BORDER, TEXT, MUTED, MINT, AMBER, COLORS, box, tag, text, prompt
from .map_view import draw_map, race_panel


def panel(view, c, p, now):
    r = c.mapper
    if r.phase == "Scanning":
        race_panel(view, c, now)
        return
    if r.phase == "Scan setup":
        review(view, c)
        return
    s = view.canvas
    box(s, 413, 98, 835, 419, CARD)
    if c.track_step == "review":
        tiles = r.track.tiles
        tag(s, "NEW SCAN" if c.new_scan else "SAVED TRACK", 440, 122, MINT)
        text(s, f"{len(tiles)} PIECES", 1219, 122, 16, MUTED, "mono", right=True)
        draw_map(s, pg.Rect(428, 154, 526, 343), tiles)
        box(s, 966, 158, 1, 320, BORDER, 0)
        text(s, "Check the track", 993, 179, 26, TEXT, "bold")
        for i, line in enumerate(("Does the layout match?", "Check the start stripe", "and direction arrows.")):
            text(s, line, 994, 232 + 26*i, 18, MUTED)
        control(view, "Use this track", 993, 343, 229, "use_track", MINT, BG, enabled=c.stopped, height=52)
        control(view, "Rescan track", 993, 409, 229, "map", enabled=c.stopped, height=48)
        return

    tag(s, "TRACK SCAN", 440, 122, MINT)
    text(s, "Map the track with one vehicle", 439, 163, 30, TEXT, "bold")
    text(s, "One scan works for all drivers and modes.", 440, 210, 19, MUTED)
    box(s, 440, 253, 780, 1, BORDER, 0)
    d = p.drive
    car = d.vehicle if d else c.cars[p.cursor] if c.cars else None
    tag(s, f"SCOUT   /   P{p.number}", 440, 278, COLORS[p.number-1])
    text(s, car.name if car else "Choose a vehicle", 440, 310, 24, TEXT, "bold", limit=335)
    status = "Wake a car and find it in the garage."
    if c.scanner:
        status = "Searching for vehicles…"
    elif not p.pad:
        status = "Connect a controller to use this slot."
    elif d:
        status = d.label
    elif car:
        status = "Select a vehicle in the garage."
    text(s, status, 440, 353, 17, MUTED, limit=346)
    if d:
        control(view, "Release vehicle", 440, 399, 205, "release", enabled=not d.closing)
    elif car:
        control(view, f"Connect P{p.number}", 440, 399, 205, "connect", MINT, BG,
                enabled=bool(p.pad and not c.scanner and not c.owner(car) and not car.charging))
    else:
        control(view, "Find cars", 440, 399, 205, "scan", MINT, BG, enabled=not c.scanner)
    tag(s, "BEFORE THE SCAN", 817, 278, AMBER)
    lines = ("Place only the scout on the track,", "just before the stripe, facing forward.",
             "Review the setup before starting.")
    for i, line in enumerate(lines):
        text(s, line, 817, 310+26*i, 18, TEXT)
    ready = d and d.ready and not d.closing and not d.lost and c.stopped
    control(view, "Review scan", 817, 399, 196, "map", MINT, BG, enabled=bool(ready))
    if r.track:
        control(view, "Back to map", 1030, 399, 190, "track")


def instructions(view, c, p, warning):
    r = c.mapper
    if r.phase == "Scanning":
        hint = "Mapping the circuit. Keep clear until the scout stops. Space or Options stops the scan."
        controls = "L2  Brake     Options / Space  Stop all"
    elif r.phase == "Scan setup":
        hint = "Check the scout and clear the track. Start scan moves the vehicle."
        key = "Enter" if c.players[r.scout-1].pad == "Keyboard" else "Cross"
        controls = f"{key}  Start scan     Square / T  Cancel setup     Options / Space  Stop all"
    elif c.track_step == "review":
        hint = ("Confirm the layout and direction to continue. Rescan if either has changed."
                if c.stopped else "Wait for the scout to stop before confirming the map.")
        controls = "Enter / Cross  Use this track     T / Square  Rescan track"
    else:
        hint = ("Choose Review scan. The scout stays still until you start the scan." if p.drive else
                "Find and connect one vehicle to scan the track for everyone.")
        controls = "S / Triangle  Find cars     Up / Down  Select     Cross  Connect     T / Square  Review scan"
        if c.calibrate or c.keyboard:
            controls = "S  Find cars     Up / Down  Select     Enter  Connect     T  Review scan"
    if c.multiplayer and c.host and r.phase == "Lobby":
        controls = f"P{c.host.number}   /   " + controls
    prompt(view.canvas, c.message if warning else hint, 52, 686, 20, AMBER if warning else TEXT, "bold", limit=1175)
    prompt(view.canvas, controls, 34, 751, 18, MUTED, limit=1030)
    text(view.canvas, "Esc / Share   Home", 1246, 751, 18, MUTED, right=True)
