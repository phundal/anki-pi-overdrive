"""Run on the Mac main thread so SDL and Core Bluetooth can share its event loop."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from contextlib import nullcontext
from time import monotonic
from pathlib import Path

from . import discovery, simulator
from .calibration import DEFAULT_LAPS, DEFAULT_SPEED, MAX_LAPS, MIN_SPEED, MAX_SPEED
from .console import Console
from .session import Recorder, summarize

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")


async def list_vehicles(demo):
    cars = simulator.fleet() if demo else await discovery.scan()
    if demo:
        print("SIMULATOR")
    print(f"{len(cars)} vehicle(s) found")
    for car in cars:
        print(f"{car.tag}  {car.name:<16} {('charging' if car.charging else '')}")
    return 0 if cars else 1


async def window(console, fullscreen=False, display=0):
    import pygame as pg
    from .display import Display, SIZE, BG, font
    from .inputs import Inputs

    inputs = None
    try:
        pg.display.init()
        pg.font.init()
        mode = "Calibration" if console.calibrate else "Race" if console.race else "Drive test"
        pg.display.set_caption(f"Trackside  /  {mode}" + ("  /  Simulator" if console.demo else ""))
        sizes = pg.display.get_desktop_sizes()
        if display not in range(len(sizes)):
            raise ValueError(f"Choose a display from 0 to {len(sizes)-1}.")

        def open_screen():
            w, h = sizes[display]
            scale = min(1.0, w / (SIZE[0]+32), h / (SIZE[1]+110))
            size = (round(SIZE[0]*scale), round(SIZE[1]*scale))
            return pg.display.set_mode((w, h) if fullscreen else size,
                                       pg.FULLSCREEN if fullscreen else pg.RESIZABLE, display=display)

        screen = open_screen()
        viewport = pg.Rect((0, 0), SIZE).fit(screen.get_rect())
        view = Display()
        inputs = Inputs(console)
        if console.keyboard:
            console.choose(console.players[0])

        running = True
        while running:
            start = monotonic()
            events = pg.event.get()
            # SDL's event pump refreshes the axes. Sample them before deciding
            # whether a Cross press is eligible to arm this frame.
            inputs.sample()
            for event in events:
                if event.type == pg.QUIT or (event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE):
                    running = False
                    break
                inputs.event(event)
                hit = inputs.pointer(event, view, viewport)
                if hit == "tv" or (event.type == pg.KEYDOWN and event.key == pg.K_f):
                    console.stop_all("Display changed. Re-arm when ready.")
                    fullscreen = not fullscreen
                    screen = open_screen()
                elif hit in ("calibrate", "switch_source"):
                    # Start a separate recorder so a simulation never ends
                    # up in a hardware CSV. No mode changes during motion.
                    if console.calibrate and console.race.phase != "Lobby":
                        continue
                    if console.scanner or any(p.drive and (not console.demo or p.drive.armed
                                                          or p.drive.need_stop) for p in console.players):
                        console.tell("Stop and release vehicles before switching modes.", True)
                    else:
                        return hit

            if not running:
                break
            console.poll()
            frame = view.draw(console)
            viewport = frame.get_rect().fit(screen.get_rect())
            screen.fill(BG)
            if viewport.width and viewport.height:
                if viewport.size != SIZE:
                    frame = pg.transform.smoothscale(frame, viewport.size)
                screen.blit(frame, viewport)
            pg.display.flip()
            await asyncio.sleep(max(0.001, 1/60 - (monotonic() - start)))
    finally:
        try:
            await console.shutdown()
        finally:
            if inputs:
                inputs.close()
            font.cache_clear()
            pg.quit()
    return 0


def report(path, output=None, image=None):
    from .analysis import write_analysis
    from .replay import reconstruct
    sessions = reconstruct(path)
    summary = "\n".join([summarize(path), *(s.summary() for s in sessions.values())])
    print(summary)
    best = max((s for s in sessions.values() if s.track), key=lambda s: len(s.passes), default=None)
    if output:
        write_analysis(output, sessions, summary)
        print(f"Saved summary.txt, attempts.csv, laps.csv and sections.csv in {output}")
        if best and not image:
            image = output / "track.png"
    if image:
        from .map_view import save_review
        if best is None:
            raise ValueError("No complete track to draw.")
        if image.suffix.lower() != ".png" or image.exists():
            raise ValueError("Choose a new .png output file.")
        save_review(best, image)
        print(f"Saved map at {image}")
    return 0


def main():
    parser = argparse.ArgumentParser(prog="Trackside", description="Trackside · Overdrive vehicle diagnostics")
    parser.add_argument("--demo", action="store_true", help="use simulated vehicles only, keyboard in P1")
    parser.add_argument("--pads-only", action="store_true", help="free P1 for a controller in demo mode")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--race", action="store_true", help="run an automatic formation lap and line start")
    modes.add_argument("--calibrate", action="store_true", help="supervised fixed-speed runs with observer marks")
    parser.add_argument("--speed", type=int, help="calibration speed in mm/s (200–300, default 300)")
    parser.add_argument("--laps", type=int, default=DEFAULT_LAPS, help="race or calibration lap target (default 5)")
    parser.add_argument("--scan", action="store_true", help="list nearby vehicles and exit without connecting")
    parser.add_argument("--log", type=Path, help="new CSV file for a drive test (default for live tests: logs/)")
    parser.add_argument("--report", type=Path, help="summarize a saved drive test without using Bluetooth")
    parser.add_argument("--map-output", type=Path, help="save a PNG of the best reconstructed track with --report")
    parser.add_argument("--analysis-output", type=Path, help="export lap and section data to a new folder with --report")
    parser.add_argument("--fullscreen", action="store_true", help="open full screen")
    parser.add_argument("--display", type=int, default=0, help="screen number, starting at 0")
    args = parser.parse_args()
    if (args.map_output or args.analysis_output) and not args.report:
        parser.error("Output options need --report and a Trackside CSV.")
    if args.speed is not None and not args.calibrate:
        parser.error("--speed applies to --calibrate only.")
    if args.calibrate and (args.laps > MAX_LAPS or args.speed is not None and not MIN_SPEED <= args.speed <= MAX_SPEED):
        parser.error("Use 1–20 laps and 200–300 mm/s to calibrate.")
    if args.laps < 1:
        parser.error("Choose at least one scored lap.")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        if args.report:
            return report(args.report, args.analysis_output, args.map_output)
        if args.scan:
            return asyncio.run(list_vehicles(args.demo))
        while True:
            context = Recorder(args.log, args.demo) if args.log or not args.demo or args.calibrate else nullcontext()
            with context as trace:
                console = Console(args.demo, trace, pads_only=args.pads_only, race=args.race, laps=args.laps,
                                  calibrate=args.calibrate, speed=args.speed or DEFAULT_SPEED)
                status = asyncio.run(window(console, args.fullscreen, args.display))
            if args.calibrate:
                if trace.failed:
                    print("Recording was interrupted. Treat the exported data as incomplete.", file=sys.stderr)
                report(trace.path, trace.path.with_name(trace.path.stem + "-analysis"))
            if status not in ("calibrate", "switch_source"):
                return status
            if status == "switch_source":
                args.demo = not args.demo
                args.speed, args.laps = console.race.speed, console.race.laps
            else:
                args.laps = DEFAULT_LAPS
            args.calibrate = True
            args.log = None
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Trackside could not continue. {exc or type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
