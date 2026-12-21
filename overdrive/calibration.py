"""Supervised, fixed-speed data collection. No motion on launch or connection."""
from __future__ import annotations

from time import monotonic

from . import protocol as w
from .drive import DEAD_ZONE, INPUT_TIMEOUT, POSITION_TIMEOUT
from .race import Entry, Race
from .track import Navigator

DEFAULT_LAPS, DEFAULT_SPEED = 5, 300
MAX_LAPS = 20
MIN_SPEED, MAX_SPEED = 200, 300
LIMITS = {"laps": (1, MAX_LAPS), "speed": (MIN_SPEED, MAX_SPEED)}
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

    @property
    def drivers(self):
        return [p for p in self.c.players if p.drive]

    @property
    def recording(self):
        return self.c.trace is not None and not getattr(self.c.trace, "failed", False)

    def set_value(self, field, value):
        if self.phase != "Lobby" or field not in LIMITS:
            return
        low, high = LIMITS[field]
        self.field = field
        setattr(self, field, max(low, min(high, round(value))))

    def adjust(self, delta):
        self.set_value(self.field, getattr(self, self.field) + delta)

    def settings(self, action):
        if self.phase != "Lobby":
            return
        if action == "defaults":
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
        self.roster = ()
        self.last_line.clear()
        self.finished.clear()
        self.marks.clear()

    def cancel(self, reason):
        if self.phase == "Sampling":
            for q in self.drivers:
                if q.number in self.entries and not self.entries[q.number].arrived:
                    self.c.trace(q.drive.vehicle.tag, "trial_end", reason)
        self.reset()

    def prepare(self):
        if self.phase not in ("Lobby", "Complete"):
            return
        self.reset()
        cars = self.drivers
        if not cars or any(not p.drive.ready or p.drive.closing or p.drive.need_stop
                           or p.drive.armed for p in cars):
            self.c.tell("Connect the test vehicles and wait for them to stop.", True)
            return
        if len(cars) > 1 and not self.track:
            self.c.tell("Choose Map track with only the scout on the track.", True)
            return
        if not self.recording:
            self.c.tell("Recording unavailable. Check disk space and restart.", True)
            return
        self.roster = tuple(q.number for q in cars)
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
        for q in cars:
            error = q.drive.arm_error()
            if error:
                self.c.tell(f"P{q.number} · {error}", True)
                return
        if any(q.brake > DEAD_ZONE for q in self.c.players):
            self.c.tell("Release all brakes first.", True)
            return
        self.change("Sampling", "Autonomous calibration in progress. Watch the cars.")
        for q in cars:
            d = q.drive
            self.entries[q.number] = Entry(Navigator(self.track, staged=True))
            self.last_line[q.number] = self.since
            self.marks[q.number] = []
            self.c.trace(d.vehicle.tag, "trial", f"{self.laps} {self.speed}")
            if d.arm() or not self.recording:
                self.c.stop_all("Could not arm and record all test vehicles.")
                return
            d.formation_speed(self.speed)
            d.label = "Calibration"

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
            if not boundary:
                if t.lane is None:
                    raise ValueError("Invalid lane reading.")
                if (len(self.entries) > 1 and nav.index is None and not nav.seeking
                        and t.piece not in (w.APPROACH, w.LINE)):
                    raise ValueError("Begin the test on the start straight.")
                if e.lane is None:
                    e.lane = t.lane
                if any(other is not e and other.lane == t.lane for other in self.entries.values()):
                    raise ValueError("Shared lane. Separate the vehicles.")
                if e.lane != t.lane and len(self.entries) > 1:
                    raise ValueError("Vehicle left its assigned lane.")
                e.last_fix = now
            crossing = nav.transition(t) if boundary else nav.position(t)
        except ValueError as exc:
            self.c.stop_all(f"P{p.number} · {exc}")
            return
        if not crossing:
            return
        if self.track is None:
            self.c.learned(nav.circuit, d.vehicle.tag)
        e.laps += 1
        e.recovered += int(crossing.evidence != "optical")
        self.last_line[p.number] = crossing.at
        delay = round((crossing.confirmed_at - crossing.at) * 1000)
        self.c.trace(d.vehicle.tag, "detected", f"{e.laps} {delay} {crossing.missed} {crossing.evidence}")
        if e.laps >= self.laps:
            d.stop()
            self.finished[p.number] = now
            e.arrived = True
            self.c.trace(d.vehicle.tag, "trial_end", "target reached")
            if all(entry.arrived for entry in self.entries.values()):
                self.change("Complete", "Stop requested for all vehicles. Check physical positions.")

    def _check_time(self, p, now):
        entry = self.entries[p.number]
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
            count = len(self.marks[p.number])
            return f"{e.laps}/{self.laps} laps · {count} mark" + ("s" if count != 1 else "")
        if self.phase == "Test setup":
            return f"Test · {self.speed} mm/s"
        if self.phase == "Lobby":
            return "Ready for test"
        return super().status(p)

    def hint(self, p):
        if self.phase == "Lobby":
            if self.track:
                return "Using the shared track. Choose Rescan track if the layout or direction changed."
            return "A solo run learns the route. For multiple cars, map the track with one car first."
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
