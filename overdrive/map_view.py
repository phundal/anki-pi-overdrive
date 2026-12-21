"""Render the same measured circuit for the TV and for saved-session reviews."""
from __future__ import annotations

from functools import lru_cache

import pygame as pg

from .display import BG, CARD, SUB, BORDER, TEXT, MUTED, DIM, MINT, AMBER, RED, COLORS
from .display import box, text, tag, font, emblem, lane_label, SIZE
from .protocol import CRAWL_SPEED, LINEUP_SPEED, TURBO_SPEED
from .track import BUMPER_SETTINGS, Circuit


def centered(s, value, xy, size, color, style="bold"):
    glyph = font(size, style).render(str(value), True, color)
    s.blit(glyph, glyph.get_rect(center=xy))


START_COLORS = {"Red": RED, "Yellow": "#ffdf49", "Green": "#46ef88"}


def start_lights(s, signal):
    """Exactly one lamp is lit. Only the Racing phase can show green."""
    box(s, 590, 282, 260, 78, BG, 23)
    box(s, 590, 282, 260, 78, BORDER, 23, 2)
    for i, (name, hue) in enumerate(START_COLORS.items()):
        center = (642 + i*78, 321)
        color = hue if signal == name else SUB
        pg.draw.circle(s, BORDER, center, 31)
        pg.draw.circle(s, color, center, 26)


@lru_cache(maxsize=12)
def background(tiles, width, height):
    """Supersample only when the layout changes."""
    path = Circuit.layout(tiles)
    x, y = zip(*[p[:2] for p in path])
    cx, cy = (max(x)+min(x))/2, (max(y)+min(y))/2
    scale = min((width-65)/(max(x)-min(x)+.9), (height-46)/(max(y)-min(y)+.84))
    def point(xy):
        return round(width/2+(xy[0]-cx)*scale), round(height/2+(xy[1]-cy)*scale)

    def px(i, f, off=0):
        a, b = point(Circuit.coordinate(path[i], f, off))
        return a*2, b*2

    s = pg.Surface((2*width,2*height))
    s.fill(CARD)
    for a in range(20,2*width,40):
        for b in range(20,2*height,40):
            pg.draw.circle(s, "#29313c", (a,b), 1)
    for i in range(len(path)):
        for edge, base in ((.274, "#89949f"), (.255, "#172029"), (.237, "#354556")):
            outer = [px(i, j/48, edge) for j in range(49)]
            inner = [px(i, j/48, -edge) for j in range(48,-1,-1)]
            pg.draw.polygon(s, base, outer+inner)
        for off in (-.118,0,.118):
            for n in range(0,46,6):
                pg.draw.line(s, "#8091a4", px(i,n/48,off), px(i,(n+3)/48,off), 2)
        pg.draw.line(s, "#182330", px(i,0,-.27), px(i,0,.27), 4)
        if i:
            # A forward arrow at each tile makes the direction unambiguous.
            pg.draw.polygon(s, MINT, [px(i,.58),px(i,.45,-.045),px(i,.49),px(i,.45,.045)])
    for i in range(2):
        for j in range(8):
            f = 340/560 + (i-1)*.048
            o = (j-4)*.059
            pg.draw.polygon(s, TEXT if (i+j)%2 else BG,
                            [px(0,f,o), px(0,f+.048,o), px(0,f+.048,o+.059), px(0,f,o+.059)])
    canvas = pg.transform.smoothscale(s, (width,height))
    outside = 1 if next((t.kind for t in tiles if t.kind in ("L","R")), "L") == "L" else -1
    for i, tile in enumerate(tiles):
        side = outside
        if tile.kind in ("L","R"):
            side = 1 if tile.kind=="L" else -1
        pos = point(Circuit.coordinate(path[i],.5,side*.375))
        label = str(tile.piece) if i else "START  34/33"
        centered(canvas, label, pos, 15 if scale>85 else 12, TEXT if i else MINT, "mono")
    return canvas, point


