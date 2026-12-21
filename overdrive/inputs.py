"""Use SDL game-controller mappings, independent of macOS joystick axis ordering."""
from __future__ import annotations

from time import monotonic

import pygame as pg
from pygame._sdl2 import controller
from .calibration import LIMITS

ACTIONS = {
    pg.CONTROLLER_BUTTON_A: "confirm",     # DualShock Cross
    pg.CONTROLLER_BUTTON_B: "release",     # Circle
    pg.CONTROLLER_BUTTON_Y: "scan",        # Triangle
    pg.CONTROLLER_BUTTON_X: "square",      # Scan in setup, turbo when driving
    pg.CONTROLLER_BUTTON_START: "stop",    # Options
    pg.CONTROLLER_BUTTON_DPAD_UP: "up",
    pg.CONTROLLER_BUTTON_DPAD_DOWN: "down",
    pg.CONTROLLER_BUTTON_DPAD_LEFT: "left",
    pg.CONTROLLER_BUTTON_DPAD_RIGHT: "right",
}
KEYS = {
    pg.K_t: "map", pg.K_b: "turbo",
    pg.K_RETURN: "confirm", pg.K_BACKSPACE: "release",
    pg.K_UP: "up", pg.K_DOWN: "down", pg.K_LEFT: "left", pg.K_RIGHT: "right",
}
CALIBRATION_KEYS = {pg.K_c: "prepare", pg.K_m: "mark", pg.K_TAB: "field", pg.K_p: "test_mode"}
SLOTS = (pg.K_1, pg.K_2, pg.K_3, pg.K_4)
PAD_ERRORS = (pg.error, RuntimeError)


def trigger(value):
    return max(0, min(value, 32767)) / 32767


