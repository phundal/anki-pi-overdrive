"""Supervised calibration and data collection. No motion on launch or connection."""
from __future__ import annotations

import json
from time import monotonic

from . import protocol as w
from .collection import Collection
from .drive import DEAD_ZONE, INPUT_TIMEOUT, POSITION_TIMEOUT
from .performance import CEILINGS, DEFAULT_CEILING, SpeedTest
from .race import Entry, Race
from .track import Navigator

DEFAULT_LAPS, DEFAULT_SPEED = 5, 300
MAX_LAPS = 20
MIN_SPEED, MAX_SPEED = 200, 300
MODES = ("Fixed speed", "Progressive", "Data collection")
LIMITS = {"laps": (1, MAX_LAPS), "speed": (MIN_SPEED, MAX_SPEED),
          "collect_speed": (w.TEST_SPEEDS.start, w.TEST_SPEEDS[-1])}
MAX_SECONDS = 240
LAP_TIMEOUT = 45
BOUNDARY_TIMEOUT = 6


class Calibration(Race):
    """Use the normal map and lap detector, with independent motion limits."""
    def __init__(self, console, laps, speed):
        super().__init__(console, laps)
        if not 1 <= laps <= MAX_LAPS or not MIN_SPEED <= speed <= MAX_SPEED:
            raise ValueError("Calibration requires 1–20 laps and 200–300 mm/s.")
        self.speed = speed
        self.field = "laps"
        self.roster = ()
        self.last_line = {}
        self.finished = {}
        self.marks = {}
        self.mode = MODES[0]
        self.collect_speed = w.TEST_SPEEDS.start
        self.collection = None
        self.ceiling = DEFAULT_CEILING
        self.test = None

    @property
    def progressive(self):
        return self.mode == "Progressive"

    @property
    def collecting(self):
        return self.mode == "Data collection"

    @property
    def single_vehicle(self):
        return self.progressive or self.collecting

    @property
    def planned_laps(self):
        if self.collecting:
            return 0
        return w.TEST_SPEEDS.index(self.ceiling) + 1 if self.progressive else self.laps

    @property
    def drivers(self):
        return [p for p in self.c.players if p.drive]

    @property
    def recording(self):
        return self.c.trace is not None and not getattr(self.c.trace, "failed", False)

    def set_value(self, field, value):
        if self.phase != "Lobby":
            return
        if field == "mode" and value in MODES:
            self.mode = value
            self.c.warning = False
            return
        if self.collecting:
            if field == "collect_speed":
                low, high = LIMITS[field]
                step = w.TEST_SPEEDS.step
                self.collect_speed = max(low, min(high, step * round(value / step)))
            return
        if self.progressive:
            if field == "ceiling" and value in CEILINGS:
                self.ceiling = value
            return
        if field not in ("laps", "speed"):
            return
        low, high = LIMITS[field]
        self.field = field
        setattr(self, field, max(low, min(high, round(value))))

    def adjust(self, delta, field=None):
        field = field or ("collect_speed" if self.collecting else self.field)
        step = w.TEST_SPEEDS.step if field == "collect_speed" else 1
        self.set_value(field, getattr(self, field) + step * delta)

    def settings(self, action):
        if self.phase != "Lobby":
            return
        if action == "test_mode":
            self.set_value("mode", MODES[(MODES.index(self.mode)+1) % len(MODES)])
        elif self.collecting:
            if action in ("left", "right"):
                self.adjust(1 if action == "right" else -1)
        elif self.progressive:
            if action in ("left", "right"):
                index = CEILINGS.index(self.ceiling) + (1 if action == "right" else -1)
                if 0 <= index < len(CEILINGS):
                    self.ceiling = CEILINGS[index]
        elif action == "defaults":
            self.set_value("speed", DEFAULT_SPEED)
            self.set_value("laps", DEFAULT_LAPS)
        elif action == "field":
            self.field = "speed" if self.field == "laps" else "laps"
        elif action in ("left", "right"):
            self.adjust(1 if action == "right" else -1)

    def back(self):
        if self.phase in ("Scan setup", "Test setup", "Complete"):
            self.reset()
            self.c.warning = False
            self.change("Lobby", "Adjust the settings for your next run.")

    def reset(self):
        super().reset()
        self.collection = None
        self.roster = ()
        self.last_line.clear()
        self.finished.clear()
        self.marks.clear()

    def cancel(self, reason):
        if self.test:
            self.end_test(reason, interrupted=True)
        elif self.phase == "Sampling":
            for q in self.drivers:
                if q.number in self.entries and not self.entries[q.number].arrived:
                    self.c.trace(q.drive.vehicle.tag, "trial_end", reason)
        self.reset()

    def end_test(self, reason, *, interrupted=False):
        test, self.test = self.test, None
        partial = test.sample(monotonic()) if interrupted else None
        if partial:
            self.c.trace(test.vehicle.tag, "speed_stop", json.dumps(partial))
        self.c.trace(test.vehicle.tag, "trial_end", reason)
        self.profiles.record(test, reason, partial)

    def prepare(self):
        if self.phase not in ("Lobby", "Complete"):
            return
        self.reset()
        cars = self.drivers
        if self.single_vehicle and len(cars) != 1:
            self.c.tell("Connect exactly one vehicle for this test.", True)
            return
        if self.single_vehicle and self.c.focus is not cars[0]:
            self.c.tell("Select the connected player's card before reviewing the test.", True)
            return
        if not cars or any(not p.drive.ready or p.drive.closing or p.drive.need_stop
                           or p.drive.armed for p in cars):
            self.c.tell("Connect the test vehicles and wait for them to stop.", True)
            return
        if self.c.track_step or not self.track:
            self.c.tell("Scan and confirm the track before calibration.", True)
            return
        if not self.recording:
            self.c.tell("Recording unavailable. Check disk space and restart.", True)
            return
        self.roster = tuple(q.number for q in cars)
        if self.single_vehicle:
            if self.progressive and self.profiles.error:
                self.c.tell(self.profiles.error, True)
                return
            self.change("Test setup", "Stage one vehicle at the stripe. Clear the entire track.")
            return
        self.change("Test setup", "Stage all test vehicles in separate lanes at the stripe.")

    def confirm(self, p):
        if self.phase in ("Scan setup", "Scanning"):
            if not self.recording:
                self.c.stop_all("Recording unavailable. Check disk space and restart.")
                return
            super().confirm(p)
            return
        if self.phase == "Complete":
            self.reset()
            self.c.tell("Ready for another test. Reposition the cars at the stripe.")
            return
        if self.phase != "Test setup":
            return
        cars = self.drivers
        if tuple(q.number for q in cars) != self.roster or not self.recording:
            self.c.stop_all("Vehicles or recording changed. Set up the test again.")
            return
        if self.single_vehicle and p is not cars[0]:
            self.c.tell("Confirm with the selected vehicle's controller.", True)
            return
        for q in cars:
            error = q.drive.arm_error()
            if self.single_vehicle and q.drive.telemetry.battery_low:
                error = "Low battery. Recharge before the speed test."
            if error:
                self.c.tell(f"P{q.number} · {error}", True)
                return
        if any(q.brake > DEAD_ZONE for q in self.c.players):
            self.c.tell("Release all brakes first.", True)
            return
        self.change("Sampling", "Autonomous calibration in progress. Watch the cars.")
        for q in cars:
            d = q.drive
            if self.collecting:
                self.collection = Collection(self.track, self.curve_samples(d))
                course = self.collection.nav
                # Zero requested laps identifies a continuous collection trial.
                plan = f"0 {self.collect_speed}"
            elif self.progressive:
                course = self.driving_course(d, progressive=True)
                plan = f"{self.planned_laps} {w.TEST_SPEEDS.start} {self.ceiling}"
            else:
                course = Navigator(self.track, staged=True)
                plan = f"{self.laps} {self.speed}"
            self.entries[q.number] = Entry(course)
            self.last_line[q.number] = self.since
            self.marks[q.number] = []
            self.c.trace(d.vehicle.tag, "trial", plan)
            if d.arm() or not self.recording:
                self.c.stop_all("Could not arm and record all test vehicles.")
                return
            if self.collecting:
                try:
                    d.collect_at(self.collect_speed)
                except ValueError as exc:
                    self.c.stop_all(str(exc))
            elif self.progressive:
                self.test = SpeedTest(d, self.track, self.ceiling, self.since)
                self.start_step(d)
            else:
                d.formation_speed(self.speed)
                d.label = "Calibration"

    def start_step(self, drive):
        try:
            drive.speed_test_step(self.test.target)
        except ValueError as exc:
            self.c.stop_all(str(exc))

    def can_mark(self, p):
        if self.phase not in ("Sampling", "Complete") or p.number not in self.entries:
            return False
        return p.number not in self.finished or monotonic() - self.finished[p.number] <= 2

    def mark(self, p):
        # Observer input must never change the detector, lap target or speed.
        if not self.can_mark(p):
            return
        now = monotonic()
        marks = self.marks[p.number]
        if marks and now - marks[-1] < .35:
            return
        marks.append(now)
        self.c.trace(p.drive.vehicle.tag, "observed", str(len(marks)))

    def _update(self, p, t, boundary):
        if self.phase != "Sampling":
            super()._update(p, t, boundary)
            return
        d = p.drive
        if not d or not d.armed or d.closing or p.number not in self.entries:
            return
        e = self.entries[p.number]
        nav = e.course
        now = t.last_transition if boundary else t.last_position
        try:
            self._check_time(p, now)
            if self.single_vehicle and (not self.recording or now - d.last_input > INPUT_TIMEOUT):
                raise ValueError("Input or recording interrupted.")
            if self.collection:
                if not boundary and t.lane is not None:
                    e.last_fix, e.lane = now, t.tracked_lane
                event = self.collection.observe(t, boundary)
                e.course = self.collection.nav
                if event:
                    self.c.trace(d.vehicle.tag, *event)
                return
            if not boundary:
                if t.lane is None:
                    raise ValueError("Invalid lane reading.")
                if self.test and (self.test.assist or d.test_written == self.test.target):
                    self.test.position(t, now)
                if (len(self.entries) > 1 and nav.index is None and not nav.seeking
                        and t.piece not in (w.APPROACH, w.LINE)):
                    raise ValueError("Begin the test on the start straight.")
                lane = t.lane if len(self.entries) > 1 else t.tracked_lane
                if self.test and e.lane is not None and abs(t.lane-e.lane) > 1:
                    raise ValueError("Unexpected jump across multiple lanes.")
                if e.lane is None:
                    e.lane = lane
                if any(other is not e and other.lane == t.lane for other in self.entries.values()):
                    raise ValueError("Shared lane. Separate the vehicles.")
                if e.lane != lane:
                    if len(self.entries) > 1:
                        raise ValueError("Vehicle left its assigned lane.")
                    self.c.trace(d.vehicle.tag, "lane_change", f"{e.lane+1} {lane+1}")
                    e.lane = lane
                e.last_fix = now
            crossing = self.follow(d, nav, t, boundary)
            if self.test and nav.assist and not self.test.assist:
                self.test.assist = dict(slot=nav.assist.slot, limit_mm_s=d.curve_limit, wheels_cm=t.wheels)
        except ValueError as exc:
            self.c.stop_all(f"P{p.number} · {exc}")
            return
        if not crossing:
            return
        if self.test and ((not crossing.assisted and d.test_written != self.test.target) or not self.test.speeds):
            self.c.stop_all("No position evidence after the speed command. Check the link.")
            return
        if self.test and (crossing.mixed_lane or crossing.assisted):
            repeats = self.test.data["repeats"]
            if repeats and repeats[-1]["target_mm_s"] == self.test.target:
                self.c.stop_all("Curve assist needed on the repeat lap. Use the last verified speed."
                                if crossing.assisted else "Lane unstable on the repeat lap. Check the track.")
                return
            row = self.test.sample(now)
            repeats.append(row)
            self.c.trace(d.vehicle.tag, "speed_repeat", json.dumps(row))
            self.last_line[p.number] = crossing.at
            # Only an unassisted, stable lap can qualify this speed.
            self.test.advance(now, repeat=True)
            return
        e.laps += 1
        e.recovered += int(crossing.evidence != "optical")
        self.last_line[p.number] = crossing.at
        delay = round((crossing.confirmed_at - crossing.at) * 1000)
        self.c.trace(d.vehicle.tag, "detected", f"{e.laps} {delay} {crossing.missed} {crossing.evidence}")
        if self.test:
            row = self.test.complete(crossing, now)
            if nav.fast.learned:
                row["curves_cm"] = nav.fast.learned
            self.c.trace(d.vehicle.tag, "speed_lap", json.dumps(row))
            if self.test.target < self.test.ceiling:
                if not self.recording:
                    self.end_test("Recording failed after the lap")
                    self.c.stop_all("Recording failed. Check disk space before retrying.")
                    return
                self.test.advance(now)
                self.start_step(d)
                return
        if e.laps >= self.planned_laps:
            d.stop()
            self.finished[p.number] = now
            e.arrived = True
            if self.test:
                self.end_test("Speed ceiling reached")
            else:
                self.c.trace(d.vehicle.tag, "trial_end", "target reached")
            if all(entry.arrived for entry in self.entries.values()):
                self.change("Complete", "Stop requested for all vehicles. Check physical positions.")

    def _check_time(self, p, now):
        entry = self.entries[p.number]
        if self.collection:
            if now - self.since >= MAX_SECONDS:
                raise ValueError("Data collection time limit reached.")
            if now - (entry.last_fix or self.since) > POSITION_TIMEOUT:
                raise ValueError("No recent optical position.")
            return
        if entry.course.assist and now > entry.course.assist.deadline:
            raise ValueError("Curve assist timed out. Check the track and reader.")
        if entry.course.departure_deadline is not None and now > entry.course.departure_deadline:
            raise ValueError("Missed the departure code. Stage before the stripe.")
        if entry.course.confirmation_expired(now):
            raise ValueError("Missed the deadline for optical 33 after the approach.")
        if now - self.since >= MAX_SECONDS or now - self.last_line[p.number] >= LAP_TIMEOUT:
            raise ValueError("Calibration time limit reached.")
        if now - (entry.last_fix or self.since) > POSITION_TIMEOUT:
            raise ValueError("No recent optical position.")
        if now - (entry.course.last_exit or self.since) > BOUNDARY_TIMEOUT:
            raise ValueError("No recent track boundary.")

    def poll(self):
        if self.phase in ("Scanning", "Test setup", "Sampling") and not self.recording:
            self.c.stop_all("Recording failed. Check disk space before retrying.")
            return
        if self.phase not in ("Sampling", "Test setup", "Complete"):
            super().poll()
            return
        if self.phase == "Complete":
            return
        if tuple(p.number for p in self.drivers) != self.roster:
            self.c.stop_all("Vehicles changed. Set up the test again.")
            return
        if self.phase == "Test setup":
            return
        if any(q.brake > DEAD_ZONE for q in self.c.players):
            self.c.stop_all("Calibration stopped by brake.")
            return
        now = monotonic()
        for p in self.drivers:
            d = p.drive
            if not d.ready or d.closing or d.lost or d.telemetry.charging:
                self.c.stop_all("Vehicle unavailable. Check all vehicles.")
                return
            if self.entries[p.number].arrived:
                continue
            if not d.armed or not d.automatic or now - d.last_input > INPUT_TIMEOUT:
                self.c.stop_all("Calibration control interrupted.")
                return
            try:
                self._check_time(p, now)
            except ValueError as exc:
                self.c.stop_all(f"P{p.number} · {exc}")
                return

    def status(self, p):
        if self.phase in ("Sampling", "Complete") and p.number in self.entries:
            e = self.entries[p.number]
            if self.collection:
                marks = len(self.marks[p.number])
                return f"{self.collection.fixes} fixes · {marks} mark" + ("" if marks == 1 else "s")
            if self.progressive:
                return (f"{self.test.target} mm/s · lap {e.laps+1}" if self.test
                        else f"{e.laps} laps completed")
            count = len(self.marks[p.number])
            return f"{e.laps}/{self.laps} laps · {count} mark" + ("s" if count != 1 else "")
        if self.phase == "Test setup":
            if self.collecting:
                return f"Record at {self.collect_speed}"
            if self.progressive:
                return f"Test up to {self.ceiling}"
            return f"Test · {self.speed} mm/s"
        if self.phase == "Lobby":
            return "Ready for test"
        return super().status(p)

    def hint(self, p):
        if self.collecting:
            if self.phase == "Lobby":
                return "Set a constant speed and review the run. Mark each return to the stripe to check lap detection."
            if self.phase == "Test setup":
                return f"Start run requests {self.collect_speed} mm/s. Watch the car. Stop with Space, Options or L2."
            if self.collection:
                remaining = max(0, MAX_SECONDS - int(monotonic() - self.since))
                state = "Seeking stripe" if self.collection.waiting else "Recording"
                return (f"{state}   ·   Exits {self.collection.exits}   ·   Flags {self.collection.flags}"
                        f"   ·   {remaining}s left   ·   Space, Options or L2 to stop")
        if self.progressive:
            if self.profiles.error:
                return self.profiles.error
            if self.phase == "Lobby":
                plan = (f"One verified lap at {self.ceiling} mm/s." if self.planned_laps == 1 else
                        f"Each verified lap adds {w.TEST_SPEEDS.step} mm/s.")
                return f"Connect one vehicle. {plan} Keep the rest of the track clear."
            if self.phase == "Test setup":
                return (f"Start run begins motion at {w.TEST_SPEEDS.start} mm/s. Watch the car. "
                        "Space, Options or L2 stops the test.")
            if self.phase == "Sampling" and self.test:
                repeats = self.test.data["repeats"]
                if self.test.assist:
                    cap = self.test.drive.curve_limit
                    state = f"Curve assist at {cap} mm/s" if cap else "Curve assist cleared"
                    return f"{state}   ·   Repeat {self.test.target} mm/s for a clean lap   ·   Options or L2 to stop"
                label = "Target"
                if repeats and repeats[-1]["target_mm_s"] == self.test.target:
                    label = "Repeat after assist" if "curve_assist" in repeats[-1] else "Repeat after drift"
                return (f"{label} {self.test.target} mm/s    ·    {len(self.test.rows)} verified laps    ·    "
                        "Space, Options or L2 to stop")
            if self.phase == "Complete":
                return f"Completed the {self.ceiling} mm/s lap. Check the car stopped. New test shows its profile."
        if self.phase == "Lobby":
            return "Using the confirmed track. Choose Track map to check the layout or rescan."
        if self.phase == "Test setup":
            n = len(self.roster)
            return (f"{n} car{'s' if n != 1 else ''} · {self.laps} lap{'s' if self.laps != 1 else ''} at {self.speed} mm/s. "
                    "Clear the track. Start run or Return starts motion.")
        if self.phase == "Sampling":
            remaining = max(0, MAX_SECONDS - int(monotonic() - self.since))
            if any(e.course.index is None for e in self.entries.values()):
                return "Finding start line. Skip this first crossing. Space stops all vehicles."
            return f"Press 1–4 when that car crosses the stripe. Space stops all. Time limit in {remaining}s."
        if self.phase == "Complete":
            return "Stop requested. Check all cars are stationary. Home saves analysis."
        return super().hint(p)