def draw_map(s, rect, tiles, markers=(), grid=False):
    if not tiles:
        centered(s, "Waiting for the stripe", rect.center, 20, MUTED)
        return
    chart, project = background(tuple(tiles), rect.width, rect.height)
    s.blit(chart, rect)
    placed = []
    for number, xy, stale in markers:
        col = DIM if stale else COLORS[number-1]
        a,b = project(xy)
        a,b = a+rect.x,b+rect.y
        # Keep labels legible when several drivers occupy one stretch.
        origin = (a,b)
        while any((a-x)**2+(b-y)**2 < (18 if grid else 22)**2 for x,y in placed):
            if grid:
                a -= 21
            else:
                b += 24 if origin[1]<rect.centery else -24
        placed.append((a,b))
        pg.draw.line(s, col, origin, (a,b), 2)
        pg.draw.circle(s, BG, (a,b), 10 if grid else 13)
        pg.draw.circle(s, col, (a,b), 9 if grid else 11)
        centered(s, number, (a,b), 13 if grid else 15, BG)


def bumper_controls(view, race, p, y):
    from .calibration_view import control
    value = race.bumper(p)
    enabled = race.can_adjust_bumper(p)
    tag(view.canvas, f"P{p.number}  /  NEXT LINEUP", 1040, y, COLORS[p.number-1])
    text(view.canvas, f"Brake offset   {value} mm", 1040, y+24, 17, TEXT)
    control(view, "Earlier", 1038, y+54, 90, "earlier", height=38,
            enabled=enabled and value > BUMPER_SETTINGS[0])
    control(view, "Later", 1136, y+54, 90, "later", height=38,
            enabled=enabled and value < BUMPER_SETTINGS[-1])


