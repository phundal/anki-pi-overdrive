"""Low-speed formation and line starts on a simple, forward Overdrive oval."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from time import monotonic

from . import protocol as wire
from .drive import DEAD_ZONE, INPUT_TIMEOUT, POSITION_TIMEOUT


@dataclass
class Oval:
    """Only optical codes advance a circuit. Time and simulated screen motion never do."""
    anchored: bool = False
    previous: int | None = None
    boundary: int = 0
    turns: int = 0
    opposite: bool = False
    departing: bool = False
    search_turns: int = 0

    def observe(self, t: wire.Telemetry) -> bool:
        piece = t.piece
        if t.lane is None:
            raise ValueError("Unknown or reversed track code. Check direction and placement.")
        # A manually aligned nose can leave the reader just behind the stripe.
        # Consume the departure codes without ever treating them as a finish.
        if self.departing:
            if piece in (wire.APPROACH, wire.LINE):
                return False
            self.departing = False
        # Some adjacent curves have identical IDs. Require a transition report
        # to treat a repeated curve as another physical tile.
        repeated = self.previous == piece
        if repeated and (piece not in wire.CURVES or t.transitions == self.boundary):
            return False
        previous = self.previous
        self.previous, self.boundary = piece, t.transitions
        if not self.anchored:
            if previous == wire.APPROACH and piece != wire.LINE:
                raise ValueError("Missed the first start line. Check placement.")
            if piece in wire.CURVES:
                self.search_turns += 1
                if self.search_turns > 4:
                    raise ValueError("No start line found in one circuit.")
            if piece == wire.LINE:
                if previous not in (None, wire.APPROACH):
                    raise ValueError("Missed the approach. Check the start line direction.")
                self.anchored = True
            return False
        if piece == wire.LINE:
            if previous != wire.APPROACH or self.turns != 4 or not self.opposite:
                raise ValueError("Incomplete circuit. Check the oval and start line.")
            self.turns, self.opposite = 0, False
            return True
        if previous == wire.APPROACH:
            raise ValueError("Missed the line after the approach.")
        if piece == wire.APPROACH:
            if self.turns != 4 or not self.opposite:
                raise ValueError("Incomplete circuit. Check the oval and direction.")
        elif piece in wire.CURVES:
            if self.turns == 4 or (self.turns == 2 and not self.opposite):
                raise ValueError("Unexpected curve. Check the oval.")
            self.turns += 1
        elif piece in wire.STRAIGHTS:
            if self.turns == 2:
                self.opposite = True
            elif self.turns in (1, 3):
                raise ValueError("Expected two curves at each end of the oval.")
        else:
            raise ValueError("Use a flat oval with regular straights and curves.")
        return False


@dataclass
class Entry:
    course: Oval = field(default_factory=Oval)
    lane: int | None = None
    arrived: bool = False
    confirmed: bool = False
    laps: int = 0
    last_fix: float = 0.0


class Race:
    """One roster, one unscored formation lap and one shared start."""
    def __init__(self, console, laps=5):
        self.c = console
        self.laps = laps
        self.phase = "Lobby"
        self.entries = {}
        self.since = 0.0
        self.winner = None

    @property
    def drivers(self):
        return [p for p in self.c.players if p.pad]

    def change(self, phase, message):
        self.phase, self.since = phase, monotonic()
        self.c.tell(message)
        if self.c.trace:
            self.c.trace("", "phase", phase)

    def reset(self):
        self.entries.clear()
        self.phase = "Lobby"
        self.winner = None

    def confirm(self, p):
        if self.phase == "Finished":
            self.reset()
            self.c.tell("Rematch. Each driver must ready up for a new formation lap.")
            return
        if self.phase not in ("Lobby", "Lineup"):
            return
        d = p.drive
        if not d or not p.pad:
            return
        if self.phase == "Lobby" and p.number in self.entries:
            del self.entries[p.number]
            self.c.tell(f"P{p.number} is no longer ready.")
            return
        error = d.arm_error()
        if error:
            self.c.tell(error, True)
            return
        if self.phase == "Lineup":
            if not all(q.drive and q.number in self.entries for q in self.drivers):
                self.c.stop_all("Players changed. Ready up again.")
                return
            if not self.settled() or not self.line_clear(p):
                self.c.tell("Wait for all vehicles to stop. Check the start line and lane.", True)
                return
            self.entries[p.number].confirmed = True
            self.c.tell(f"P{p.number} confirmed at the start line.")
            return

        self.entries[p.number] = Entry()
        self.c.tell(f"P{p.number} ready for a formation lap.")
        roster = self.drivers
        if not roster or any(q.number not in self.entries for q in roster):
            return
        if any(not q.drive or q.drive.arm_error() for q in roster):
            self.c.stop_all("Check the controllers and release all triggers. Ready up again.")
            return
        self.change("Formation", "Automatic formation lap. Brake or Options stops everyone.")
        for q in roster:
            if q.drive.arm():
                self.c.stop_all("Could not start formation. Check all vehicles.")
                return
            q.drive.formation_speed(300)

    def position(self, p, t):
        if not p.drive or p.drive.closing or not p.drive.armed:
            return
        if self.phase not in ("Formation", "Racing") or p.number not in self.entries:
            return
        entry = self.entries[p.number]
        forming = self.phase == "Formation"
        if forming and entry.arrived:
            return
        if forming and t.last_position - (entry.last_fix or self.since) > POSITION_TIMEOUT:
            self.c.stop_all(f"P{p.number} missed position reports. Check the track.")
            return
        entry.last_fix = t.last_position
        try:
            crossed = entry.course.observe(t)
        except ValueError as exc:
            self.c.stop_all(f"P{p.number} · {exc}")
            return
        if forming:
            if entry.lane is None:
                entry.lane = t.lane
            if any(e is not entry and e.lane == t.lane for e in self.entries.values()):
                self.c.stop_all("Two vehicles share a lane. Separate them before retrying.")
                return
            if t.piece == wire.APPROACH and entry.course.anchored:
                p.drive.formation_speed(180)
            if crossed:
                p.drive.stop()
                entry.arrived = True
                self.c.tell(f"P{p.number} reached the line. Wait for the other vehicles.")
                if all(e.arrived for e in self.entries.values()):
                    self.change("Lineup", "Stopping all vehicles at the start line.")
        elif crossed:
            entry.laps += 1
            self.c.tell(f"P{p.number} completed lap {entry.laps}.")
            if entry.laps >= self.laps:
                for q in self.drivers:
                    q.drive.stop()
                self.winner = p.number
                self.change("Finished", f"P{p.number} wins the race!")

    def settled(self):
        now = monotonic()
        return all(not p.drive.need_stop and not p.drive.armed and
                   now - max(self.since, p.drive.telemetry.last_motion) >= 0.8
                   for p in self.drivers)

    def line_clear(self, p):
        t = p.drive.telemetry
        if (t.charging or t.on_track is not True or t.piece not in (wire.LINE, wire.APPROACH)
                or t.lane != self.entries[p.number].lane):
            return False
        # A parked car may stop reporting. Always require its last position at
        # the line, plus visual confirmation in live mode, even after a long wait.
        if monotonic() - t.last_speed > 1.2:
            return not self.c.demo
        return t.measured == 0

    def poll(self):
        if self.phase in ("Lobby", "Finished"):
            return
        now = monotonic()
        roster = self.drivers
        if self.entries.keys() != {p.number for p in roster}:
            self.c.stop_all("Players changed. Ready up again.")
            return
        for p in roster:
            d = p.drive
            if not d or d.lost or d.closing or not d.ready or d.telemetry.charging:
                self.c.stop_all("Vehicle unavailable. Check the lineup.")
                return
            if d.last_input and now - d.last_input > INPUT_TIMEOUT:
                self.c.stop_all("Controller input stalled. Ready up again.")
                return
        if self.phase == "Formation":
            if now - self.since >= 45:
                self.c.stop_all("Formation timed out. Check the oval and direction.")
            elif any(p.brake > DEAD_ZONE for p in roster):
                self.c.stop_all("Formation stopped by brake.")
            return
        if self.phase not in ("Lineup", "Countdown"):
            return

        settled = self.settled() if self.phase == "Lineup" else True
        for p in roster:
            e = self.entries[p.number]
            d = p.drive
            if (not settled or not self.line_clear(p) or d.arm_error()
                    or (self.phase == "Countdown" and d.telemetry.last_motion > self.since)):
                e.confirmed = False
            elif self.c.demo:
                e.confirmed = True
        if not all(e.confirmed for e in self.entries.values()):
            if self.phase == "Countdown":
                self.change("Lineup", "Countdown cancelled. Recheck the start line.")
            return
        if self.phase == "Lineup":
            self.change("Countdown", "Everyone is on the starting grid.")
        elif now - self.since >= 3:
            for p in roster:
                if p.drive.arm():
                    self.c.stop_all("Start cancelled. Check all vehicles.")
                    return
                # The first departure is worth zero, even after a manual correction.
                entry = self.entries[p.number]
                entry.course = Oval(anchored=True, previous=wire.LINE, departing=True)
                entry.laps = 0
            self.change("Racing", "GO! Use R2 to accelerate.")

    def status(self, p):
        entry = self.entries.get(p.number)
        if self.phase == "Lobby":
            return "Ready" if entry else "Press to ready up"
        if not entry:
            return "Waiting"
        if self.phase == "Formation":
            if entry.arrived:
                return "At line · holding"
            if not entry.course.anchored:
                return "Finding start line"
            return f"Formation · {entry.course.turns}/4 turns"
        if self.phase in ("Lineup", "Countdown"):
            lane = entry.lane + 1
            return f"Lane {lane} · " + ("Confirmed" if entry.confirmed else "Check line")
        if p.number == self.winner:
            return "Winner"
        return f"Laps  {entry.laps} / {self.laps}"

    def hint(self, p):
        key = "Enter" if p.pad == "Keyboard" else "Cross"
        if self.phase == "Lobby":
            n = len(self.entries)
            return (f"{n}/{len(self.drivers)} ready. Place cars at the line in separate lanes. "
                    f"{key} to {'cancel' if p.number in self.entries else 'ready up'}. Last ready starts movement.")
        if self.phase == "Formation":
            return "Automatic lap · Stay clear. Cars will stop at the start line. Brake or Options to stop all."
        if self.phase == "Lineup":
            if not self.settled():
                return "Wait until all vehicles have stopped before touching the track."
            misplaced = [f"P{q.number}" for q in self.drivers if not self.line_clear(q)]
            if misplaced:
                return f"Check all cars have stopped. Align {', '.join(misplaced)} at the stripe in the indicated lane."
            return (f"Check each car is stopped at the line in its lane. Reposition if needed. "
                    f"Each player presses {key} to confirm.")
        if self.phase == "Countdown":
            return f"{self.count()}   ·   Hold the line. Keep both triggers released."
        if self.phase == "Finished":
            return f"Player {self.winner} wins! Press {key} for a rematch."
        return "GO! Accelerate now." if monotonic() - self.since < 2 else "Race in progress. Options or Space stops everyone."

    def count(self):
        return max(1, math.ceil(3 - (monotonic() - self.since)))
