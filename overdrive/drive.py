"""One serialized writer per vehicle. Never replay a queue of old throttle inputs."""
from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from time import monotonic

from . import protocol as wire
from .discovery import Vehicle
from .protocol import CRAWL_SPEED

LOG = logging.getLogger("overdrive")
DEAD_ZONE = 0.07
TURBO_DURATIONS = (0, 1, 2, 3, 4, 5)
DEFAULT_TURBO_SECONDS = 3
TURBO_COOLDOWN = 5
INPUT_TIMEOUT = 0.40
POSITION_TIMEOUT = 2.0
ACQUIRE_TIMEOUT = 0.6
FORMATION_ACQUIRE_TIMEOUT = 1.0
CURVE_FRACTION = .85
RECOVERY_AFTER = 1.5
RECOVERY_GRACE = 0.5
LANE_AGE = 0.8
CONNECT_TIMEOUT = 8.0
SETUP_TIMEOUT = 12.0


class Drive:
    def __init__(self, vehicle: Vehicle, fault, trace=None, *, speed_limit=wire.DEFAULT_LIMIT,
                 turbo_seconds=DEFAULT_TURBO_SECONDS):
        if speed_limit not in wire.SPEED_LIMITS:
            raise ValueError("Unknown driving speed limit.")
        if turbo_seconds not in TURBO_DURATIONS:
            raise ValueError("Unknown turbo duration.")
        self.speed_limit = speed_limit
        self.turbo_seconds = turbo_seconds
        self.turbo_until = 0.0
        self.turbo_ready_at = 0.0
        self.vehicle = vehicle
        self.telemetry = wire.Telemetry(charging=vehicle.charging)
        self.fault = fault
        self.trace = trace
        self.label = "Connecting"
        self.error = ""
        self.armed = False
        self.ready = False
        self.throttle = self.brake = 0.0
        self.target = 0
        self.request = 0
        self.grid_lane = None
        self.last_input = self.started = self.last_lane = 0.0
        self.need_stop = False
        self.stop_ack = 0.
        self.closing = self.lost = False
        self.changed = asyncio.Event()
        self._version = asyncio.Event()
        self._client = None
        self._verified = False
        self.on_position = None
        self.on_transition = None
        self.on_position_timeout = None
        self.automatic = False
        self.grid_formation = False
        self.testing = False
        self.collecting = False
        self.test_written = 0
        self.acquire_deadline = None
        self.first_fix_grace = 0.0
        self.progress_fix = None
        self.recovering = False
        self.curve_limit = self.curve_resume = 0
        self._curve = None

    def _report(self, kind, value):
        if self.trace:
            self.trace(self.vehicle.tag, kind, value)

    def _notification(self, _, data):
        now = monotonic()
        self._report("rx", bytes(data).hex())
        # A single BLE notification can contain more than one track code.
        # A speed reply must never re-trigger an old off-track status.
        for op, body in wire.frames(data):
            t = self.telemetry
            previous = t.reports
            prior_fix = t.last_position
            was_on_track = t.on_track
            t.feed(wire.packet(op, body), now)
            if op == 0x36 and len(body) >= 6 and body[:2] == bytes(2) and not self.armed:
                self.stop_ack = now
            if t.firmware is not None:
                self._version.set()
            if self._acquisition_expired(now):
                continue
            if t.on_track and self.acquire_deadline is not None:
                self.acquire_deadline = None
                self._report("recovered", "track acquired after parked status")
            if self.armed and t.charging:
                self.fault(f"{self.vehicle.name} is on the charger")
            elif self.testing and t.battery_low:
                self.fault("Speed test stopped. Low battery reported.")
            elif self.armed and (op == 0x2B or (op == 0x3F and len(body) >= 4)) and not t.on_track:
                # A battery flag can change while the same parked status is
                # repeated. Never ignore a true -> false transition or 0x2b.
                timeout = FORMATION_ACQUIRE_TIMEOUT if self.grid_formation else ACQUIRE_TIMEOUT
                if (not self.testing and self.target and op == 0x3F and was_on_track is False
                        and self.started and self.started <= now < self.started + timeout
                        and t.last_position < self.started):
                    if self.acquire_deadline is None:
                        self.acquire_deadline = self.started + timeout
                        self._report("acquiring", "repeated parked status")
                        if not self.automatic or self.grid_formation:
                            self._target(min(self.target, CRAWL_SPEED), now)
                else:
                    cause = "localization lost" if op == 0x2B else "off-track status"
                    self.fault(f"{self.vehicle.name} lost the track ({cause}). Check placement and re-arm.")
            elif t.reports != previous:
                fix = prior_fix if prior_fix >= self.started else 0
                if (self.target or self.recovering) and self.position_expired(now, fix):
                    self._position_fault(fix)
                    continue
                if self.on_position:
                    self.on_position(t)
                if self.recovering and self.armed:
                    self._report("recovered", f"piece {t.piece} after {now-prior_fix:.3f}s")
                self.progress_fix = None
                self.recovering = False
            elif op == 0x29 and len(body) >= 2 and self.on_transition:
                self.on_transition(t)

    def _acquisition_expired(self, now):
        if self.armed and self.acquire_deadline is not None and now >= self.acquire_deadline:
            self.fault(f"{self.vehicle.name} did not acquire the track. Check placement.")
            return True
        return False

    def position_expired(self, now, last_fix):
        """One deadline for the BLE writer, race poller and incoming readings."""
        if last_fix:
            grace = RECOVERY_GRACE if self.recovering and self.progress_fix == last_fix else 0
            return now - last_fix > POSITION_TIMEOUT + grace
        return bool(self.started and now - self.started > POSITION_TIMEOUT + self.first_fix_grace)

    def extend_first_fix(self, now):
        # Only Quick Lineup calls this after observing a plausible wheel exit.
        # A fixed allowance from the original motion request can never renew.
        if (self.armed and self.automatic and 0 < self.target <= CRAWL_SPEED and self.started
                and self.telemetry.on_track is True and not self.first_fix_grace
                and self.telemetry.last_position < self.started and 0 <= now-self.started <= POSITION_TIMEOUT):
            self.first_fix_grace = RECOVERY_GRACE
            self._report("acquiring", "first track code pending after wheel exit")

    def mapped_progress(self, now):
        """A matched exit after a missing ordinary tile can support one slow search."""
        t = self.telemetry
        if (self.armed and not self.automatic and self.target and t.on_track is True
                and t.last_position >= self.started and 0 < now-t.last_position < POSITION_TIMEOUT):
            self.progress_fix = t.last_position

    def position_message(self, fix):
        if self.recovering:
            return "No position after slow recovery. Check track and reader."
        if not self.automatic:
            return "No position reports. Check the track and vehicle."
        if fix:
            issue = f"No position reports for {POSITION_TIMEOUT:g}s."
        else:
            issue = f"No first track code in {POSITION_TIMEOUT+self.first_fix_grace:g}s."
        tip = "Low battery. Recharge." if self.telemetry.battery_low else "Check reader and placement."
        return f"{self.vehicle.name} · {issue} {tip}"

    def _position_fault(self, fix):
        (self.on_position_timeout or self.fault)(self.position_message(fix))

    def check_position(self, now):
        if not self.armed or not (self.target or self.recovering):
            return
        if self.curve_limit and now > self.curve_until:
            self.fault(self._curve_timeout_message())
            return
        t = self.telemetry
        fix = t.last_position if t.last_position >= self.started else 0
        if self.position_expired(now, fix):
            self._position_fault(fix)
        elif (fix and self.progress_fix == fix and not self.recovering and t.on_track is True
              and now-fix >= RECOVERY_AFTER):
            # The deadline is anchored to the last optical code. Neither pings
            # nor subsequent wheel exits can start another recovery window.
            self.recovering = True
            self.request = 0
            self._target(min(self.target, CRAWL_SPEED), now)
            self._report("recovering", "mapped wheel exit, seeking next optical code")

    def _disconnect(self, _):
        if self.lost:
            return
        self.lost = True
        self._version.set()
        self.changed.set()
        if not self.closing:
            self._report("lost", "disconnect")
            tip = "Low battery. Recharge first." if self.telemetry.battery_low else "Wake and rescan."
            self.fault(f"{self.vehicle.name} disconnected. Verify it stopped. {tip}")

    async def _send(self, data: bytes):
        async with asyncio.timeout(0.6):
            await self._client.write_gatt_char(wire.WRITE, data, response=False)
        self._report("tx", data.hex())

    async def _prepare(self):
        service = self._client.services.get_service(wire.SERVICE)
        if not service or not all(service.get_characteristic(u) for u in (wire.WRITE, wire.NOTIFY)):
            raise ConnectionError("Missing Overdrive control service. No commands sent.")
        await self._client.start_notify(wire.NOTIFY, self._notification)
        self._verified = True
        await self._send(wire.ENABLE)
        await self._send(wire.offset(0))
        self.label = "Reading firmware"
        for _ in range(3):
            await self._send(wire.VERSION)
            try:
                await asyncio.wait_for(self._version.wait(), 0.7)
                break
            except TimeoutError:
                continue
        if self.lost or self.telemetry.firmware is None:
            raise ConnectionError("No firmware response. Rescan and retry.")
        await self._send(wire.STOP)
        await self._send(wire.BATTERY)
        await self._send(wire.LIGHT_ON)
        await asyncio.sleep(0.2)
        await self._send(wire.LIGHT_OFF)
        self.label = "Ready"
        self.ready = True
        self._report("ready", str(self.telemetry.firmware))

    def sample(self, throttle: float, brake: float, now: float):
        self._acquisition_expired(now)
        if self.armed and now - self.last_input > INPUT_TIMEOUT:
            self.fault("Input stalled. Check the controller and re-arm.")
        if self.trace and (round(throttle*100), round(brake*100)) != (
                round(self.throttle*100), round(self.brake*100)):
            self._report("triggers", f"R2={throttle:.2f} L2={brake:.2f}")
        self.last_input = now
        self.throttle, self.brake = throttle, brake
        if not self.armed:
            return
        if self.automatic:
            if brake > DEAD_ZONE:
                self.fault("Automatic drive stopped by brake. Check all vehicles.")
            return
        self._manual_target(now)

    @property
    def effective_limit(self):
        return wire.TURBO_SPEED if self.turbo_until else self.speed_limit

    def start_turbo(self) -> str:
        now = monotonic()
        if (not self.armed or self.automatic or self.lost or self.closing or not self.ready
                or self.need_stop or self.telemetry.charging or now - self.last_input > INPUT_TIMEOUT
                or self.curve_limit or self.recovering or self.acquire_deadline is not None
                or self.turbo_until or now < self.turbo_ready_at):
            return ""
        if not self.turbo_seconds:
            return "Turbo is off. Set its duration on Home."
        if not self.target or self.brake > DEAD_ZONE or self.throttle <= DEAD_ZONE:
            return "Hold the accelerator and tap turbo while driving."
        self.turbo_until = now + self.turbo_seconds
        self._report("turbo", "start")
        self._manual_target(now)
        return ""

    def _end_turbo(self, reason, now=None):
        if self.turbo_until:
            # A late input frame must not lengthen a completed boost cycle.
            end = min(self.turbo_until, monotonic() if now is None else now)
            self.turbo_ready_at = end + TURBO_COOLDOWN
            self.turbo_until = 0.0
            self._report("turbo", reason)

    def _manual_target(self, now):
        # Recompute from the current triggers without refreshing the input watchdog.
        if self.turbo_until and now >= self.turbo_until:
            self._end_turbo("expired", now)
        demand = max(0.0, min(1.0, (self.throttle - DEAD_ZONE) / (1.0 - DEAD_ZONE)))
        target = 0 if self.brake > DEAD_ZONE else 10 * round(self.effective_limit * demand / 10)
        self._target(min(target, self.curve_limit) if self.curve_limit else target, now)

    @property
    def curve_until(self):
        # Both the BLE watchdog and the navigator must see the same deadline
        # when a fresh optical report arrives during a race.
        return self._curve.deadline if self._curve else 0

    def _curve_timeout_message(self):
        which = "second" if self._curve.first else "first"
        return f"{self.vehicle.name} · Curve assist timed out waiting for the {which} track code."

    def curve_assist(self, correction):
        """Trim throttle only. The car retains steering and the driver retains the brake."""
        now = monotonic()
        if (not self.armed or self.closing or self.lost or self.need_stop or not self.ready
                or self.collecting or self.automatic != self.testing or self.telemetry.charging
                or now - self.last_input > INPUT_TIMEOUT):
            raise ValueError("Curve assist interrupted. Check the vehicle and controller.")
        if correction:
            if self.curve_limit or self.recovering or self.acquire_deadline:
                raise ValueError("Conflicting maneuvers during curve assist.")
            if self.testing and (self.test_written != self.target or self.telemetry.battery_low):
                raise ValueError("Unconfirmed speed step before curve assist.")
            self._end_turbo("curve assist", now)
            self.request = 0
            self._curve = correction
            if self.testing:
                self.curve_resume = self.target
                step = wire.TEST_SPEEDS.step
                self.curve_limit = max(wire.TEST_SPEEDS.start, step * round(self.target * CURVE_FRACTION / step))
                self._target(self.curve_limit, now)
            else:
                limit = 10 * round(self.speed_limit * CURVE_FRACTION / 10)
                self.curve_limit = min(500, limit) if correction.slot < 0 else limit
                self._manual_target(now)
            label = "reacquire route" if correction.slot < 0 else f"slot {correction.slot}"
            self._report("curve_assist", f"{label} · cap {self.curve_limit} mm/s")
        elif self.curve_limit:
            if now > self.curve_until:
                raise ValueError(self._curve_timeout_message())
            if self.testing:
                if self.test_written != self.curve_limit or self.telemetry.battery_low:
                    raise ValueError("Curve speed change was not confirmed.")
                self._target(self.curve_resume, now)
            # Manual drivers regain the full range on their next trigger sample.
            self._curve = None
            self.curve_limit = self.curve_resume = 0
            self._report("curve_clear", "Two matching optical readings")

    def _target(self, target, now):
        if target and not self.target and not self.recovering:
            self.started = now
            self.first_fix_grace = 0.0
            self.progress_fix = None
        if not self.automatic and (self.acquire_deadline is not None or self.recovering):
            self._end_turbo("track recovery", now)
            target = min(target, CRAWL_SPEED)
        if not target:
            self._end_turbo("brake" if self.brake > DEAD_ZONE else "throttle released", now)
        if target != self.target:
            self.target = target
            if not target:
                self.request = 0
            self._report("input", str(target))
            self.changed.set()

    def arm_error(self, *, race_start=False) -> str:
        if not self.ready or self.lost or self.closing or self.need_stop:
            return "Wait for the vehicle to be ready."
        if self.telemetry.charging:
            return "Remove the vehicle from the charger."
        if not self.last_input or monotonic() - self.last_input > INPUT_TIMEOUT:
            return "Waiting for a controller reading."
        if self.brake > DEAD_ZONE or (not race_start and self.throttle > DEAD_ZONE):
            return "Release both triggers, then arm again."
        return ""

    def arm(self, *, race_start=False) -> str:
        error = self.arm_error(race_start=race_start)
        if error:
            return error
        self.armed = True
        self.telemetry.lateral = wire.LateralPosition()
        self.started = self.first_fix_grace = 0.0
        self.label = "Driving"
        self._report("armed", "yes")
        return ""

    def formation_speed(self, speed: int):
        # Zero holds the car while Quick Lineup waits for a fresh stripe report.
        if not self.armed or self.testing or not 0 <= speed <= wire.LINEUP_SPEED:
            raise ValueError("Formation needs an armed vehicle and a low speed.")
        self._end_turbo("automatic")
        self.automatic = True
        self.label = "Moving to grid" if speed else "Checking position"
        self._target(speed, monotonic())

    def formation_lane(self, lane, now):
        """Queue an absolute destination for the serialized BLE writer."""
        t = self.telemetry
        if (not self.armed or not self.automatic or self.testing or self.closing or self.need_stop
                or lane not in (1, 2) or not 0 < self.target <= wire.LINEUP_SPEED or not t.measured
                or not t.on_track or t.lane is None or t.piece in (wire.LINE, wire.APPROACH)
                or t.last_position < self.started or t.last_position <= max(self.last_lane, t.last_transition)
                or now-t.last_position > LANE_AGE or now-self.last_lane < 1.2
                or self.grid_lane is not None or t.lateral.pending is not None):
            return False
        self.grid_lane = lane
        self.changed.set()
        return True

    def collect_at(self, target: int):
        """One explicitly reviewed constant target. Retain all speed-test watchdogs."""
        if (not self.armed or self.automatic or self.target or self.arm_error()
                or self.telemetry.battery_low or target not in wire.TEST_SPEEDS):
            raise ValueError("Cannot start data collection. Check speed, vehicle and power.")
        self.automatic = self.testing = self.collecting = True
        self.label = "Recording"
        self._target(target, monotonic())

    def speed_test_step(self, target: int):
        expected = self.target + wire.TEST_SPEEDS.step if self.testing else wire.TEST_SPEEDS.start
        if (not self.armed or self.closing or self.lost or self.need_stop or not self.ready
                or self.collecting or self.telemetry.battery_low or self.telemetry.charging
                or (self.testing and self.test_written != self.target)
                or (not self.testing and (self.automatic or self.target))
                or target not in wire.TEST_SPEEDS or target != expected):
            raise ValueError("Speed test interrupted. Check vehicle and power.")
        self.automatic = self.testing = True
        self.label = "Speed test"
        self._target(target, monotonic())

    def steer(self, direction: int) -> str:
        if self.automatic or not self.armed or not self.target:
            return "Drive forward before changing lanes."
        if direction not in (-1, 1):
            return "Invalid direction."
        if (self.curve_limit or self.recovering or self.acquire_deadline is not None
                or self.telemetry.last_position <= self.last_lane):
            return "Wait for a fresh lane reading."
        if monotonic() - self.last_lane < 0.45 or self.request:
            return "Wait for the lane change to finish."
        self.request = direction
        self.changed.set()
        return ""

    def stop(self):
        self._end_turbo("stopped")
        self.stop_ack = 0.
        self._curve = None
        self.curve_limit = self.curve_resume = 0
        if self.armed:
            self._report("armed", "no")
        self.armed = False
        self.automatic = False
        self.grid_formation = False
        self.testing = False
        self.collecting = False
        self.test_written = 0
        self.acquire_deadline = None
        self.started = self.first_fix_grace = 0.0
        self.progress_fix = None
        self.recovering = False
        self.last_input = 0.0
        self.target = self.request = 0
        self.grid_lane = None
        if self.ready:
            self.need_stop = True
            self.label = "Stopped"
        self.changed.set()

    def close(self):
        self.stop()
        self.closing = True

    async def _steer(self, now):
        direction, self.request = self.request, 0
        grid, self.grid_lane = self.grid_lane, None
        pos = self.telemetry
        if (self.recovering or pos.last_position <= self.last_lane or pos.lane is None
                or pos.lateral.pending is not None
                or now - pos.last_position > LANE_AGE or not pos.measured):
            self.label = "Need lane reading"
            return
        if grid is not None and (not self.automatic or self.testing or not pos.on_track
                                 or pos.last_transition >= pos.last_position
                                 or pos.piece in (wire.LINE, wire.APPROACH)):
            return
        lane = grid if grid is not None else pos.tracked_lane + direction
        if lane not in range(4) or pos.lane + direction not in range(4):
            self.label = "Track edge"
            return
        # The vehicle's internal estimate may still say 'center'. Rebase from
        # the most recent optical code before sending an absolute destination.
        await self._send(wire.offset(pos.optical))
        if (self.armed and self.target and not self.closing and not self.curve_limit
                and not self.need_stop and not self.testing and self.automatic == (grid is not None)):
            await self._send(wire.lane_change(lane))
            pos.lateral.request(lane, monotonic())
            self.last_lane = now
            self.label = "Moving to grid" if grid is not None else "Driving"

    async def _drive(self):
        sent, last_send, last_ping, last_battery = wire.STOP, 0.0, 0.0, monotonic()
        sent_turbo = False
        while not self.closing:
            self.changed.clear()
            now = monotonic()
            if self.lost or not self._client.is_connected:
                raise ConnectionError("Bluetooth link lost. Rescan to reconnect.")
            if now - self.telemetry.last_rx > 3.0:
                raise ConnectionError("No vehicle response. Rescan to reconnect.")
            if self.armed and now - self.last_input > INPUT_TIMEOUT:
                self.fault("Input timed out. Release the triggers and re-arm.")
            self._acquisition_expired(now)
            self.check_position(now)
            if self.need_stop:
                await self._send(wire.STOP)
                self.need_stop = False
                sent = wire.STOP
                sent_turbo = False
            if self.armed and not self.closing:
                # Drop the boost even if the next controller frame is late.
                if self.turbo_until and now >= self.turbo_until:
                    self._manual_target(now)
                # Preserve the original 2/3 second ramp to full R2 at every limit.
                acceleration = wire.AUTO_ACCEL if self.automatic else self.effective_limit * 3 // 2
                step = self.target if self.testing else 0
                turbo = bool(self.turbo_until)
                cmd = (wire.test_speed(step) if step else
                       wire.speed(self.target, brake=self.brake > DEAD_ZONE, acceleration=acceleration, turbo=turbo))
                if cmd != sent and (not self.target or (sent_turbo and not turbo) or now - last_send >= 0.045):
                    await self._send(cmd)
                    sent, last_send, sent_turbo = cmd, now, turbo
                    if step and self.testing:
                        self.test_written = step
                if (self.request or self.grid_lane is not None) and self.armed:
                    await self._steer(now)
            if self.need_stop or self.closing:
                continue
            if now - last_battery >= 5.0:
                await self._send(wire.BATTERY)
                last_battery = now
            if self.need_stop or self.closing:
                continue
            if now - self.telemetry.last_rx >= 0.8 and now - last_ping >= 0.8:
                await self._send(wire.PING)
                last_ping = now
            try:
                delay = min(0.025, self.turbo_until - monotonic()) if self.turbo_until else 0.025
                await asyncio.wait_for(self.changed.wait(), delay)
            except TimeoutError:
                pass

    async def run(self, client_factory, connect_lock: asyncio.Lock):
        """Use the exact scanned BLEDevice. Avoid overlapping Core Bluetooth setup."""
        try:
            async with connect_lock:
                if self.closing:
                    return
                self._client = client_factory(self.vehicle.device, disconnected_callback=self._disconnect)
                async with asyncio.timeout(SETUP_TIMEOUT):
                    await self._client.connect()
                    if not self.closing:
                        await self._prepare()
            await self._drive()
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
            if isinstance(exc, TimeoutError) and not self.ready:
                self.error = "Bluetooth setup timed out. Wake the car off its charger and press S to find cars again."
            LOG.warning("%s: %s", self.vehicle.tag, self.error)
            # The disconnect callback already stopped everyone. Preserve the
            # original phase, battery warning and recovery advice on screen.
            if not self.closing and not self.lost:
                if self.ready:
                    self._report("lost", self.error)
                self.fault(self.vehicle.name + " · " + self.error)
        finally:
            self.close()
            self.ready = False
            if self._client is not None:
                for data in (wire.STOP, wire.LIGHT_OFF, wire.DISABLE):
                    if self._verified and self._client.is_connected:
                        with suppress(Exception):
                            await self._send(data)
                with suppress(Exception):
                    await asyncio.wait_for(self._client.disconnect(), 2)
            self.label = "Disconnected"
            self._report("released", self.error)
