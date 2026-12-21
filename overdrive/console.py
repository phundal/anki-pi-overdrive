"""Player assignments and test-session lifecycle. All mutations run on one event loop."""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from functools import partial
from time import monotonic

from . import discovery, simulator
from .calibration import Calibration
from .drive import CONNECT_TIMEOUT, DEAD_ZONE, DEFAULT_TURBO_SECONDS, TURBO_COOLDOWN, Drive
from .protocol import DEFAULT_LIMIT, TURBO_SPEED
from .race import Race
from .saved_track import TrackStore, encode
from .session import DriverCheck

LOG = logging.getLogger("overdrive")

# Keep player identity consistent across the garage, track, Home and light bars.
PLAYER_COLORS = ("#63efc5", "#8cbcff", "#ffc475", "#dfacfe")
COLOR_NAMES = ("Mint", "Blue", "Amber", "Purple")


@dataclass
class Player:
    number: int
    pad: str = ""
    cursor: int = 0
    drive: Drive | None = None
    task: asyncio.Task | None = None
    gas: float = 0
    brake: float = 0
    identify_until: float = 0
    menu_hint_until: float = 0

    def sample(self, gas, brake, now):
        self.gas, self.brake = gas, brake
        if self.drive:
            self.drive.sample(gas, brake, now)


