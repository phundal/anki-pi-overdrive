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
        mode = "Race" if console.race else "Drive test"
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
                hit = None
                if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                    hit = view.hit(event.pos, viewport)
                if hit == "tv" or (event.type == pg.KEYDOWN and event.key == pg.K_f):
                    console.stop_all("Display changed. Re-arm when ready.")
                    fullscreen = not fullscreen
                    screen = open_screen()
                elif hit == "scan":
                    console.scan()
                elif hit == "stop":
                    console.stop_all()
                elif isinstance(hit, tuple):
                    action, index = hit
                    if action == "focus":
                        console.focus = console.players[index]
                    elif not console.focus.drive and index < len(console.cars):
                        console.focus.cursor = index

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


def main():
    parser = argparse.ArgumentParser(prog="Trackside", description="Trackside · Overdrive vehicle diagnostics")
    parser.add_argument("--demo", action="store_true", help="use simulated vehicles only, keyboard in P1")
    parser.add_argument("--pads-only", action="store_true", help="free P1 for a controller in demo mode")
    parser.add_argument("--race", action="store_true", help="run an automatic formation lap and line start")
    parser.add_argument("--laps", type=int, default=5, help="number of scored laps in race mode (default 5)")
    parser.add_argument("--scan", action="store_true", help="list nearby vehicles and exit without connecting")
    parser.add_argument("--log", type=Path, help="new CSV file for a drive test (default for live tests: logs/)")
    parser.add_argument("--report", type=Path, help="summarize a saved drive test without using Bluetooth")
    parser.add_argument("--map-output", type=Path, help="save a PNG of the best reconstructed track with --report")
    parser.add_argument("--fullscreen", action="store_true", help="open full screen")
    parser.add_argument("--display", type=int, default=0, help="screen number, starting at 0")
    args = parser.parse_args()
    if args.map_output and not args.report:
        parser.error("--map-output needs --report and a Trackside CSV.")
    if args.laps < 1:
        parser.error("Choose at least one scored lap.")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        if args.report:
            print(summarize(args.report))
            from .replay import reconstruct
            sessions = reconstruct(args.report)
            for session in sessions.values():
                print(session.summary())
            if args.map_output:
                from .map_view import save_review
                best = max((s for s in sessions.values() if s.track), key=lambda s: len(s.passes), default=None)
                if best is None:
                    raise ValueError("No complete track to draw.")
                if args.map_output.suffix.lower() != ".png" or args.map_output.exists():
                    raise ValueError("Choose a new .png output file.")
                save_review(best, args.map_output)
            return 0
        if args.scan:
            return asyncio.run(list_vehicles(args.demo))
        context = Recorder(args.log, args.demo) if args.log or not args.demo else nullcontext()
        with context as trace:
            console = Console(args.demo, trace, pads_only=args.pads_only, race=args.race, laps=args.laps)
            return asyncio.run(window(console, args.fullscreen, args.display))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Trackside could not continue. {exc or type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
