"""Use SDL game-controller mappings, independent of macOS joystick axis ordering."""
from __future__ import annotations

from time import monotonic

import pygame as pg
from pygame._sdl2 import controller

ACTIONS = {
    pg.CONTROLLER_BUTTON_A: "confirm",     # DualShock Cross
    pg.CONTROLLER_BUTTON_B: "release",     # Circle
    pg.CONTROLLER_BUTTON_Y: "scan",        # Triangle
    pg.CONTROLLER_BUTTON_X: "map",         # Square
    pg.CONTROLLER_BUTTON_START: "stop",    # Options
    pg.CONTROLLER_BUTTON_DPAD_UP: "up",
    pg.CONTROLLER_BUTTON_DPAD_DOWN: "down",
    pg.CONTROLLER_BUTTON_DPAD_LEFT: "left",
    pg.CONTROLLER_BUTTON_DPAD_RIGHT: "right",
}
KEYS = {
    pg.K_t: "map",
    pg.K_RETURN: "confirm", pg.K_BACKSPACE: "release",
    pg.K_UP: "up", pg.K_DOWN: "down", pg.K_LEFT: "left", pg.K_RIGHT: "right",
}
CALIBRATION_KEYS = {pg.K_c: "prepare", pg.K_m: "mark"}
SLOTS = (pg.K_1, pg.K_2, pg.K_3, pg.K_4)
PAD_ERRORS = (pg.error, RuntimeError)


def trigger(value):
    return max(0, min(value, 32767)) / 32767


class Inputs:
    def __init__(self, console):
        self.console = console
        self.pads = {}
        self.active = True
        pg.joystick.init()
        controller.init()
        controller.set_eventstate(True)
        # SDL enqueues DEVICEADDED for controllers already present at init.

    def add(self, index):
        try:
            if not controller.is_controller(index):
                self.console.tell("Unmapped input device. Use a DualShock 4 with a data cable.", True)
                return
            pad = controller.Controller(index)
            joystick = pad.as_joystick()
            instance = joystick.get_instance_id()
            if instance in self.pads:
                pad.quit()
                return
            player = self.console.attach(pad.name or "Controller")
            if not player:
                pad.quit()
                self.console.tell("All four player slots are occupied.", True)
                return
            self.pads[instance] = (pad, joystick, player)
        except PAD_ERRORS as e:
            self.console.tell(f"Could not open controller. Reconnect it. {e}", True)

    def remove(self, instance):
        record = self.pads.pop(instance, None)
        if record:
            pad, _, player = record
            self.console.detach(player)
            pad.quit()

    def sample(self):
        now = monotonic()
        for instance, (pad, _, player) in list(self.pads.items()):
            try:
                if not pad.attached():
                    self.remove(instance)
                    continue
                gas = trigger(pad.get_axis(pg.CONTROLLER_AXIS_TRIGGERRIGHT))
                brake = trigger(pad.get_axis(pg.CONTROLLER_AXIS_TRIGGERLEFT))
                player.sample(gas if self.active else 0, brake if self.active else 0, now)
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
                self.console.tell("Unmapped input. Check your USB data cable and controller.", True)
        elif event.type == pg.CONTROLLERDEVICEREMOVED:
            self.remove(event.instance_id)
        elif event.type == pg.WINDOWFOCUSLOST:
            self.active = False
            self.console.stop_all("Window inactive. Re-arm when ready.")
        elif event.type == pg.WINDOWFOCUSGAINED:
            self.active = True
            self.sample()
        elif event.type == pg.CONTROLLERBUTTONDOWN:
            action = ACTIONS.get(event.button)
            if self.console.calibrate and event.button == pg.CONTROLLER_BUTTON_RIGHTSHOULDER:
                action = "prepare"
            if self.console.calibrate and action == "confirm":
                test = self.console.race
                if test.phase == "Sampling" or (test.phase == "Complete" and monotonic()-test.since < 2):
                    action = "mark"
            if action == "stop":
                self.console.stop_all()
            elif action and self.active and event.instance_id in self.pads:
                self.console.command(self.pads[event.instance_id][2], action)
        elif event.type == pg.KEYDOWN and not getattr(event, "repeat", False):
            if event.key == pg.K_SPACE:
                self.console.stop_all()
            elif event.key == pg.K_s:
                self.console.scan()
            elif self.console.calibrate and self.active:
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
            elif self.console.keyboard and event.key in KEYS and self.active:
                self.console.command(self.console.players[0], KEYS[event.key])

    def close(self):
        for pad, _, _ in self.pads.values():
            pad.quit()
        self.pads.clear()
        controller.quit()
        pg.joystick.quit()
