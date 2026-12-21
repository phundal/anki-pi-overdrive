"""All driver inputs and vehicle feedback on one TV panel."""
from .display import (AMBER, BG, BORDER, CARD, COLORS, DIM, MINT, MUTED, RED, SUB, TEXT,
                      box, prompt, tag, text)


def trigger_bar(s, x, y, value, hue):
    box(s, x, y, 53, 5, BORDER, 2)
    if value:
        box(s, x, y, max(2, round(53*value)), 5, hue, 2)
    text(s, f"{value:.0%}", x+50, y-24, 16, hue if value else MUTED, "mono", right=True)


def panel(view, c, now):
    s = view.canvas
    box(s, 413, 98, 835, 419, CARD)
    text(s, "Driver check", 437, 118, 26, TEXT, "bold")
    check = c.check
    drivers = [p for p in c.players if p.drive]
    if c.checking:
        saving = not getattr(c.trace, "failed", False)
        tag(s, f"RECORDING   {now-check.start:.1f}s" if saving else "LOG INTERRUPTED", 639, 126,
            MINT if saving else RED)
        view.button("End & stop all", 1060, 113, 164, "stop", "#48272d", "#ffaaa2")
    else:
        count = len(drivers)
        tag(s, f"{count} VEHICLE" + ("S" if count != 1 else "") + " SELECTED", 639, 126)
        if c.stopped:
            view.button("Track map", 960, 113, 117, "track", SUB, MINT)
            if drivers:
                view.button("Start check", 1088, 113, 136, "check_start", MINT, BG)
    for x, label in ((438, "DRIVER"), (628, "R2"), (696, "L2"), (762, "SENT / READ"),
                     (900, "BRAKES"), (989, "LANES"), (1064, "FIXES"), (1146, "MAX GAP")):
        tag(s, label, x, 172)
    for i, p in enumerate(c.players):
        y = 198 + 65*i
        d = p.drive
        hue = COLORS[i] if p.pad else DIM
        box(s, 430, y, 801, 59, SUB if p == c.focus else BG, 8)
        text(s, f"P{i+1}", 439, y+17, 18, hue, "bold")
        if not p.pad:
            text(s, "Connect a controller via USB", 480, y+17, 18, DIM)
            continue
        trigger_bar(s, 615, y+39, p.gas, hue)
        trigger_bar(s, 683, y+39, p.brake, RED)
        if not d:
            text(s, "Select vehicle", 480, y+17, 17, MUTED)
            continue
        stats = check.drivers.get(d.vehicle.tag) if check else None
        text(s, d.vehicle.name, 480, y+7, 17, TEXT, "bold", limit=126)
        text(s, d.label, 480, y+31, 15, hue, limit=124)
        t = d.telemetry
        speed = t.measured if t.last_speed and now-t.last_speed < 1.5 else "—"
        sent = stats.target if c.checking and stats else "—"
        text(s, f"{sent} / {speed}", 874, y+18, 17, TEXT, "mono", right=True)
        if stats and stats.player.startswith(f"P{p.number} "):
            text(s, stats.brakes, 941, y+18, 18, TEXT, "mono", right=True)
            text(s, f"{stats.lane_matches}/{stats.lanes}", 1033, y+18, 17, TEXT, "mono", right=True)
            text(s, stats.telemetry.reports, 1114, y+18, 17, TEXT, "mono", right=True)
            gap = stats.gap(now)
            text(s, f"{gap:.2f}s" if stats.speeds else "—", 1211, y+18, 17,
                 AMBER if gap >= 1.5 else TEXT, "mono", right=True)
    if check:
        reporting = sum(d.joint_reports > 0 for d in check.drivers.values())
        losses = sum(d.losses for d in check.drivers.values())
        label = "Live" if c.checking else "Last check"
        stops = "" if c.checking else f"   ·   Stops sent {len(check.stops_written)}/{len(check.drivers)}"
        text(s, f"{label}   ·   All on throttle {check.joint_time(now):.1f}s   ·   "
             f"Reporting {reporting}/{len(check.drivers)}   ·   Link losses {losses}{stops}",
             438, 471, 18, RED if losses else MINT, "bold", limit=784)
    else:
        text(s, "Test one driver, then two, then four. Compare the checks in Reports.", 438, 471, 18, MUTED)


def instructions(view, c, warning):
    if warning:
        hint = c.message
    elif c.checking:
        if any(p.drive and not p.drive.armed for p in c.players):
            hint = "Each driver releases both triggers and presses Cross to arm. Use Enter for keyboard practice."
        else:
            hint = "Test braking and both lane directions with room to move. Lanes shows observed / sent."
    elif not c.stopped:
        hint = "Press Options or Space to stop all drivers before starting a check."
    elif c.scanner:
        hint = "Scanning for vehicles…"
    elif not c.cars:
        hint = "Wake all test vehicles and press Triangle or S. Connect one to begin."
    elif not any(p.pad for p in c.players):
        hint = "Connect a PS4 controller by USB before choosing a vehicle."
    elif not any(p.drive for p in c.players):
        hint = "Use Up / Down and Cross to connect one vehicle. Use Enter for keyboard practice."
    else:
        hint = "Connect each test vehicle. Start check records inputs and reports. It leaves all motors disarmed."
    prompt(view.canvas, hint, 52, 686, 20, AMBER if warning else TEXT, "bold", limit=1175)
    if c.checking:
        controls = ("Up  Gas     Down  Brake     Left / Right  Lane     Space  End check and stop all" if c.keyboard
                    else "R2  Gas     L2  Brake     D-pad  Lane     Options / Space  End check and stop all")
    else:
        controls = ("Enter  Connect     Backspace  Release     C  Start check     D  Free drive" if c.keyboard
                    else "Cross  Connect     Circle  Release     L1 / C  Start check     R1 / D  Free drive")
    prompt(view.canvas, controls, 34, 751, 18, MUTED, limit=1030)
    text(view.canvas, "Esc / Share   Home", 1246, 751, 18, MUTED, right=True)
