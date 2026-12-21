"""Low-speed mapping, formation and line starts on a verified flat circuit."""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from time import monotonic

from . import protocol as wire
from .drive import CRAWL_SPEED, DEAD_ZONE, INPUT_TIMEOUT, POSITION_TIMEOUT, RECOVERY_AFTER
from .performance import Profiles
from .track import (APPROACH_REMAINING_MM, BUMPER_SETTINGS, DEFAULT_BUMPER_MM, LAST_MARK_REMAINING_MM,
                    Navigator, QuickLineup, RollingFormation, fraction, wheel_kind)

COUNTDOWN_SECONDS = 3


def brake_delay(measured, setback, *, simulated=False):
    """Estimate time to issue STOP after the first mark on approach 34."""
    # Allow one observed BLE round trip for reports, polling and command
    # delivery. A vehicle still slowing from cruise covers extra ground.
    speed = max(CRAWL_SPEED, measured)
    radio_delay = 0 if simulated else .060
    extra = (speed - CRAWL_SPEED) ** 2 / (2 * wire.AUTO_ACCEL)
    braking = CRAWL_SPEED ** 2 / (2 * wire.BRAKE_DECEL)
    remaining = APPROACH_REMAINING_MM - setback - extra - braking - radio_delay * speed
    return max(0, remaining / CRAWL_SPEED)


@dataclass
class Entry:
    course: Navigator
    lane: int | None = None
    arrived: bool = False
    confirmed: bool = False
    laps: int = 0
    last_fix: float = 0.0
    recovered: int = 0
    brake_at: float | None = None
    assigned: int | None = None
    aligned: bool = False
    parked_exit: int | None = None