def race_panel(view, c, now):
    s = view.canvas
    r = c.mapper
    scanning = r.phase == "Scanning"
    course = None if scanning else r.track
    if scanning:
        nav = r.entries[r.scout].course
        tiles = [a for a in nav.scan if a.kind != "A"]
    else:
        tiles = course.tiles
    box(s, 413, 98, 835, 419, CARD)
    lobby = not c.calibrate and r.phase == "Lobby"
    label = "TRACK MAP"
    if lobby:
        label = "SHARED TRACK   /   " + ("TWO DRIVERS" if r.pair else r.method.upper())
    if r.retry:
        label = "TRACK SAVED   /   TWO DRIVERS"
    tag(s, "LIVE SCAN" if scanning else label, 440, 121, MINT)
    detail = f"{len(tiles)} PIECES"
    if r.phase in ("Formation", "Quick lineup"):
        detail = f"LINEUP {LINEUP_SPEED}  ·  APPROACH {CRAWL_SPEED} MM/S   /   {detail}"
    elif not scanning and not c.calibrate:
        boost = f"  ·  TURBO {TURBO_SPEED}" if c.turbo_seconds else ""
        detail = f"NORMAL {c.speed_limit}{boost} MM/S   /   {detail}"
    text(s, detail, 1219, 121, 16, MUTED, "mono", right=True)
    markers = []
    if scanning and tiles:
        # The last verified exit is the only known point on a partial map.
        end = Circuit.layout(tiles)[-1]
        markers.append((r.scout, Circuit.coordinate(end, 1), False))
    if course:
        for q in r.drivers:
            entry = r.entries.get(q.number)
            if not entry or not q.drive:
                continue
            t = q.drive.telemetry
            loc = entry.course.marker(t, now)
            on_grid = (r.phase in ("Lineup","Countdown") or entry.arrived and r.phase in ("Formation", "Quick lineup")
                       or r.phase == "Racing" and not loc and not q.drive.started and now-r.since < 1.5)
            if on_grid:
                if entry.lane is None:
                    continue
                # Draw the parked marker behind the near edge of the stripe.
                xy = course.point(0, 340/560-.048-.07, (entry.lane-1.5)*.118)
                stale = not entry.confirmed and r.phase=="Lineup"
            elif loc:
                i, f, stale = loc
                xy = course.location(i, f, (t.lateral.display_mm(now) or 0)/380)
            else:
                continue
            markers.append((q.number, xy, stale))
    green = r.phase == "Racing" and now-r.since < 1.5
    draw_map(s, pg.Rect(433,144,575,282 if r.retry else 354), tiles, markers,
             green or r.phase in ("Lineup","Countdown"))
    if r.phase == "Countdown" or green:
        start_lights(s, r.signal(now))
    box(s, 1017, 161, 1, 319, BORDER, 0)
    p = c.players[r.scout-1] if scanning else c.focus
    if r.phase in ("Sampling", "Complete") and p.number not in r.entries:
        p = c.players[r.roster[0]-1]
    d = p.drive
    t = d.telemetry if d else None
    hue = COLORS[p.number-1]
    if lobby:
        from .calibration_view import control
        if r.retry:
            tag(s, "RACE STOPPED", 1040, 170, AMBER)
            text(s, "Try again", 1040, 200, 27, TEXT, "bold")
            text(s, "Same track and cars", 1040, 241, 17, MINT)
            for i, driver in enumerate(r.drivers):
                ready = driver.number in r.entries
                label = "Ready" if ready else "Waiting"
                text(s, f"P{driver.number}    {label}", 1040, 296+34*i, 19, MINT if ready else MUTED)
            control(view, "Return to lobby", 1038, 437, 188, "stop")
            box(s, 440, 434, 560, 64, BG, 10)
            text(s, r.retry_reason, 454, 453, 17, AMBER, "bold", limit=532)
            return
        tag(s, "RACE START", 1040, 170, MINT)
        if r.pair:
            text(s, "Formation lap", 1040, 201, 21, TEXT, "bold")
            text(s, "Lanes 2 and 3", 1040, 235, 18, MINT)
            text(s, "Random draw", 1040, 259, 17, MUTED)
            text(s, "Automatic lineup", 1040, 282, 17, MUTED)
        else:
            for i, name in enumerate(("Quick Lineup", "Formation Lap")):
                chosen = name == r.method
                control(view, name, 1038, 205+54*i, 188, None if chosen else "lineup",
                        MINT if chosen else SUB, BG if chosen else TEXT, enabled=chosen or not r.entries)
        if d:
            bumper_controls(view, r, p, 323)
        else:
            tag(s, "LAYOUT CHANGED?", 1040, 355)
            text(s, "Use one scout.", 1040, 383, 17, MUTED)
        control(view, "Rescan track", 1038, 437, 188, "map", enabled=bool(
            d and d.ready and not d.closing and not r.entries))
        return
    recording = c.calibrate and r.collection is not None
    tag(s, f"P{p.number}  /  " + ("RECORDING" if recording else r.phase.upper()), 1040, 170, hue)
    text(s, d.vehicle.name if d else "Choose car", 1040, 199, 21, TEXT, "bold", limit=190)
    if r.phase == "Countdown":
        title, detail = r.count(), "Ready" if r.signal(now) == "Red" else "Set"
        hue = START_COLORS[r.signal(now)]
    elif r.phase == "Finished":
        title, detail = f"P{r.winner}", "Winner"
    elif r.phase == "Review":
        title, detail = "?", "Check finish"
    elif r.phase == "Racing" and now-r.since<1.5:
        title, detail = "GO", "Take control"
        hue = START_COLORS["Green"]
    elif p.number in r.entries:
        e = r.entries[p.number]
        if r.phase in ("Sampling", "Complete"):
            if r.collection:
                title, detail = r.collect_speed, "Target mm/s"
                count = r.collection.crossings
                text(s, f"{count} candidate lap" + ("" if count == 1 else "s"), 1040, 349, 17, MINT)
            elif r.progressive:
                title = r.test.target if r.test else r.ceiling
                detail = "Target mm/s" if r.test else "Final target mm/s"
                text(s, f"{e.laps} / {r.planned_laps} verified lap{'s' if r.planned_laps > 1 else ''}",
                     1040, 349, 17, MINT)
            else:
                title, detail = f"{e.laps}/{r.laps}", "Detected laps"
                text(s, f"Observer marks   {len(r.marks[p.number])}", 1040, 349, 17, MUTED)
        elif r.phase == "Racing":
            title, detail = f"{e.laps}/{r.laps}", "Laps complete"
        elif r.phase in ("Formation","Quick lineup","Lineup"):
            lane = e.assigned if e.assigned is not None else e.lane
            title, detail = lane+1 if lane is not None else "–", "Grid lane"
        else:
            title, detail = len(tiles), "Tiles scanned"
    else:
        title, detail = len(tiles), "Verified tiles"
    text(s, title, 1038, 239, 77, hue, "big", limit=182)
    text(s, detail, 1040, 321, 18, MUTED)
    if r.phase == "Lineup" and not r.pair and d and r.settled():
        bumper_controls(view, r, p, 370)
        return
    if t:
        speed = t.measured if t.last_speed and now-t.last_speed<1.5 else None
        text(s, "–" if speed is None else speed, 1040, 389, 28, TEXT, "bold")
        tag(s, "MM/S", 1129, 399)
        position = lane_label(t, now) if r.phase in ("Racing", "Sampling") else ""
        fixes = r.collection.fixes if recording else t.reports
        text(s, position or f"{fixes} FIXES", 1040, 434, 15, MINT if position else MUTED, "mono", limit=192)
        if position:
            text(s, f"{fixes} FIXES", 1040, 454, 12, MUTED, "mono")
    if any(m[2] for m in markers) and r.phase in ("Racing","Formation","Quick lineup","Sampling"):
        tag(s, "GRAY = LAST KNOWN", 1040, 470, AMBER)
    elif p.number in r.entries and r.entries[p.number].recovered:
        tag(s, f"{r.entries[p.number].recovered} RECOVERED", 1040, 470, AMBER)


