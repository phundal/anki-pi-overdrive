"""Player assignments and test-session lifecycle. All mutations run on one event loop."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from functools import partial
from time import monotonic

from . import discovery, simulator
from .calibration import Calibration
from .drive import Drive
from .protocol import DEFAULT_LIMIT
from .race import Race
from .saved_track import TrackStore, encode

LOG = logging.getLogger("overdrive")


@dataclass
class Player:
    number: int
    pad: str = ""
    cursor: int = 0
    drive: Drive | None = None
    task: asyncio.Task | None = None
    gas: float = 0
    brake: float = 0

    def sample(self, gas, brake, now):
        self.gas, self.brake = gas, brake
        if self.drive:
            self.drive.sample(gas, brake, now)


class Console:
    def __init__(self, demo=False, trace=None, *, pads_only=False, race=False, laps=5,
                 calibrate=False, speed=300, quick=False, storage=None, speed_limit=DEFAULT_LIMIT):
        self.demo = demo
        self.calibrate = calibrate
        self.keyboard = demo and not pads_only and not calibrate
        self.trace = trace
        self.speed_limit = speed_limit
        if trace and not calibrate:
            trace("", "speed_limit", str(speed_limit))
        self.players = [Player(n) for n in range(1, 5)]
        self.focus = self.players[0]
        self.cars = []
        self.connect_lock = asyncio.Lock()
        self.scanner = None
        self.message = ""
        self.message_time = 0
        self.warning = False
        self.scan_complete = False
        self.race = Race(self, laps, quick=quick) if race else None
        if calibrate:
            self.race = Calibration(self, laps, speed)
            for p in self.players:
                p.pad = "Keyboard"
        if self.keyboard:
            self.focus.pad = "Keyboard"
        if demo:
            self.cars = simulator.fleet()
        self.store = TrackStore(storage, demo) if storage is not None and self.race else None
        self.pending_map = None
        if self.store:
            try:
                self.race.track = self.store.load()
            except (ValueError, OSError, RecursionError):
                self.tell("Could not read the saved track. Scan the circuit before racing.", True)
            if self.race.track and self.trace:
                self.trace("", "saved_track", encode(self.race.track, self.store.source))
            if not calibrate:
                try:
                    self.race.bumpers = self.store.load_bumpers()
                except (ValueError, OSError, RecursionError):
                    self.tell("Could not read bumper settings. Using the default for each vehicle.", True)

    def learned(self, circuit, tag):
        self.race.track = circuit
        if self.trace:
            self.trace(tag, "map", circuit.description)
        if self.store:
            self.pending_map = circuit

    def save_track(self):
        # Keep disk I/O off the vehicle notification and braking paths.
        if self.pending_map is None or any(p.drive and (p.drive.armed or p.drive.ready and p.drive.need_stop)
                                           for p in self.players):
            return
        try:
            self.store.save(self.pending_map)
        except OSError:
            self.tell("Map available for this session only. Could not save the track.", True)
        self.pending_map = None

    def tell(self, message, warning=False):
        self.message, self.warning = message, warning
        self.message_time = monotonic()
        if self.trace:
            self.trace("", "warning" if warning else "info", message)
        LOG.info(message)

    def attach(self, name):
        player = next((p for p in self.players if not p.drive and
                       (not p.pad or self.calibrate and p.pad == "Keyboard")), None)
        if player:
            player.pad = name
            self.focus = player
            player.cursor = next((i for i, v in enumerate(self.cars) if not self.owner(v)), 0)
            self.tell(f"Player {player.number} joined. Select a vehicle.")
        return player

    def detach(self, player):
        if player.drive or (self.race and self.race.entries):
            self.stop_all(f"Player {player.number} unplugged. Check vehicles before re-arming.")
        if player.drive:
            player.drive.close()
        player.pad = "Keyboard" if self.calibrate else ""
        player.gas = player.brake = 0

    def owner(self, vehicle):
        return next((p for p in self.players if p.drive and p.drive.vehicle.key == vehicle.key), None)

    def stop_all(self, reason=None):
        if self.trace and self.race and self.race.phase == "Scanning":
            scout = self.players[self.race.scout - 1]
            if scout.drive:
                self.trace(scout.drive.vehicle.tag, "trial_end", reason or "Scan stopped by operator.")
        if self.calibrate:
            reason = reason or "Test stopped. Check all vehicles before starting again."
            self.race.cancel(reason)
        elif self.race:
            self.race.reset()
            reason = reason or "Race stopped. Check all vehicles before lining up again."
        for player in self.players:
            if player.drive:
                player.drive.stop()
        self.tell(reason or "Stopped. Release triggers before re-arming.", True)

    def scan(self):
        if self.scanner:
            return
        if any(p.drive for p in self.players):
            self.tell("Release all vehicles before scanning again.", True)
            return
        self.tell("Looking for Overdrive vehicles…")
        self.scanner = asyncio.create_task(self._discover())

    async def _discover(self):
        try:
            cars = simulator.fleet() if self.demo else await discovery.scan()
            self.cars = cars
            self.scan_complete = True
            for p in self.players:
                p.cursor = 0
            if cars:
                self.tell(f"Found {len(cars)}. Select a vehicle.")
            else:
                self.tell("No vehicles found. Wake a vehicle, close other car apps and rescan.", True)
        except Exception as exc:
            self.cars = []
            self.tell(f"Scan failed. Check Bluetooth access. {exc}", True)
        finally:
            self.scanner = None

    def choose(self, player):
        if not player.pad:
            self.tell("Plug in a controller with a USB data cable.", True)
            return
        if self.scanner:
            return
        if self.calibrate and self.race.phase in ("Test setup", "Complete"):
            self.race.confirm(player)
            return
        if player.drive:
            if self.race:
                self.race.confirm(player)
            elif not player.drive.armed:
                error = player.drive.arm()
                self.tell(error or f"Player {player.number} enabled. Use the triggers to drive.", bool(error))
            return
        if self.race and self.race.phase != "Lobby":
            self.tell("Wait until the lobby to select another vehicle.", True)
            return
        if not self.cars:
            self.scan()
            return
        vehicle = self.cars[player.cursor]
        if self.owner(vehicle):
            self.tell("Already claimed. Choose another vehicle.", True)
            return
        if vehicle.charging:
            self.tell("Lift the vehicle off its charger and rescan.", True)
            return
        if self.demo:
            factory = simulator.Simulator
            if self.race:
                factory = partial(factory, lane=(1, 2, 0, 3)[player.number - 1])
        else:
            from bleak import BleakClient
            factory = BleakClient
        drive = Drive(vehicle, self.stop_all, self.trace, speed_limit=self.speed_limit)
        if self.race:
            drive.on_position = lambda t: self.race.position(player, t)
            drive.on_transition = lambda t: self.race.transition(player, t)
            drive.on_position_timeout = self.race.navigation_error
        if self.trace:
            self.trace(vehicle.tag, "claim", f"P{player.number} {vehicle.name}")
        player.drive = drive
        player.task = asyncio.create_task(drive.run(factory, self.connect_lock))
        self.tell(f"Connecting {vehicle.name} to player {player.number}…")

    def command(self, p, action):
        self.focus = p
        drive = p.drive
        if self.trace:
            self.trace(drive.vehicle.tag if drive else "", "button", f"P{p.number} {action}")
        if action == "stop":
            self.stop_all()
        elif self.calibrate and action in ("left", "right", "field", "defaults"):
            self.race.settings(action)
        elif action == "back" and self.calibrate:
            self.race.back()
        elif action == "prepare" and self.calibrate:
            self.race.prepare()
        elif action == "mark" and self.calibrate:
            self.race.mark(p)
        elif action == "scan":
            self.scan()
        elif action == "lineup" and self.race and not self.calibrate:
            self.race.toggle_lineup()
        elif action == "map" and self.race:
            self.race.request_scan(p)
        elif action == "confirm":
            self.choose(p)
        elif action == "release" and drive:
            if self.race:
                self.stop_all("Vehicle released. Ready up again.")
            drive.close()
            self.tell(f"Releasing {drive.vehicle.name}…")
        elif action in ("up", "down") and self.cars and not drive:
            p.cursor = (p.cursor + (1 if action == "down" else -1)) % len(self.cars)
            self.warning = False
        elif action in ("left", "right") and drive:
            if self.race and self.race.phase != "Racing":
                if not self.calibrate:
                    self.race.adjust_bumper(p, earlier=action == "left")
                return
            error = drive.steer(1 if action == "right" else -1)
            if error:
                self.tell(error, True)
            else:
                self.tell(f"Player {p.number} requested a lane change.")

    def poll(self):
        for p in self.players:
            if p.task and p.task.done():
                if not p.task.cancelled() and p.task.exception():
                    self.stop_all(f"Driver error: {p.task.exception()}")
                elif not p.drive.error:
                    self.tell("Vehicle released. Select a vehicle or rescan.")
                p.drive = p.task = None
        if self.race:
            self.race.poll()
        self.save_track()

    async def shutdown(self):
        if self.calibrate and self.race.phase in ("Scanning", "Sampling"):
            self.stop_all("Session closed by operator.")
        tasks = []
        if self.scanner:
            self.scanner.cancel()
            tasks.append(self.scanner)
        for p in self.players:
            if p.task:
                p.drive.close()
                if not p.drive.ready:
                    p.task.cancel()
                tasks.append(p.task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.save_track()