class Inputs:
    def __init__(self, console):
        self.console = console
        self.pads = {}
        self.active = True
        self.drag = self.pressed = None
        pg.joystick.init()
        controller.init()
        controller.set_eventstate(True)
        # SDL enqueues DEVICEADDED for controllers already present at init.

    def bind(self, console):
        """Keep SDL devices open while assigning fresh player slots per mode."""
        self.console = console
        self.drag = self.pressed = None
        for instance, (pad, joystick, _) in self.pads.items():
            player = console.attach(pad.name or "Controller") if console else None
            self.pads[instance] = (pad, joystick, player)

    def warn(self, message):
        if self.console:
            self.console.tell(message, True)

    def add(self, index):
        try:
            if not controller.is_controller(index):
                self.warn("Unmapped input device. Use a DualShock 4 with a data cable.")
                return
            pad = controller.Controller(index)
            joystick = pad.as_joystick()
            instance = joystick.get_instance_id()
            if instance in self.pads:
                pad.quit()
                return
            if len(self.pads) >= 4:
                pad.quit()
                self.warn("All four player slots are occupied.")
                return
            player = self.console.attach(pad.name or "Controller") if self.console else None
            self.pads[instance] = (pad, joystick, player)
        except PAD_ERRORS as e:
            self.warn(f"Could not open controller. Reconnect it. {e}")

    def remove(self, instance):
        record = self.pads.pop(instance, None)
        if record:
            pad, _, player = record
            if player:
                self.console.detach(player)
            pad.quit()

    @property
    def calibrating(self):
        # Only a confirmed run can keep moving. A scout scan in Calibration
        # uses the same foreground-only rules as scans in other modes.
        c = self.console
        return c is not None and c.calibrate and c.race.phase == "Sampling"

    def _focus_changed(self, active):
        if active == self.active:
            return
        self.active = active
        c = self.console
        if self.calibrating and c.trace:
            c.trace("", "focus", "foreground" if active else "background")
        if active:
            self.sample()
            return
        self.drag = self.pressed = None
        if not c or self.calibrating:
            return
        # Input sampling can already have stopped a stalled run before SDL
        # delivers focus loss. Preserve the result and the original reason.
        if (c.calibrate and c.race.phase in ("Lobby", "Complete")
                and not any(p.drive.armed for p in c.race.drivers)):
            return
        c.stop_all("Window inactive. Re-arm when ready.")

    def sample(self):
        if not self.console:
            return
        now = monotonic()
        for instance, (pad, joystick, player) in list(self.pads.items()):
            try:
                if not pad.attached():
                    self.remove(instance)
                    continue
                if not player:
                    # A pad can reconnect while the old vehicle is still
                    # releasing its slot. Bind only after that slot is free.
                    player = self.console.attach(pad.name or "Controller")
                    if not player:
                        continue
                    self.pads[instance] = (pad, joystick, player)
                gas = trigger(pad.get_axis(pg.CONTROLLER_AXIS_TRIGGERRIGHT))
                brake = trigger(pad.get_axis(pg.CONTROLLER_AXIS_TRIGGERLEFT))
                player.sample(gas if self.active else 0, brake if self.active or self.calibrating else 0, now)
            except PAD_ERRORS:
                self.remove(instance)
        if self.console.calibrate:
            for p in self.console.players:
                if p.pad == "Keyboard":
                    p.sample(0, 0, now)
        elif self.console.keyboard:
            held = pg.key.get_pressed()
            p = self.console.players[0]
            p.sample(float(self.active and held[pg.K_UP]), float(self.active and held[pg.K_DOWN]), now)

    def event(self, event):
        if event.type == pg.CONTROLLERDEVICEADDED:
            self.add(event.device_index)
        elif event.type == pg.JOYDEVICEADDED:
            if not controller.is_controller(event.device_index):
                self.warn("Unmapped input. Check your USB data cable and controller.")
        elif event.type == pg.CONTROLLERDEVICEREMOVED:
            self.remove(event.instance_id)
        elif event.type in (pg.WINDOWFOCUSLOST, pg.WINDOWFOCUSGAINED):
            self._focus_changed(event.type == pg.WINDOWFOCUSGAINED)
        elif not self.console:
            return
        elif event.type == pg.CONTROLLERBUTTONDOWN:
            action = ACTIONS.get(event.button)
            if not self.console.race and not self.console.track_step:
                if event.button == pg.CONTROLLER_BUTTON_RIGHTSHOULDER:
                    action = "check_view"
                elif event.button == pg.CONTROLLER_BUTTON_LEFTSHOULDER and self.console.check_view:
                    action = "check_start"
            elif not self.console.calibrate and event.button == pg.CONTROLLER_BUTTON_LEFTSHOULDER:
                action = "lineup"
            if self.console.calibrate and event.button == pg.CONTROLLER_BUTTON_RIGHTSHOULDER:
                action = "prepare"
            if self.console.calibrate and event.button == pg.CONTROLLER_BUTTON_LEFTSHOULDER:
                action = "field"
            if self.console.calibrate and event.button == pg.CONTROLLER_BUTTON_RIGHTSTICK:
                action = "test_mode"
            if self.console.calibrate and action == "confirm":
                test = self.console.race
                if test.phase == "Sampling" or (test.phase == "Complete" and monotonic()-test.since < 2):
                    action = "mark"
            if action == "stop" and (self.active or self.calibrating):
                self.console.stop_all()
            elif action and self.active and event.instance_id in self.pads and self.pads[event.instance_id][2]:
                self.console.command(self.pads[event.instance_id][2], action)
        elif event.type == pg.KEYDOWN and not getattr(event, "repeat", False):
            if event.key == pg.K_SPACE:
                self.console.stop_all()
            elif not self.active:
                return
            elif event.key == pg.K_s:
                self.console.scan()
            elif not self.console.race and not self.console.track_step and event.key in (pg.K_d, pg.K_c):
                self.console.command(self.console.focus, "check_view" if event.key == pg.K_d else "check_start")
            elif (event.key == pg.K_RETURN and self.console.track_step == "review"
                  and self.console.mapper.phase == "Lobby"):
                self.console.accept_track()
            elif event.key == pg.K_t and self.console.track_step:
                c = self.console
                c.command(c.players[0] if c.keyboard else c.focus, "map")
            elif event.key == pg.K_l and self.console.race and not self.console.calibrate:
                self.console.command(self.console.focus, "lineup")
            elif self.console.calibrate:
                c = self.console
                if event.key in SLOTS:
                    p = c.players[SLOTS.index(event.key)]
                    if c.race.phase in ("Sampling", "Complete"):
                        c.command(p, "mark")
                    elif c.race.phase == "Lobby":
                        c.focus = p
                else:
                    action = CALIBRATION_KEYS.get(event.key, KEYS.get(event.key))
                    if action:
                        c.command(c.focus, action)
            elif self.console.keyboard and event.key in KEYS:
                self.console.command(self.console.players[0], KEYS[event.key])

    def pointer(self, event, view, viewport):
        """Dispatch clicks against the panel that was actually drawn."""
        if event.type not in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP, pg.MOUSEMOTION):
            return
        if event.type != pg.MOUSEMOTION and event.button != 1:
            return
        c = self.console
        hit = view.hit(event.pos, viewport)
        down = event.type == pg.MOUSEBUTTONDOWN
        if down and hit == "stop":
            self.drag = self.pressed = None
            c.stop_all()
            return
        if not self.active:
            return
        if down:
            self.pressed = self.drag = None
            if isinstance(hit, tuple) and hit[0] == "slider":
                self.drag = hit[1]
        if self.drag:
            rail = view.sliders.get(self.drag)
            if rail and viewport.width and c.calibrate:
                x = (event.pos[0] - viewport.x) * view.canvas.get_width() / viewport.width
                low, high = LIMITS[self.drag]
                c.race.set_value(self.drag, low + (x-rail.x) * (high-low) / rail.width)
            if event.type == pg.MOUSEBUTTONUP or not rail:
                self.drag = None
            return
        if event.type == pg.MOUSEBUTTONUP:
            pressed, self.pressed = self.pressed, None
            if not pressed or pressed != hit:
                return
            if hit == "start_run" and c.calibrate and c.race.phase == "Test setup":
                driver = c.players[c.race.roster[0]-1] if c.race.progressive else c.focus
                c.command(driver, "confirm")
            elif hit == "start_scan" and c.mapper.phase == "Scan setup":
                c.command(c.players[c.mapper.scout-1], "confirm")
            return
        if not down:
            return
        if hit in ("tv", "home"):
            return hit
        if hit == "scan":
            c.scan()
        elif hit == "use_track":
            c.accept_track()
        elif hit in ("start_run", "start_scan"):
            self.pressed = hit
        elif hit in ("map", "track", "back", "release", "lineup", "check_view", "check_start"):
            c.command(c.focus, hit)
        elif hit == "connect" and c.mapper.phase == "Lobby" and not c.focus.drive:
            c.command(c.focus, "confirm")
        elif hit in ("earlier", "later") and c.race and not c.calibrate:
            c.race.adjust_bumper(c.focus, earlier=hit == "earlier")
        elif isinstance(hit, tuple):
            action, value, *rest = hit
            if action == "focus":
                c.focus = c.players[value]
            elif action == "select" and not c.focus.drive and value < len(c.cars):
                c.focus.cursor = value
                c.warning = False
            elif c.calibrate and action == "ceiling":
                c.race.set_value("ceiling", value)
            elif c.calibrate and action in ("field", "step"):
                c.race.set_value(value, getattr(c.race, value) + (rest[0] if rest else 0))
        elif c.calibrate and hit in ("defaults", "mark", "prepare", "test_mode"):
            c.command(c.focus, hit)

    def close(self):
        for pad, _, _ in self.pads.values():
            pad.quit()
        self.pads.clear()
        controller.quit()
        pg.joystick.quit()