class Race:
    """One shared track and one verified grid for either lineup method."""
    def __init__(self, console, laps=5, *, quick=False):
        self.c = console
        self.quick = quick
        self.laps = laps
        self.phase = "Lobby"
        self.entries = {}
        self.since = 0.0
        self.winner = None
        self.track = None
        self.scout = None
        self.bumpers = {}
        self.profiles = Profiles(console.store)
        self.practice = {}
        self.merging = None
        self.retry_reason = ""

    def curve_samples(self, drive):
        samples = self.profiles.curve_samples(drive, self.track)
        if samples and self.c.trace:
            self.c.trace(drive.vehicle.tag, "curve_seed", json.dumps(samples))
        return samples

    def driving_course(self, drive, *, progressive=False, grid_start=False):
        return Navigator(self.track, staged=True, high_speed=True, curve_samples=self.curve_samples(drive), assist=True,
                         progressive=progressive, racing=self.c.race is self and not self.c.calibrate,
                         grid_start=grid_start)

    @staticmethod
    def follow(drive, nav, t, boundary):
        previous = nav.assist
        deadline = previous.deadline if previous else None
        rejoining = nav.rejoining
        crossing = nav.read(t, boundary)
        if nav.assist is not previous:
            drive.curve_assist(nav.assist)
        elif previous and previous.deadline > deadline:
            remaining = previous.deadline - t.last_position
            drive._report("curve_progress", f"piece {t.piece} · {remaining:.2f}s to confirm forward progress")
        if nav.gap_reason:
            drive._report("lap_unverified", nav.gap_reason)
        if (rejoining or nav.gap_reason) and not nav.rejoining:
            drive._report("race_synced", "optical 33")
        return crossing

    def _practice(self, p, t, boundary):
        # Free drive can start anywhere. Wait for the stripe and a clean lap
        # before offering help. Never score or enforce the route in practice.
        nav = self.practice.get(p.number)
        if nav is None:
            if boundary or t.piece != wire.LINE or not self.track:
                return
            nav = self.practice[p.number] = self.driving_course(p.drive)
        try:
            self.follow(p.drive, nav, t, boundary)
        except ValueError as exc:
            self.practice.pop(p.number, None)
            if p.drive.curve_limit or nav.assist:
                self.navigation_error(f"P{p.number} · {exc}")

    def bumper(self, p):
        return self.bumpers.get(p.drive.vehicle.key, DEFAULT_BUMPER_MM)

    def can_adjust_bumper(self, p):
        if not (self.track and p.drive and p.drive.ready and not p.drive.closing):
            return False
        if self.phase == "Lobby":
            return not self.entries and not any(q.drive and (q.drive.armed or q.drive.need_stop)
                                               for q in self.drivers)
        return (self.phase == "Lineup" and not self.pair and p.number in self.entries
                and not self.entries[p.number].confirmed and self.settled())

    def adjust_bumper(self, p, *, earlier):
        if not self.can_adjust_bumper(p):
            return
        value = self.bumper(p) + (1 if earlier else -1) * BUMPER_SETTINGS.step
        if value not in BUMPER_SETTINGS:
            return
        self.bumpers[p.drive.vehicle.key] = value
        self.c.tell(f"P{p.number} brake offset set to {value} mm for the next lineup.")
        if self.c.store:
            try:
                self.c.store.save_bumpers(self.bumpers)
            except OSError:
                self.c.tell("Bumper setting changed for this session only. Could not save.", True)

    @property
    def drivers(self):
        return [p for p in self.c.players if p.pad]

    def change(self, phase, message):
        self.phase, self.since = phase, monotonic()
        self.c.tell(message)
        if self.c.trace:
            self.c.trace("", "phase", phase)

    def reset(self):
        self.scout = None
        self.merging = None
        self.retry_reason = ""
        self.entries.clear()
        self.practice.clear()
        self.phase = "Lobby"
        self.winner = None

    @property
    def pair(self):
        return not self.c.calibrate and len(self.drivers) == 2

    @property
    def retry(self):
        return bool(self.retry_reason and self.phase == "Lobby" and self.pair
                    and all(p.drive and p.drive.ready and not p.drive.closing for p in self.drivers))

    @property
    def method(self):
        if self.pair:
            return "Two-player formation"
        return "Quick Lineup" if self.quick else "Formation Lap"

    def toggle_lineup(self):
        if self.pair:
            self.c.tell("Two drivers always use one formation lap and lanes 2 and 3.")
            return
        if self.phase != "Lobby" or self.entries:
            self.c.tell("Cancel readiness or stop before switching the lineup method.", True)
            return
        self.quick = not self.quick
        self.c.tell(f"{self.method} selected.")

    def navigation_error(self, message):
        if self.phase == "Quick lineup":
            # Falling back must never turn a failed approach into more motion.
            self.quick = False
            message = f"Quick Lineup · {message} Formation Lap selected."
        self.c.stop_all(message)

    def request_scan(self, p):
        if self.phase == "Scan setup":
            self.reset()
            self.c.tell("Scan cancelled.")
            return
        if self.phase != "Lobby" or self.entries:
            self.c.tell("Cancel readiness or stop the race before scanning the track.", True)
            return
        if not p.pad or not p.drive or not p.drive.ready or p.drive.closing:
            self.c.tell("Connect a vehicle to scan the track.", True)
            return
        if any(q.drive and (q.drive.armed or q.drive.need_stop) for q in self.drivers):
            self.c.tell("Wait for all cars to stop first.", True)
            return
        self.scout = p.number
        self.change("Scan setup", f"P{p.number} selected to scan the circuit.")

    def confirm(self, p):
        if self.phase == "Scan setup":
            if p.number != self.scout or not p.drive:
                return
            error = p.drive.arm()
            if error:
                self.c.tell(error, True)
                return
            self.entries[p.number] = Entry(Navigator(park=True))
            self.change("Scanning", f"P{p.number} scanning. Keep the track clear.")
            p.drive.formation_speed(300)
            return
        if self.phase == "Finished":
            self.reset()
            self.c.tell(f"Rematch. Ready up for {self.method}.")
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
            if self.pair:
                return  # The grid is verified from the cars, never by a button.
            if not all(q.drive and q.number in self.entries for q in self.drivers):
                self.c.stop_all("Players changed. Ready up again.")
                return
            if not self.settled() or not self.line_clear(p):
                self.c.tell("Wait for all vehicles to stop. Check the start line and lane.", True)
                return
            self.entries[p.number].confirmed = True
            self.c.tell(f"P{p.number} confirmed at the start line.")
            return

        if self.c.track_step or not self.track:
            self.c.tell("Scan and confirm the track before lining up.", True)
            return
        course = QuickLineup(self.track) if self.quick else Navigator(self.track, staged=True, park=True)
        self.entries[p.number] = Entry(course)
        self.c.tell(f"P{p.number} ready for {self.method}.")
        roster = self.drivers
        if not roster or any(q.number not in self.entries for q in roster):
            return
        if any(not q.drive or q.drive.arm_error() for q in roster):
            self.c.stop_all("Check the controllers and release all triggers. Ready up again.")
            return
        if self.pair:
            # Draw once per ready roster. Lobby join order never fixes a player's lane.
            for q, lane in zip(roster, random.sample((1, 2), 2)):
                self.entries[q.number] = Entry(RollingFormation(self.track), assigned=lane)
        quick = self.quick and not self.pair
        self.retry_reason = ""
        self.change("Quick lineup" if quick else "Formation",
                    f"{self.method} started. Brake or Options stops everyone.")
        for q in roster:
            if q.drive.arm():
                self.c.stop_all("Could not line up. Check all vehicles.")
                return
            assigned = self.entries[q.number].assigned
            q.drive.grid_formation = assigned is not None
            if assigned is not None and self.c.trace:
                self.c.trace(q.drive.vehicle.tag, "grid_lane", str(assigned+1))
            # Give stationary cars a chance to report the stripe before rolling.
            q.drive.formation_speed(0 if quick else wire.LINEUP_SPEED)

    def position(self, p, t):
        self._update(p, t, False)

    def transition(self, p, t):
        self._update(p, t, True)

    def check_quick_position(self, p, entry, now):
        d = p.drive
        if d.position_expired(now, entry.last_fix):
            message = d.position_message(entry.last_fix)
        elif now - (entry.course.last_exit or d.started or self.since) > 6:
            message = "No piece boundary for 6s."
        else:
            return True
        self.navigation_error(f"P{p.number} · {message}")
        return False

    def _park(self, p, entry, reason):
        if entry.assigned is not None:
            if reason != "early brake" or not entry.aligned or not self._centered(p, entry):
                self.navigation_error(f"P{p.number} could not verify the grid. Ready up for a new lap.")
                return
            entry.parked_exit = p.drive.telemetry.transitions
        if self.c.trace:
            self.c.trace(p.drive.vehicle.tag, "grid_brake", f"{reason}, setback {self.bumper(p)} mm")
        p.drive.stop()
        entry.brake_at = None
        entry.arrived = True
        self.c.tell(f"P{p.number} stopping. Wait for the other vehicles.")
        if all(e.arrived for e in self.entries.values()):
            self.change("Lineup", "Checking both cars at the stripe." if self.pair else
                        "Check the front bumpers once all vehicles stop.")

    def _approach(self, p, entry, t):
        # Never schedule from the starting partial lap, a wheel estimate,
        # or a scan. A scan must cross 34 to verify the complete map.
        if not entry.course.grid_approach():
            return
        if entry.assigned is not None and not entry.aligned:
            self.navigation_error(f"P{p.number} missed lane {entry.assigned+1}. Ready up for another lap.")
            return
        if self.phase == "Formation":
            try:
                entry.course.check_lap_evidence()
            except ValueError as exc:
                self.navigation_error(f"P{p.number} · {exc}")
                return
        if fraction(t) > .5:
            # The last mark is already at the stripe. Never try to reverse.
            self._park(p, entry, "late approach")
        elif entry.brake_at is None and t.measured:
            delay = brake_delay(t.measured, self.bumper(p), simulated=self.c.demo)
            entry.brake_at = t.last_position + delay
            if self.c.trace:
                self.c.trace(p.drive.vehicle.tag, "grid_approach", f"{t.measured} mm/s, brake in {delay:.3f}s")

    def _update(self, p, t, boundary):
        if not p.drive or p.drive.closing or not p.drive.armed:
            return
        if not self.c.race and not self.c.track_step and not self.c.checking and self.phase == "Lobby":
            self._practice(p, t, boundary)
            return
        if self.phase not in ("Scanning", "Quick lineup", "Formation", "Racing") or p.number not in self.entries:
            return
        entry = self.entries[p.number]
        automatic = self.phase != "Racing"
        nav = entry.course
        if self.phase == "Quick lineup":
            now = t.last_transition if boundary else t.last_position
            if not self.check_quick_position(p, entry, now):
                return
            if not entry.last_fix and boundary and nav.last_exit is None:
                try:
                    kind = wheel_kind(t.wheels)
                except ValueError:
                    kind = None
                # Guardian can leave a short section before reading a code.
                # A fresh on-track status corroborates motion, never a stripe.
                short = kind in ("A", "F") and t.last_track_status >= p.drive.started
                if (short or kind in ("L", "R", "S")) and any(s.kind == kind for s in self.track.sections):
                    p.drive.extend_first_fix(now)
        elif not boundary:
            if automatic and t.last_position - (entry.last_fix or self.since) > POSITION_TIMEOUT:
                self.navigation_error(f"P{p.number} missed position reports. Check the track.")
                return
        missed_tile = (boundary and self.phase == "Racing" and nav.observed is None
                       and nav.expected and nav.expected.kind in ("S", "L", "R"))
        try:
            crossing = self.follow(p.drive, nav, t, boundary)
        except ValueError as exc:
            self.navigation_error(f"P{p.number} · {exc}")
            return
        if (missed_tile and nav.last_boundary == t.last_transition and nav.expected
                and nav.expected.kind in ("S", "L", "R")):
            p.drive.mapped_progress(t.last_transition)
        if not boundary:
            if self.phase == "Racing":
                entry.lane = t.tracked_lane
            if (self.phase == "Quick lineup" and not entry.last_fix and p.drive.started
                    and t.last_position-p.drive.started >= RECOVERY_AFTER and self.c.trace):
                self.c.trace(p.drive.vehicle.tag, "recovered",
                             f"first track code {t.piece} after {t.last_position-p.drive.started:.3f}s")
            entry.last_fix = t.last_position
        if automatic:
            if entry.assigned is not None and not boundary:
                entry.lane = t.lane
                if not self._centered(p, entry):
                    entry.aligned = False
                elif t.piece not in (wire.LINE, wire.APPROACH) and t.measured:
                    # Require evidence before the final approach as well as on 34.
                    entry.aligned = True
            elif not boundary:
                if entry.lane is None:
                    entry.lane = t.lane
                elif entry.lane != t.lane and self.phase in ("Quick lineup", "Formation"):
                    self.c.stop_all(f"P{p.number} changed lanes. Check vehicle placement.")
                    return
                if any(e is not entry and e.lane == t.lane for e in self.entries.values()):
                    self.c.stop_all("Two vehicles share a lane. Separate them before retrying.")
                    return
            if crossing:
                if self.phase == "Scanning":
                    p.drive.stop()
                    self.c.learned(nav.circuit, p.drive.vehicle.tag)
                    self.reset()
                    self.change("Lobby", f"Mapped {len(self.track.tiles)} pieces. Verify the layout and direction.")
                    return
                self._park(p, entry, crossing.evidence)
                return
            elif self.phase == "Quick lineup":
                if nav.needs_fix and self.c.trace:
                    self.c.trace(p.drive.vehicle.tag, "acquiring", "wheel exit matched, checking next piece")
                p.drive.formation_speed(nav.speed)
            elif ((not boundary and t.piece == wire.APPROACH and nav.index is not None)
                  or (nav.expected and nav.expected.kind == "A")):
                p.drive.formation_speed(CRAWL_SPEED)
            if not boundary and self.phase in ("Quick lineup", "Formation"):
                self._approach(p, entry, t)
        elif crossing:
            entry.laps += 1
            entry.recovered += int(crossing.evidence != "optical")
            self.c.tell(f"P{p.number} lap {entry.laps} · {crossing.evidence}")
            if self.c.trace:
                self.c.trace(p.drive.vehicle.tag, "lap", f"{entry.laps} {crossing.evidence}")
            if entry.laps >= self.laps:
                for q in self.drivers:
                    q.drive.stop()
                # A competitor may have crossed first, with evidence arriving later.
                if any((e.course.pending or e.course.awaiting) and e.laps == self.laps-1
                       for e in self.entries.values()):
                    self.change("Review", "Unresolved finish. Review the session before declaring a winner.")
                    return
                self.winner = p.number
                self.change("Finished", f"P{p.number} wins the race!")

    def settled(self):
        now = monotonic()
        return all(p.drive and not p.drive.need_stop and not p.drive.armed and
                   now - max(self.since, p.drive.telemetry.last_motion) >= 0.8
                   for p in self.drivers)

    @staticmethod
    def _centered(p, entry):
        t = p.drive.telemetry
        return (t.on_track and t.lane == entry.assigned and t.lateral.pending is None
                and abs(t.optical-wire.LANES[entry.assigned]) <= 9)

    def _distance(self, entry):
        """Approximate along-track separation for spacing only, never lap evidence."""
        if entry.arrived:
            return 0.
        nav = entry.course.locator or entry.course
        if nav.index is None:
            return None
        sections = self.track.sections
        return sum(s.mm for s in sections[:nav.index]) + sections[nav.index].mm*nav.progress

    def _form_pair(self, roster, now):
        # A lane swap at the same longitudinal position would steer the cars
        # into each other. Build a gap first, then move one car at a time.
        entries = [self.entries[p.number] for p in roster]
        moving = [i for i, e in enumerate(entries) if not e.arrived]
        needs = [i for i in moving if not self._centered(roster[i], entries[i])]
        if self.merging not in needs:
            self.merging = None
        slow = None
        if needs and all(e.lane is not None for e in entries):
            a, b = (self._distance(e) for e in entries)
            paths = [sorted((e.lane, e.assigned)) for e in entries]
            overlap = max(path[0] for path in paths) <= min(path[1] for path in paths)
            clear = not overlap
            if overlap and a is not None and b is not None:
                length = sum(s.mm for s in self.track.sections)
                gap = (a-b) % length
                clear = min(gap, length-gap) >= 500
                if not clear and len(moving) == 2:
                    slow = 1 if gap <= length/2 else 0
            if clear and all(e.arrived or now-e.last_fix <= 1.2 for e in entries):
                for i in needs:
                    if self.merging in (None, i) and roster[i].drive.formation_lane(entries[i].assigned, now):
                        self.merging = i
                        break
        for i in moving:
            e = entries[i]
            approach = e.course.expected and e.course.expected.kind == "A"
            crawl = i == slow or approach or roster[i].drive.acquire_deadline is not None
            speed = CRAWL_SPEED if crawl else wire.LINEUP_SPEED
            if roster[i].drive.target != speed:
                roster[i].drive.formation_speed(speed)

    def _grid_intact(self, p, entry):
        t = p.drive.telemetry
        return (entry.aligned and t.piece == wire.APPROACH and t.transitions == entry.parked_exit
                and self._centered(p, entry) and t.flags is not None
                and bool(t.flags & 0x40) == self.track.sections[-1].reverse
                and (fraction(t) < .5 or self.bumper(p) <= LAST_MARK_REMAINING_MM))

    def line_clear(self, p):
        t = p.drive.telemetry
        entry = self.entries[p.number]
        if entry.assigned is not None:
            # Hardware can acknowledge target zero while still slowing and
            # then stop sending position reports. Never trust silence alone.
            return (entry.arrived and self._grid_intact(p, entry)
                    and (t.measured == 0 or (p.drive.stop_ack and t.last_motion <= p.drive.stop_ack
                                            and monotonic()-p.drive.stop_ack >= 1.2)))
        if (t.charging or t.on_track is not True or t.piece not in (wire.LINE, wire.APPROACH)
                or t.lane != self.entries[p.number].lane):
            return False
        # A parked car may stop reporting. Always require its last position at
        # the line, plus visual confirmation in live mode, even after a long wait.
        if monotonic() - t.last_speed > 1.2:
            return not self.c.demo
        return t.measured == 0

    def poll(self):
        if self.phase in ("Lobby", "Finished", "Review"):
            return
        if self.phase in ("Scan setup", "Scanning"):
            p = self.c.players[self.scout - 1]
            if not p.pad or not p.drive or not p.drive.ready or p.drive.lost or p.drive.closing:
                self.c.stop_all("Scanner disconnected. Check the car.")
            elif self.phase == "Scanning":
                if any(q.brake > DEAD_ZONE for q in self.drivers):
                    self.c.stop_all("Scan stopped by brake.")
                elif monotonic() - self.since >= 45:
                    self.c.stop_all("Track scan timed out. Check the stripe and try again.")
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
            e = self.entries[p.number]
            if (e.assigned is not None and e.arrived and self.phase != "Racing"
                    and not self._grid_intact(p, e)):
                self.c.stop_all(f"P{p.number} left the grid. Ready up for another formation lap.")
                return
            if (self.phase == "Racing" and e.course.departure_deadline is not None
                    and now > e.course.departure_deadline):
                self.navigation_error(f"P{p.number} missed the first piece after the stripe. Ready up again.")
                return
            if self.phase == "Racing" and e.course.confirmation_expired(now):
                reason = "Missed the deadline for optical 33 after the approach."
                if e.course.rejoin(d.telemetry, now, reason):
                    try:
                        d.curve_assist(e.course.assist)
                    except ValueError as error:
                        self.navigation_error(f"P{p.number} · {error}")
                        return
                    d._report("lap_unverified", reason)
                else:
                    self.navigation_error(f"P{p.number} · {reason}")
                    return
        if self.phase in ("Formation", "Quick lineup"):
            if now - self.since >= 45:
                self.navigation_error("Lineup timed out. Check the circuit and direction.")
            elif any(p.brake > DEAD_ZONE for p in roster):
                self.c.stop_all("Lineup stopped by brake.")
            else:
                for p in roster:
                    e, d = self.entries[p.number], p.drive
                    if e.arrived:
                        continue
                    if not d.armed or not d.automatic:
                        self.c.stop_all("Lineup control interrupted. Check all vehicles.")
                        return
                    if self.phase == "Quick lineup" or e.assigned is not None:
                        if not self.check_quick_position(p, e, now):
                            return
                        if self.phase == "Quick lineup" and not d.target and now - self.since >= .25:
                            d.formation_speed(e.course.speed)
                    if e.brake_at is not None and now >= e.brake_at:
                        if (not e.course.grid_approach() or not d.telemetry.on_track
                                or now - e.last_fix > POSITION_TIMEOUT):
                            self.navigation_error(f"P{p.number} lost the start approach.")
                            return
                        self._park(p, e, "early brake")
                        if self.phase not in ("Formation", "Quick lineup"):
                            return
                if self.pair:
                    self._form_pair(roster, now)
            return
        if self.phase not in ("Lineup", "Countdown"):
            return

        settled = self.settled() if self.phase == "Lineup" else True
        if self.pair and self.phase == "Lineup" and now-self.since > 5 and (
                not settled or not all(self.line_clear(p) for p in roster)):
            self.c.stop_all("Could not verify both stops at the stripe. Ready up again.")
            return
        for p in roster:
            e = self.entries[p.number]
            d = p.drive
            if (not settled or not self.line_clear(p) or d.arm_error(race_start=True)
                    or (self.phase == "Countdown" and d.telemetry.last_motion > self.since)):
                e.confirmed = False
            elif self.pair or self.c.demo:
                e.confirmed = True
        if not all(e.confirmed for e in self.entries.values()):
            if self.phase == "Countdown":
                self.change("Lineup", "Countdown cancelled. Recheck the start line.")
            return
        if self.phase == "Lineup":
            self.change("Countdown", "Everyone is on the starting grid.")
        elif now - self.since >= COUNTDOWN_SECONDS:
            for p in roster:
                course = self.driving_course(p.drive, grid_start=self.pair)
                # Keep the cars disarmed through red and yellow. The first
                # controller sample after green applies only the current R2.
                if p.drive.arm(race_start=True):
                    self.c.stop_all("Start cancelled. Check all vehicles.")
                    return
                # The first departure is worth zero, even after a manual correction.
                entry = self.entries[p.number]
                if self.pair:
                    course.formation = entry.course.baseline(entry.lane)
                entry.course = course
                entry.laps = 0
                entry.arrived = False
                entry.assigned = None
                entry.last_fix = 0.
            self.change("Racing", "GO! Use R2 to accelerate.")

    def status(self, p):
        entry = self.entries.get(p.number)
        if p.drive and p.drive.recovering:
            return "Finding track code"
        if self.phase == "Scan setup" and self.scout == p.number:
            return "Confirm scan"
        if self.phase == "Scanning" and self.scout == p.number:
            if entry.course.index is None:
                return "Finding start line"
            return f"{len(entry.course.scan)} sections read"
        if self.phase == "Lobby":
            if not self.track:
                return "Scan track first"
            return "Ready" if entry else "Mark ready"
        if not entry:
            return "Waiting"
        if self.phase in ("Formation", "Quick lineup"):
            if entry.arrived:
                return f"Lane {entry.assigned+1} · parked" if entry.assigned is not None else "At line · holding"
            if entry.assigned is not None:
                lane = entry.assigned+1
                if not entry.aligned:
                    return f"Moving to lane {lane}"
                if entry.course.locator:
                    return f"Lane {lane} · find stripe"
                return f"Lane {lane} · {entry.course.index+1}/{len(self.track.sections)}"
            if self.phase == "Quick lineup":
                if not entry.last_fix:
                    return "Seeking first code"
                if entry.course.index is None or entry.course.needs_fix:
                    return "Locating vehicle"
                if entry.course.expected.kind == "A":
                    return "Approaching line"
                return f"To line · {len(self.track.sections)-entry.course.index} sections"
            if entry.course.index is None:
                return "Finding start line"
            return f"Formation · {entry.course.index+1}/{len(self.track.sections)}"
        if self.phase in ("Lineup", "Countdown"):
            lane = entry.lane + 1
            if entry.assigned is not None:
                if p.brake > DEAD_ZONE:
                    return f"Lane {lane} · Release L2"
                if self.phase == "Countdown" and p.gas > DEAD_ZONE:
                    return f"Lane {lane} · R2 held"
                return f"Lane {lane} · " + ("Ready" if entry.confirmed else "Settling")
            return f"Lane {lane} · " + ("Confirmed" if entry.confirmed else "Check line")
        if p.number == self.winner:
            return "Winner"
        if entry.course.rejoining:
            return f"{entry.laps}/{self.laps} · Finding stripe"
        return f"Laps  {entry.laps} / {self.laps}"

    def hint(self, p):
        key = "Enter" if p.pad == "Keyboard" else "Cross"
        if self.phase == "Racing" and p.drive and p.drive.recovering:
            return "Seeking the next track code. Speed limited, lane changes paused. Brake or Space to stop."
        if self.phase == "Racing":
            seeking = [f"P{n}" for n, e in self.entries.items() if e.course.rejoining]
            if seeking:
                return f"{' and '.join(seeking)} · Keep driving. Confirmed laps saved. Counting resumes at the next stripe."
        if self.phase == "Scan setup":
            key = "Enter" if self.c.players[self.scout-1].pad == "Keyboard" else "Cross"
            return f"Only P{self.scout} on track, just before stripe. Clear the track. {key} starts movement. Space cancels."
        if self.phase == "Scanning":
            return "Mapping one unscored circuit. Stay clear. Use L2, Options or Space to stop."
        if self.phase == "Review":
            return "Unresolved finish. Check the log. Press Space to reset."
        if self.phase == "Lobby":
            if not self.track:
                return "Select one connected car to map the track. Press T in keyboard demo or Square on its pad."
            n = len(self.entries)
            if self.retry:
                held = [f"P{q.number}" for q in self.drivers if max(q.gas, q.brake) > DEAD_ZONE]
                if held:
                    return f"{' and '.join(held)}, release R2 and L2. Both drivers must ready up again."
                return (f"{n}/2 ready. Check both cars and clear the track. Each driver presses {key} to retry. "
                        "The second press starts formation.")
            if self.pair:
                return (f"{n}/2 ready. Clear the track. {key} to {'cancel' if p.number in self.entries else 'ready up'}. "
                        "The formation lap starts when both drivers are ready.")
            stage = "Use separate lanes." if self.quick else "Stage at stripe in separate lanes."
            return (f"{n}/{len(self.drivers)} ready. {stage} "
                    f"{key} to {'cancel' if p.number in self.entries else 'ready up'}. Last ready starts movement.")
        if self.phase == "Quick lineup":
            return "Moving to the next start line. Keep clear. Brake or Options to stop all."
        if self.phase == "Formation":
            if self.pair:
                lanes = "    ".join(f"P{q.number} → Lane {self.entries[q.number].assigned+1}" for q in self.drivers)
                return f"{lanes}     Unscored lap and automatic lineup. Keep clear."
            return "Automatic lap · Stay clear. Cars will stop at the start line. Brake or Options to stop all."
        if self.phase == "Lineup":
            if self.pair:
                held = [f"P{q.number}" for q in self.drivers if q.brake > DEAD_ZONE]
                if held:
                    return f"{' and '.join(held)}, release L2 to start the lights."
                return "Checking both stops. Countdown starts automatically."
            if not self.settled():
                return "Wait until all vehicles have stopped before touching the track."
            misplaced = [f"P{q.number}" for q in self.drivers if not self.line_clear(q)]
            if misplaced:
                return f"Once stopped, align {', '.join(misplaced)} by hand with front bumpers at the near edge of the stripe."
            return f"Check front bumpers at the near edge of the stripe. Adjust by hand if needed. {key} confirms."
        if self.phase == "Countdown":
            gas = "Up" if p.pad == "Keyboard" else "R2"
            return f"Hold {gas} to launch on green. Release it before green to stay stopped."
        if self.phase == "Finished":
            return f"Player {self.winner} wins! Press {key} for a rematch."
        return "GO! Accelerate now." if monotonic() - self.since < 2 else "Race in progress. Options or Space stops everyone."

    def count(self):
        return max(1, math.ceil(COUNTDOWN_SECONDS - (monotonic() - self.since)))

    def signal(self, now):
        if self.phase == "Racing":
            return "Green"
        return "Red" if now - self.since < COUNTDOWN_SECONDS / 2 else "Yellow"
