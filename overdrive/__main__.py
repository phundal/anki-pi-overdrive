"""Run on the Mac main thread so SDL and Core Bluetooth can share its event loop."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from time import monotonic
from pathlib import Path

from . import discovery, simulator
from .calibration import DEFAULT_LAPS, DEFAULT_SPEED, MAX_LAPS, MIN_SPEED, MAX_SPEED
from .console import Console
from .session import Recorder

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
# Keep Options and L2 available during autonomous calibration. Inputs gates
# ordinary controller actions when another window has focus.
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"


async def list_vehicles(demo):
    cars = simulator.fleet() if demo else await discovery.scan()
    if demo:
        print("SIMULATOR")
    print(f"{len(cars)} vehicle(s) found")
    for car in cars:
        print(f"{car.tag}  {car.name:<16} {('charging' if car.charging else '')}")
    return 0 if cars else 1


async def window(console=None, fullscreen=False, display=0, *, options=None):
    import pygame as pg
    from .display import Display, SIZE, BG, font
    from .inputs import Inputs
    from .menu import Menu, MODES

    menu = Menu()
    log_path = None
    direct = False
    if options:
        direct = options.drive or options.race or options.calibrate or options.demo or options.log
        if direct:
            menu.mode = "calibrate" if options.calibrate else "race" if options.race else "drive"
        menu.demo, menu.pads_only = options.demo, options.pads_only
        if options.calibrate:
            menu.cal_laps, menu.speed = options.laps, options.speed or DEFAULT_SPEED
        else:
            menu.laps = options.laps
        log_path = options.log

    def open_screen():
        w, h = sizes[display]
        scale = min(1.0, w / (SIZE[0]+32), h / (SIZE[1]+110))
        size = (round(SIZE[0]*scale), round(SIZE[1]*scale))
        return pg.display.set_mode((w, h) if fullscreen else size,
                                   pg.FULLSCREEN if fullscreen else pg.RESIZABLE, display=display)

    async def run_screen(current):
        nonlocal fullscreen, screen
        if current:
            mode = "calibrate" if current.calibrate else "race" if current.race else "drive"
            title = MODES[mode][0] + ("  /  Simulator" if current.demo else "")
            if current.keyboard:
                # Reserve P1's simulated car before choosing a cursor for each pad.
                current.choose(current.players[0])
            inputs.bind(current)
        else:
            title = "Home"
        pg.display.set_caption("Trackside  /  " + title)
        view = Display()
        viewport = view.canvas.get_rect().fit(screen.get_rect())
        while True:
            start = monotonic()
            events = pg.event.get()
            # Sample the axes before deciding whether Cross can arm this frame.
            inputs.sample()
            transition = None
            for event in events:
                if event.type == pg.QUIT:
                    return "quit"
                # Keep hotplug and focus events even when switching screens.
                if transition and event.type not in (pg.CONTROLLERDEVICEADDED, pg.CONTROLLERDEVICEREMOVED,
                                                      pg.WINDOWFOCUSLOST, pg.WINDOWFOCUSGAINED):
                    continue
                if inputs.event(event):
                    continue
                if not inputs.active and event.type in (pg.KEYDOWN, pg.CONTROLLERBUTTONDOWN):
                    # Stop controls were handled above. Ignore TV and Home shortcuts.
                    continue
                if event.type == pg.KEYDOWN and event.key == pg.K_f:
                    action = "tv"
                elif current:
                    if ((event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE) or
                            (event.type == pg.CONTROLLERBUTTONDOWN and event.button == pg.CONTROLLER_BUTTON_BACK)):
                        action = "home"
                    else:
                        action = inputs.pointer(event, view, viewport)
                elif inputs.active:
                    action = menu.event(event, view, viewport)
                else:
                    continue
                if action == "tv":
                    if current:
                        current.stop_all("Display changed. Re-arm when ready.")
                    fullscreen = not fullscreen
                    screen = open_screen()
                elif action:
                    transition = action
            if transition:
                return transition
            if current:
                current.poll()
                frame = view.draw(current)
            else:
                frame = menu.draw(view, len(inputs.pads), slots=sorted(inputs.slots.values()),
                                  identifying=inputs.identifying)
            viewport = frame.get_rect().fit(screen.get_rect())
            screen.fill(BG)
            if viewport.width and viewport.height:
                if viewport.size != SIZE:
                    frame = pg.transform.smoothscale(frame, viewport.size)
                screen.blit(frame, viewport)
            pg.display.flip()
            await asyncio.sleep(max(0.001, 1/60 - (monotonic() - start)))

    async def drive(current):
        try:
            return await run_screen(current)
        finally:
            if current.calibrate:
                menu.cal_laps, menu.speed = current.race.laps, current.race.speed
            elif current.race:
                menu.quick = current.race.quick
            await current.shutdown()
            inputs.bind(None)

    inputs = None
    try:
        pg.display.init()
        pg.font.init()
        sizes = pg.display.get_desktop_sizes()
        if display not in range(len(sizes)):
            raise ValueError(f"Choose a display from 0 to {len(sizes)-1}.")
        screen = open_screen()
        inputs = Inputs(None)
        if console is not None:
            status = await drive(console)
        else:
            status = "open" if direct else "home"
        while status != "quit":
            if status == "home":
                status = await run_screen(None)
                continue

            calibrate = menu.mode == "calibrate"
            with Recorder(log_path, menu.demo) as trace:
                log_path = None
                current = Console(menu.demo, trace, pads_only=menu.pads_only, race=menu.mode == "race",
                                  laps=menu.cal_laps if calibrate else menu.laps,
                                  calibrate=calibrate, speed=menu.speed, quick=menu.quick,
                                  storage=Path(".trackside"), speed_limit=menu.speed_limit,
                                  turbo_seconds=menu.turbo_seconds)
                status = await drive(current)
            if trace.failed:
                menu.warning = "Recording was interrupted. Treat the saved data as incomplete."
                logging.warning(menu.warning)
            if calibrate:
                try:
                    report(trace.path, trace.path.with_name(trace.path.stem + "-analysis"))
                except Exception as exc:
                    menu.warning = f"Could not export calibration results. {exc}"
                    logging.exception(menu.warning)
    finally:
        if inputs:
            inputs.close()
        font.cache_clear()
        pg.quit()
    return 0


def report(path, output=None, image=None):
    from .analysis import write_analysis
    from .replay import session_report
    sessions, summary, best = session_report(path)
    print(summary)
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
    modes.add_argument("--drive", action="store_true", help="open free drive directly")
    modes.add_argument("--race", action="store_true", help="open the race lobby with Quick Lineup")
    modes.add_argument("--calibrate", action="store_true", help="open calibration and data collection")
    parser.add_argument("--speed", type=int, help="fixed-speed calibration in mm/s (200–300, default 300)")
    parser.add_argument("--laps", type=int, default=DEFAULT_LAPS, help="race or calibration lap target (default 5)")
    parser.add_argument("--scan", action="store_true", help="list nearby vehicles and exit without connecting")
    parser.add_argument("--log", type=Path, help="new session CSV path (default: logs/)")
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
        parser.error("Use 1–20 laps at 200–300 mm/s for fixed speed. Select Progressive in Calibration for speed tests.")
    if args.laps < 1:
        parser.error("Choose at least one scored lap.")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        if args.report:
            return report(args.report, args.analysis_output, args.map_output)
        if args.scan:
            return asyncio.run(list_vehicles(args.demo))
        return asyncio.run(window(fullscreen=args.fullscreen, display=args.display, options=args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Trackside could not continue. {exc or type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