class Console:
    def __init__(self, demo=False, trace=None, *, pads_only=False, race=False, laps=5,
                 calibrate=False, speed=300, quick=False, storage=None, speed_limit=DEFAULT_LIMIT,
                 turbo_seconds=DEFAULT_TURBO_SECONDS):
        self.demo = demo
        self.calibrate = calibrate
        self.keyboard = demo and not pads_only and not calibrate
        self.trace = trace
        self.speed_limit = speed_limit
        self.turbo_seconds = turbo_seconds
        if trace and not calibrate:
            trace("", "speed_limit", str(speed_limit))
            trace("", "turbo_speed", str(TURBO_SPEED))
            trace("", "turbo_seconds", str(turbo_seconds))
            if turbo_seconds:
                trace("", "turbo_cooldown", str(TURBO_COOLDOWN))
        self.players = [Player(n) for n in range(1, 5)]
        self.focus = self.players[0]
        self.cars = []
        self.connect_lock = asyncio.Lock()
        self.scanner = None
        self.message = ""
        self.message_time = 0
        self.warning = False
        self.scan_complete = False
        self.check_view = False
        self.check = None
        self.store = TrackStore(storage, demo) if storage is not None else None
        self.race = Race(self, laps, quick=quick) if race else None
        if calibrate:
            self.race = Calibration(self, laps, speed)
            for p in self.players:
                p.pad = "Keyboard"
        if self.keyboard:
            self.focus.pad = "Keyboard"
        if demo:
            self.cars = simulator.fleet()
        # Free drive uses the same scout and scan watchdogs, without race rules
        # once the driver has confirmed the map.
        self.mapper = self.race or Race(self)
        self.new_scan = False
        self.pending_map = None
        if self.store:
            try:
                self.mapper.track = self.store.load()
            except (ValueError, OSError, RecursionError):
                self.tell("Could not read the saved track. Scan the circuit to continue.", True)
            if self.mapper.track and self.trace:
                self.trace("", "saved_track", encode(self.mapper.track, self.store.source))
            if race and not calibrate:
                try:
                    self.race.bumpers = self.store.load_bumpers()
                except (ValueError, OSError, RecursionError):
                    self.tell("Could not read bumper settings. Using the default for each vehicle.", True)
        self.track_step = "review" if self.mapper.track else "scout"

    @property
    def stopped(self):
        return all(not p.drive or not (p.drive.armed or p.drive.need_stop) for p in self.players)

    @property
    def checking(self):
        return self.check is not None and self.check.end is None

    def start_check(self):
        if self.race or self.track_step or not self.check_view or self.checking:
            return
        if not self.stopped:
            self.tell("Stop all drivers before starting a new check.", True)
            return
        roster = []
        for p in self.players:
            if p.drive:
                error = p.drive.arm_error()
                if error:
                    self.tell(f"P{p.number} · {error}", True)
                    return
                vehicle = p.drive.vehicle
                source = "keys" if p.pad == "Keyboard" else "pad"
                roster.append((vehicle.tag, f"P{p.number} {vehicle.name} ({source})"))
        if not roster:
            self.tell("Connect a vehicle before starting a driver check.", True)
            return
        try:
            self.check = DriverCheck(roster, monotonic())
        except ValueError as exc:
            self.tell(str(exc), True)
            return
        if self.trace:
            self.trace("", "check_start", json.dumps(roster))
        self.tell("Recording the driver check. Each driver must arm separately.")

    def drive_event(self, tag, event, value):
        if self.check:
            self.check.record(monotonic(), tag, event, value)
        if self.trace:
            self.trace(tag, event, value)

    def review_track(self):
        if not self.checking and self.mapper.phase == "Lobby" and not self.mapper.entries and self.stopped:
            self.track_step = "review" if self.mapper.track else "scout"
            self.warning = False

    def accept_track(self):
        if (self.track_step != "review" or self.mapper.phase != "Lobby" or
                not self.mapper.track or not self.stopped):
            return
        if self.new_scan and self.store:
            self.pending_map = self.mapper.track
        self.new_scan = False
        self.track_step = None
        self.tell("Track confirmed. Vehicles remain disarmed.")

    def request_map(self, p):
        if self.race and self.race.retry:
            return
        if self.checking:
            self.tell("End the driver check with Options or Space before scanning.", True)
            return
        if not p.drive and self.mapper.phase == "Lobby" and not self.mapper.entries and self.stopped:
            self.track_step = "scout"
            self.tell("Choose one vehicle to scan the track.")
            return
        self.mapper.request_scan(p)
        if self.mapper.phase == "Scan setup":
            self.track_step = "review" if self.mapper.track else "scout"

    def learned(self, circuit, tag):
        self.mapper.track = circuit
        self.new_scan = True
        self.track_step = "review"
        if self.trace:
            self.trace(tag, "map", circuit.description)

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

    @property
    def host(self):
        """The lowest connected pad runs shared menus. Keyboard shortcuts stay available."""
        return next((p for p in self.players if p.pad and p.pad != "Keyboard"), None)

    @property
    def multiplayer(self):
        return not self.calibrate and sum(bool(p.pad) for p in self.players) >= 2

    def shared_action(self, p, action):
        """Gate shared controller actions only. Options is handled before routing."""
        if action in ("scan", "lineup", "check_start", "check_view", "map", "home"):
            return True
        if self.track_step:
            return True
        if self.calibrate:
            if self.race.single_vehicle and p.drive and action in ("prepare", "confirm"):
                return False
            return action not in ("mark", "up", "down", "release", "confirm") or (
                action == "confirm" and self.race.phase in ("Test setup", "Complete"))
        if action == "square":
            return self.mapper.phase == "Lobby" and self.stopped
        if action == "confirm":
            return self.mapper.phase == "Finished" or (not p.drive and not self.cars)
        return False

    def available_cursor(self, player):
        free = [i for i, car in enumerate(self.cars) if not car.charging and not self.owner(car)]
        used = {p.cursor for p in self.players if p.pad and p is not player
                and not (self.calibrate and p.pad == "Keyboard")}
        return next((i for i in free if i not in used), free[0] if free else 0)

    def attach(self, name, *, number=None):
        player = next((p for p in self.players if (number is None or p.number == number) and not p.drive and
                       (not p.pad or self.calibrate and p.pad == "Keyboard")), None)
        if player:
            player.pad = name
            if self.calibrate or not self.focus.pad or (self.host is player and not self.keyboard):
                self.focus = player
            player.cursor = self.available_cursor(player)
            self.tell(f"P{player.number} · {COLOR_NAMES[player.number-1]} joined. Press L3 to identify.")
        return player

    def detach(self, player):
        if player.drive or (self.race and self.race.entries):
            self.stop_all(f"Player {player.number} unplugged. Check vehicles before re-arming.")
        if player.drive:
            player.drive.close()
        player.pad = "Keyboard" if self.calibrate else ""
        player.gas = player.brake = 0
        player.identify_until = player.menu_hint_until = 0
        if self.focus is player:
            self.focus = self.host or self.players[0]

    def owner(self, vehicle):
        return next((p for p in self.players if p.drive and p.drive.vehicle.key == vehicle.key), None)

    def stop_all(self, reason=None):
        if self.mapper.phase == "Scanning":
            scout = self.players[self.mapper.scout - 1]
            if self.trace and scout.drive:
                self.trace(scout.drive.vehicle.tag, "trial_end", reason or "Scan stopped by operator.")
            reason = "Track scan · " + (reason or "Stopped by operator.")
        if self.calibrate:
            if self.race.collection and not reason:
                reason = "Data collection stopped. Open Reports after returning Home."
            reason = reason or "Test stopped. Check all vehicles before starting again."
            self.race.cancel(reason)
        else:
            previous = self.race.retry_reason if reason and self.race and self.race.retry else ""
            interrupted = (self.race and self.race.pair and self.race.phase in
                           ("Formation", "Lineup", "Countdown", "Racing"))
            self.mapper.reset()
            if self.race and not self.track_step:
                reason = reason or "Race stopped. Check all vehicles before lining up again."
                if interrupted:
                    self.race.retry_reason = reason
                elif previous:
                    self.race.retry_reason = previous
        for player in self.players:
            if player.drive:
                player.drive.stop()
        if self.checking:
            self.check.finish(monotonic(), reason or "Stopped by driver")
            if self.trace:
                self.trace("", "check_end", self.check.reason)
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
            previous = {p.number: self.cars[p.cursor].key for p in self.players
                        if p.pad and 0 <= p.cursor < len(self.cars)}
            self.cars = cars
            self.scan_complete = True
            indices = {car.key: i for i, car in enumerate(cars)}
            for p in self.players:
                p.cursor = indices.get(previous.get(p.number), -1) if p.pad else 0
            for p in self.players:
                if p.cursor < 0:
                    p.cursor = self.available_cursor(p)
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
        if self.checking and not player.drive:
            self.tell("End the driver check with Options or Space to add drivers.", True)
            return
        if self.calibrate and self.race.phase in ("Test setup", "Complete"):
            self.race.confirm(player)
            return
        if player.drive:
            if self.mapper.phase == "Scan setup":
                self.mapper.confirm(player)
            elif self.track_step:
                self.tell("Scan the track or confirm the displayed layout first.", True)
            elif self.race:
                self.race.confirm(player)
            elif self.check_view and not self.checking:
                self.tell("Choose Start check before arming, or return to Free drive.", True)
            elif not player.drive.armed:
                error = player.drive.arm()
                self.tell(error or f"Player {player.number} enabled. Use the triggers to drive.", bool(error))
            return
        if self.mapper.phase != "Lobby":
            self.tell("Wait until the lobby to select another vehicle.", True)
            return
        if self.calibrate and self.race.single_vehicle and self.race.drivers and not self.track_step:
            self.tell("Release the connected vehicle before choosing another for this test.", True)
            return
        if not self.cars:
            self.scan()
            return
        vehicle = self.cars[player.cursor]
        owner = self.owner(vehicle)
        if owner:
            self.tell(f"P{player.number} · Already claimed by P{owner.number}. Choose another vehicle.", True)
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
            # Let Core Bluetooth cancel a pending connection before the outer
            # setup watchdog fires. Bleak's default is longer than that limit.
            factory = partial(BleakClient, timeout=CONNECT_TIMEOUT)
        drive = Drive(vehicle, self.stop_all, self.trace if self.race else self.drive_event,
                      speed_limit=self.speed_limit, turbo_seconds=self.turbo_seconds)
        drive.on_position = lambda t: self.mapper.position(player, t)
        drive.on_transition = lambda t: self.mapper.transition(player, t)
        drive.on_position_timeout = self.mapper.navigation_error
        if self.trace:
            self.trace(vehicle.tag, "claim", f"P{player.number} {vehicle.name}")
        player.drive = drive
        player.task = asyncio.create_task(drive.run(factory, self.connect_lock))
        self.tell(f"Connecting {vehicle.name} to player {player.number}…")

    def command(self, p, action):
        # The detail panel stays pinned. A second driver's buttons must not
        # redirect a click or keyboard shortcut aimed at the other driver.
        if not self.multiplayer:
            self.focus = p
        drive = p.drive
        if action == "square":
            # A turbo tap just after a race fault must not open a scout scan
            # under a driver's throttle and hide the reason both cars stopped.
            if (self.race and not self.calibrate and not self.track_step and self.race.phase == "Lobby"
                    and (self.race.retry or p.gas > DEAD_ZONE)):
                return
            action = "map" if self.track_step or (self.mapper.phase == "Lobby" and self.stopped) else "turbo"
        self.drive_event(drive.vehicle.tag if drive else "", "button", f"P{p.number} {action}")
        if action == "stop":
            self.stop_all()
        elif action == "check_view" and not self.race and not self.track_step:
            if self.checking:
                self.tell("End the driver check with Options or Space.", True)
            else:
                self.check_view = not self.check_view
                self.warning = False
        elif action == "check_start":
            self.start_check()
        elif action == "map":
            self.request_map(p)
        elif action == "turbo":
            if drive and not self.track_step and not self.calibrate and (not self.race or self.race.phase == "Racing"):
                error = drive.start_turbo()
                if error:
                    self.tell(error, True)
        elif action == "track":
            self.review_track()
        elif action == "back" and self.mapper.phase == "Scan setup":
            self.mapper.reset()
            self.review_track()
        elif action == "confirm" and self.track_step == "review" and self.mapper.phase == "Lobby":
            self.accept_track()
        elif self.track_step and action in ("left", "right", "field", "defaults", "prepare", "lineup", "test_mode"):
            return
        elif self.calibrate and action in ("left", "right", "field", "defaults", "test_mode"):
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
        elif action == "confirm":
            self.choose(p)
        elif action == "release" and drive:
            if self.checking:
                self.stop_all(f"P{p.number} released the vehicle.")
            elif self.multiplayer and self.race and self.race.phase == "Lobby" and self.stopped:
                self.race.entries.pop(p.number, None)
                self.race.retry_reason = ""
            elif self.race or self.track_step:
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
        self.mapper.poll()
        self.save_track()
        if self.calibrate and self.stopped:
            self.race.profiles.save()

    async def shutdown(self):
        if self.checking or self.mapper.phase in ("Scanning", "Sampling"):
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
        if self.calibrate:
            self.race.profiles.save()
