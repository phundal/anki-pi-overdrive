"""Use SDL game-controller mappings, independent of macOS joystick axis ordering."""
from __future__ import annotations

import ctypes
from functools import lru_cache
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

# More saturated versions of the TV colors so illuminated bars stay distinct.
LIGHT_BARS = ((0, 215, 105), (0, 65, 255), (255, 115, 0), (180, 0, 255))


@lru_cache(maxsize=1)
def _led_api():
    """Resolve SDL from the loaded pygame extension, never a separate SDL runtime."""
    try:
        sdl = ctypes.CDLL(controller.__file__)
        lookup = sdl.SDL_GameControllerFromInstanceID
        lookup.argtypes = [ctypes.c_int32]
        lookup.restype = ctypes.c_void_p
        supported = sdl.SDL_GameControllerHasLED
        supported.argtypes = [ctypes.c_void_p]
        supported.restype = ctypes.c_int
        set_color = sdl.SDL_GameControllerSetLED
        set_color.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8]
        set_color.restype = ctypes.c_int
        return lookup, supported, set_color
    except (AttributeError, OSError):
        return None


def light_bar(instance, number):
    """Use the already open controller. Unsupported pads keep the TV indicator."""
    api = _led_api()
    if api is None:
        return False
    lookup, supported, set_color = api
    handle = lookup(instance)
    return bool(handle and supported(handle) and set_color(handle, *LIGHT_BARS[number-1]) == 0)


def trigger(value):
    return max(0, min(value, 32767)) / 32767


class Inputs:
    def __init__(self, console):
        self.console = console
        self.pads = {}
        self.slots = {}
        self.identifying = {}
        self.active = True
        self.drag = self.pressed = None
        pg.joystick.init()
        controller.init()
        controller.set_eventstate(True)
        # SDL enqueues DEVICEADDED for controllers already present at init.

    def _assign(self, instance, pad):
        if instance not in self.slots:
            self.slots[instance] = next(i for i in range(1, 5) if i not in self.slots.values())
        number = self.slots[instance]
        c = self.console
        if c and c.keyboard:
            number += 1  # Keyboard owns P1 only in keyboard practice.
        if number > 4:
            return None
        player = c.attach(pad.name or "Controller", number=number) if c else None
        if not c or player:
            lit = light_bar(instance, number)
            if c and c.trace:
                c.trace("", "controller", f"P{number} · SDL {instance} · " +
                        ("light bar set" if lit else "screen only"))
        return player

    def bind(self, console):
        """Keep each physical controller's number across Home and driving modes."""
        self.console = console
        self.drag = self.pressed = None
        self.identifying.clear()
        for instance, (pad, joystick, _) in self.pads.items():
            player = self._assign(instance, pad)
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
            player = self._assign(instance, pad)
            self.pads[instance] = (pad, joystick, player)
        except PAD_ERRORS as e:
            self.warn(f"Could not open controller. Reconnect it. {e}")

    def remove(self, instance):
        record = self.pads.pop(instance, None)
        self.slots.pop(instance, None)
        self.identifying.pop(instance, None)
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
                    player = self._assign(instance, pad)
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

    def _identify(self, instance, *, denied=False):
        pad, _, player = self.pads[instance]
        until = monotonic() + 2
        if player:
            if denied:
                player.menu_hint_until = until
            else:
                player.identify_until = until
                player.menu_hint_until = 0
        else:
            self.identifying[self.slots[instance]] = until
        if not denied:
            try:
                pad.rumble(.18, .3, 150)
            except PAD_ERRORS:
                pass

    def event(self, event):
        """Return True for pad input already consumed before Home or Share handling."""
        if event.type == pg.CONTROLLERDEVICEADDED:
            self.add(event.device_index)
        elif event.type == pg.JOYDEVICEADDED:
            if not controller.is_controller(event.device_index):
                self.warn("Unmapped input. Check your USB data cable and controller.")
        elif event.type == pg.CONTROLLERDEVICEREMOVED:
            self.remove(event.instance_id)
        elif event.type in (pg.WINDOWFOCUSLOST, pg.WINDOWFOCUSGAINED):
            self._focus_changed(event.type == pg.WINDOWFOCUSGAINED)
        elif event.type == pg.CONTROLLERBUTTONDOWN:
            instance = getattr(event, "instance_id", None)
            if event.button == pg.CONTROLLER_BUTTON_START and self.console:
                if self.active or self.calibrating:
                    self.console.stop_all()
                return True
            if not self.active or instance not in self.pads:
                return bool(self.pads) or not self.active
            if event.button == pg.CONTROLLER_BUTTON_LEFTSTICK:
                self._identify(instance)
                return True
            if not self.console:
                if self.slots[instance] != min(self.slots.values()):
                    self._identify(instance, denied=True)
                    return True
                return
            player = self.pads[instance][2]
            if not player:
                return True
            action = ACTIONS.get(event.button)
            if event.button == pg.CONTROLLER_BUTTON_BACK:
                action = "home"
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
            host = self.console.host
            if action and host and player is not host and self.console.shared_action(player, action):
                self._identify(instance, denied=True)
                return True
            if action and action != "home":
                self.console.command(player, action)
        elif not self.console:
            return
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
                driver = c.players[c.race.roster[0]-1] if c.race.single_vehicle else c.focus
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
            elif c.calibrate and action in ("ceiling", "mode"):
                c.race.set_value(action, value)
            elif c.calibrate and action in ("field", "step"):
                c.race.adjust(rest[0] if rest else 0, value)
        elif c.calibrate and hit in ("defaults", "mark", "prepare", "test_mode"):
            c.command(c.focus, hit)

    def close(self):
        for pad, _, _ in self.pads.values():
            pad.quit()
        self.pads.clear()
        self.slots.clear()
        self.identifying.clear()
        controller.quit()
        pg.joystick.quit()