def review_surface(replay):
    if not replay.track:
        raise ValueError("No closed circuit in this recording.")
    pg.font.init()
    canvas = pg.Surface(SIZE)
    canvas.fill(BG)
    emblem(canvas)
    text(canvas, "TRACKSIDE", 90, 23, 29, TEXT, "bold")
    tag(canvas, " /  SESSION REVIEW", 267, 31)
    text(canvas, replay.name, 1240, 26, 21, MINT, "bold", right=True)
    box(canvas, 32, 82, 1216, 1, BORDER, 0)
    box(canvas, 32, 107, 737, 568, CARD)
    tag(canvas, "RECONSTRUCTED CIRCUIT", 60, 134, MINT)
    text(canvas, f"{len(replay.track.tiles)} physical pieces", 60, 164, 30, TEXT, "bold")
    draw_map(canvas, pg.Rect(48,213,705,391), replay.track.tiles)
    text(canvas, replay.track.description, 60, 629, 18, MUTED, "mono", limit=676)
    box(canvas, 788, 107, 460, 568, CARD)
    collecting = replay.collection_only
    tag(canvas, "DATA COLLECTION" if collecting else "CIRCUIT EVIDENCE", 816, 134, MINT)
    heading = f"{len(replay.passes)} supported"
    events = [(p.at,p.evidence) for p in replay.passes]
    if collecting:
        labels = {"mark":"Observer mark", "candidate":"Candidate lap",
                  "would_assist":"Would assist", "would_stop":"Would stop"}
        events = [(row["at_s"], labels[row["event"]]) for trial in replay.trials
                  for row in trial.readings if row["event"] in labels]
        candidates = sum(kind == "Candidate lap" for _, kind in events)
        heading = f"{candidates} candidate lap" + ("" if candidates == 1 else "s")
    text(canvas, heading, 816, 164, 30, TEXT, "bold")
    for msg in replay.reviews:
        stamp, reason = msg.split("s · ",1)
        events.append((float(stamp), "Review only"))
    tag(canvas, "TIME" if collecting else "LINE TIME", 817, 232)
    tag(canvas, "EVENT" if collecting else "CROSSING EVIDENCE", 950, 232)
    for i,(at,kind) in enumerate(sorted(events)[:7]):
        y = 271+i*50
        box(canvas, 816, y-10, 400, 1, BORDER, 0)
        text(canvas, f"{at:.3f}s", 816, y, 17, MUTED, "mono")
        warning = kind == "Review only" or kind.startswith("Would")
        text(canvas, kind.capitalize(), 950, y, 19, AMBER if warning else TEXT, "bold", limit=267)
    note = "Unscored events from the recording." if collecting else "Elapsed time at the 34/33 boundary."
    text(canvas, note if len(events)<=7 else "First seven events shown.", 816, 630, 17, MUTED)
    box(canvas, 32, 695, 1216, 72, SUB)
    flags = sum(kind.startswith("Would") for _, kind in events) if collecting else len(replay.reviews)
    metrics = (f"{sum(replay.counts.values())} optical reports", f"{replay.boundaries} transitions",
               f"{replay.counts.get(33,0)} stripe readings", f"{flags} for review")
    for i,value in enumerate(metrics):
        text(canvas, value, 60+301*i, 718, 20, TEXT, "bold")
    return canvas


def save_review(replay, destination):
    pg.image.save(review_surface(replay), str(destination))
