"""Optical fixes identify tiles. Wheel reports delimit them and determine turn direction."""
from __future__ import annotations

from dataclasses import dataclass, field
from math import cos, sin, pi, ceil
from statistics import median

from . import protocol as w

# On the test oval, the first code on 34 arrives about 0.90 s before
# the boundary at 180 mm/s. The second arrives only about 0.06 s before it.
APPROACH_REMAINING_MM = 165
LAST_MARK_REMAINING_MM = 15
BUMPER_SETTINGS = range(10, 91, 5)
DEFAULT_BUMPER_MM = 45
# A 560 mm straight takes 1.12 s at the 500 mm/s recovery limit.
RACE_CONFIRM_SECONDS = 1.25


class TrackingGap(ValueError):
    """The current lap cannot be proved from these readings."""

# Conservative windows around the two short sections and regular pieces on
# the test oval. Reject the gaps between these ranges instead of guessing.
def wheel_kind(wheels: tuple[int, int] | None, *, expected: Section | None = None,
               optical: tuple[int, bool] | None = None, paired_curve=False) -> str:
    if wheels is None:
        raise ValueError("No wheel distances. Check the firmware and rescan.")
    left, right = wheels
    mean = (left + right) / 2
    delta = left - right
    if 5 <= abs(delta) <= 13 and 29 <= mean <= 58:
        return "L" if delta < 0 else "R"
    # Guardian reported 37/41 cm on known left curves, one centimetre
    # short of the standalone threshold. Require map agreement, or two
    # distinct forward codes on the same curve during a new scan.
    if abs(delta) == 4 and 29 <= mean <= 58:
        turn = "L" if delta < 0 else "R"
        if expected and expected.kind == turn and optical == (expected.piece, expected.reverse):
            return turn
        if not expected and paired_curve and optical and optical[0] in w.CURVES:
            return turn
    if abs(delta) <= 3:
        if 18 <= mean <= 26:
            return "F"
        if 30 <= mean <= 38:
            return "A"
        if 50 <= mean <= 62:
            return "S"
    raise TrackingGap(f"Ambiguous wheel distances {left}/{right} cm. Check the track.")


@dataclass(frozen=True)
class Section:
    piece: int
    kind: str
    reverse: bool = False

    def __post_init__(self):
        valid = ((self.kind in ("L", "R") and self.piece in w.CURVES)
                 or (self.kind == "S" and self.piece in w.STRAIGHTS)
                 or (self.kind == "F" and self.piece == w.LINE)
                 or (self.kind == "A" and self.piece == w.APPROACH))
        if not valid:
            raise ValueError("Optical code and wheel geometry disagree. Rescan.")

    @property
    def mm(self):
        return {"A": 340, "F": 220, "S": 560}.get(self.kind, pi * 140)

    def arc_delta(self, offset):
        # A quarter turn adds pi/2 times the radial displacement.
        return {"L": 1, "R": -1}.get(self.kind, 0) * offset * pi / 2


@dataclass(frozen=True)
class Circuit:
    sections: tuple[Section, ...]
    path: tuple = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        s = self.sections
        if (not 7 <= len(s) <= 65 or s[0].kind != "F" or s[-1].kind != "A"
                or any(p.kind in ("A", "F") for p in s[1:-1])):
            raise ValueError("Expected a single start straight and a complete circuit.")
        object.__setattr__(self, "path", self.layout(self.tiles, closed=True))

    @staticmethod
    def layout(tiles, closed=False):
        # Walk square tile cells from the start, heading east. Midpoints are
        # the connectors. The exit must meet the entrance with the same heading.
        x = y = 0
        dx, dy = 1, 0
        used, path = set(), []
        for tile in tiles:
            if (x,y) in used:
                raise ValueError("The map overlaps. Check the track and rescan.")
            used.add((x,y))
            path.append((x, y, dx, dy, tile.kind))
            if tile.kind == "L":
                dx, dy = dy, -dx
            elif tile.kind == "R":
                dx, dy = -dy, dx
            x, y = x+dx, y+dy
        if closed and (x, y, dx, dy) != (0, 0, 1, 0):
            raise ValueError("The loop did not close. Check the track and rescan.")
        return tuple(path)

    @property
    def tiles(self):
        # F and A share one physical straight.
        return self.sections[:-1]

    @property
    def description(self):
        return "34/33 " + " ".join(f"{s.piece}{s.kind}" for s in self.tiles[1:])

    def point(self, i, fraction, offset=0.0):
        """Point on a physical tile in grid units. Positive offset is driver right."""
        return self.coordinate(self.path[i], fraction, offset)

    @staticmethod
    def coordinate(tile, fraction, offset=0.0):
        x, y, dx, dy, kind = tile
        if kind not in ("L","R"):
            return x + (fraction-.5)*dx - offset*dy, y + (fraction-.5)*dy + offset*dx
        sign = 1 if kind == "R" else -1
        a = fraction*pi/2
        radius = .5 - sign*offset
        u, v = radius*sin(a)-.5, sign*(.5-radius*cos(a))
        return x + u*dx - v*dy, y + u*dy + v*dx

    def location(self, index, fraction, offset=0.0):
        section = self.sections[index]
        if section.kind == "A":
            return self.point(0, fraction*340/560, offset)
        if section.kind == "F":
            return self.point(0, (340+fraction*220)/560, offset)
        return self.point(index, fraction, offset)


@dataclass(frozen=True)
class Pass:
    at: float
    evidence: str
    missed: int
    confirmed_at: float
    mixed_lane: bool = False
    assisted: bool = False


@dataclass
class CurveAssist:
    """Hold the reduced speed until two independent optical fixes agree."""
    slot: int
    lane: int
    offset: float
    deadline: float
    first: tuple | None = None

    def confirmed(self, index, t, *, racing=False):
        if t.last_position > self.deadline or not t.on_track or not t.measured:
            raise ValueError("Missing optical confirmation after curve assist.")
        if not racing and (t.tracked_lane != self.lane or t.lane != self.lane
                           or t.lateral.pending is not None or abs(t.optical-self.offset) > 9):
            raise ValueError("Lost the lane during curve assist.")
        # Reacquisition has no map index until 33. Use the same boundary
        # counter on both sides of that anchor so it is processed only once.
        fix = (t.transitions if self.slot < 0 else index), fraction(t), t.piece
        if self.first is None:
            self.first = fix
            if racing:
                # A timely first optical fix buys one interval for the next
                # independent mark. Pings, wheels and repeats cannot renew it.
                self.deadline = max(self.deadline, t.last_position + RACE_CONFIRM_SECONDS)
            return False
        # Curves have two or three codes per row. Moving sideways alone
        # can shift the fractional position without reaching another mark.
        return (fix[0] != self.first[0] or
                (fix[2] == self.first[2] and fix[1] - self.first[1] > (.25 if racing else 0)))


def fraction(t: w.Telemetry) -> float:
    if t.piece in w.CURVES:
        index, count = (t.location % 2, 2) if t.location < 20 else ((t.location-20) % 3, 3)
    else:
        count = {w.LINE: 1, w.APPROACH: 2}.get(t.piece, 3)
        index = t.location % count
    f = (index + .5) / count
    return 1-f if t.flags & 0x40 else f


class CurveHistory:
    """Bounded samples for one vehicle, firmware and track. Lanes here are 1–4."""
    def __init__(self, circuit, samples=()):
        self.sections = circuit.sections
        self.by_slot = {}
        for sample in samples:
            self.add(sample)

    def add(self, sample):
        if (not isinstance(sample, (list, tuple)) or len(sample) != 4
                or any(type(x) is not int for x in sample)):
            return
        lane, index, left, right = sample
        if (not 1 <= lane <= 4 or not 0 < index < len(self.sections)-1
                or not 5 <= abs(left-right) <= 13 or not 29 <= (left+right)/2 <= 58
                or self.sections[index].kind != ("L" if left < right else "R")):
            return
        readings = self.by_slot.setdefault((lane, index), [])
        readings.append((left, right))
        del readings[:-8]

    def snapshot(self):
        return [[lane, i, l, r] for (lane, i), readings in self.by_slot.items() for l, r in readings]

    def matches(self, lane, index, wheels):
        readings = self.by_slot.get((lane, index), ())
        if len(readings) < 2:
            return False
        left, right = wheels
        a = median(l for l, _ in readings)
        b = median(r for _, r in readings)
        # Use real pairs for the centre distance. The two marginal medians
        # can come from different laps. Whole-cm wheel reports can be half
        # a cm from an even-sample median. The live reference still caps
        # each wheel at 4 cm and the paired mean must be within 2 cm.
        total = median(l+r for l, r in readings)
        limit = 4
        if sum(abs(left-l) <= 4 and abs(right-r) <= 4 for l, r in readings) >= 2:
            limit += .5
        return (abs(left-a) <= limit and abs(right-b) <= limit
                and abs(left+right-total) <= 4 and abs(left-right) <= abs(a-b)+7)

    def matches_at_speed(self, lane, index, wheels, reference, speed, full_straight):
        """Bound extra wheel separation without widening the centre path."""
        readings = self.by_slot.get((lane, index), ())
        if speed < 1050 or len(readings) < 3:
            return False
        left, right = wheels
        # At higher speeds the outer wheel can travel farther and the
        # inner less. Require agreement with both the live lap and history.
        limit = 18 if speed >= 1150 else 17
        mean_tolerance = 2
        if abs(left-right) > limit and full_straight and speed >= 1100 and len(readings) >= 5:
            # At the end of a fully read straight, Big Bang's 57/37
            # averaged 47 cm against a 47.5 cm reference. Require a
            # tighter centre distance for any additional wheel spread.
            limit = 20
            mean_tolerance = 1
        if abs(left-right) > limit:
            return False
        a, b = reference
        return (abs(left+right-a-b) <= 2*mean_tolerance
                and abs(left+right-median(l+r for l, r in readings)) <= 2*mean_tolerance
                and abs(left-a) <= 6 and abs(right-b) <= 6
                and abs(left-median(l for l, _ in readings)) <= 6
                and abs(right-median(r for _, r in readings)) <= 6)


class LapReference:
    """Corroborate missed curve IDs against this car's earlier optical lap."""
    def __init__(self, circuit, samples=(), *, racing=False):
        self.sections = circuit.sections
        self.racing = racing
        self.curves = CurveHistory(circuit, samples)
        self.candidates = []
        self.learned = []
        self.optical_speed = 0
        self.straight_codes = 0
        self.reference = None
        self.reference_offsets = {}
        self.from_grid = False
        self.offsets = {}
        self.offset = None
        self.curve_lanes = {}
        self.curve_offsets = {}
        self.changing_on_curve = False
        self.mixed_lane = False
        self.pending_lane = False
        self.exits = {}
        self.paired_straight = False
        self.unread_straight = None
        self.provisional_curve = False
        self.assisted = False
        self.speed_curves = {}
        self.confirming = False
        self.lane = None

    def position(self, t, first, forward, repeated):
        changed = self.lane is not None and self.lane != t.tracked_lane
        if changed:
            self.mixed_lane = True
        self.lane = t.tracked_lane
        self.pending_lane = t.lateral.pending is not None
        if self.racing or not self.pending_lane:
            self.offset = t.optical
        if self.racing and t.piece in w.CURVES:
            # Sample once per longitudinal mark, independent of notification rate.
            if first:
                self.curve_offsets.clear()
                self.changing_on_curve = False
            if (changed and not first) or t.lane != self.lane:
                self.changing_on_curve = True
            progress = fraction(t)
            if not self.curve_offsets or progress > max(self.curve_offsets):
                self.curve_offsets[progress] = t.optical
        self.optical_speed = t.measured or 0
        if t.piece in w.STRAIGHTS:
            if first:
                self.straight_codes = 1
            elif self.straight_codes and forward:
                self.straight_codes += 1
            elif not (self.racing and repeated):
                # A second row at the same mark neither advances nor breaks
                # a driver's forward sequence on the straight.
                self.straight_codes = 0

    def exit(self, index, t, observed, paired, elapsed):
        wheels = t.wheels
        if index == 0 and observed and self.lane is None:
            # The previous crossing's 33 is also this lap's departure fix.
            self.lane, self.offset = t.tracked_lane, t.optical
            if self.racing:
                self.pending_lane = t.lateral.pending is not None
        self.offsets[index] = self.offset
        if self.sections[index].kind == "S" and paired:
            self.paired_straight = True
        if (self.racing and self.sections[index].kind == "S" and not observed and self.reference
                and self.exits.get(index-1, (None, False))[1] and elapsed and .33 <= elapsed <= 1.4
                and abs(wheels[0]-wheels[1]) <= 2 and 104 <= sum(wheels) <= 120
                and all(abs(x-y) <= 2 for x, y in zip(wheels, self.reference[index]))):
            self.unread_straight = index
        if self.sections[index].kind in ("L", "R"):
            # A pass can change the radius partway through this bend. Use
            # the observed path for wheel checks, but only apply lane-specific
            # history when the bend itself has a consistent lane.
            offsets = self.curve_offsets.values()
            if offsets:
                self.offsets[index] = sum(offsets) / len(offsets)
            if self.lane is not None and not self.pending_lane and not self.changing_on_curve:
                self.curve_lanes[index] = self.lane+1
                if elapsed is not None and observed and 5 <= abs(wheels[0]-wheels[1]) <= 13:
                    self.candidates.append([self.lane+1, index, *wheels])
            self.curve_offsets.clear()
            self.changing_on_curve = False
        self.exits[index] = wheels, bool(observed)

    def expected_wheels(self, index):
        """Shift the previous arc to the observed path, in centimetres."""
        left, right = self.reference[index]
        before, current = self.reference_offsets.get(index), self.offsets.get(index)
        if before is None or current is None:
            return left, right
        change = self.sections[index].arc_delta(current-before)/10
        return left+change, right+change

    def matches_fast_curve(self, index, t, elapsed):
        left, right = t.wheels
        if (not self.reference or self.from_grid or not 14 <= abs(left-right) <= 20
                or not self.exits.get(0, (None, False))[1]
                or self.sections[index].kind != ("L" if left < right else "R")
                or index not in self.curve_lanes or t.tracked_lane != self.lane or not t.on_track
                or not 0 <= t.last_transition - t.last_position <= 1.25):
            return False
        a, b = self.expected_wheels(index)
        if (abs(left-right) == 14 and (t.measured or 0) >= 850
                and abs(left-a) <= 2 and abs(right-b) <= 2 and abs((left+right)-(a+b)) <= 2):
            return True
        # A speed reply during acceleration can lag behind the last optical
        # fix. Require independent support from travel between two boundaries.
        if not elapsed or self.optical_speed < 750 or (t.measured or 0) < 750:
            return False
        speed = 5 * (left+right) / elapsed  # mean wheel cm to mm/s
        # Use actual travel and a fresh optical fix, never the target speed.
        # Record exactly which slot passed the tighter centre-path check so
        # the finish check can retain its 4 cm per-wheel rule everywhere else.
        slowest = min(speed, self.optical_speed, t.measured)
        full_straight = (min(self.optical_speed, t.measured) >= 1150
                         and t.last_transition - t.last_position <= .6
                         and t.piece in w.STRAIGHTS and self.straight_codes == 3
                         and self.sections[index-1].kind == "S" and self.exits[index-1][1])
        if ((self.racing or not self.mixed_lane) and t.last_transition - t.last_position <= 1.
                and max(speed, self.optical_speed, t.measured) <= 1.12 * slowest
                and self.curves.matches_at_speed(self.lane+1, index, t.wheels, (a, b), slowest, full_straight)):
            self.speed_curves[index] = round(speed)
            return True
        if abs(left-right) > 16 or abs(left-a) > 4 or abs(right-b) > 4:
            return False
        # A single optical sample can dip below 800. Require a full
        # straight, close speed agreement and independent wheel speed.
        if self.optical_speed < 800 and not (
                t.piece in w.STRAIGHTS and self.straight_codes == 3 and speed >= 800
                and abs(speed-self.optical_speed) <= .1*self.optical_speed):
            return False
        return (speed >= 750 and abs(speed-self.optical_speed) <= .25*self.optical_speed
                and self.curves.matches(self.lane+1, index, t.wheels))

    def can_assist(self, index, t, elapsed):
        """A single suspect bend can justify slowing, never a new reference."""
        left, right = t.wheels
        if self.from_grid and (self.offset is None or abs(self.offset-self.reference_offsets[index]) > 9):
            return False
        if (self.assisted or not self.reference or not elapsed or not self.exits.get(0, (None, False))[1]
                or not 13 <= abs(left-right) <= 22 or not 29 <= (left+right)/2 <= 58
                or self.sections[index].kind != ("L" if left < right else "R")
                or (self.mixed_lane and not self.racing) or index not in self.curve_lanes or not t.on_track
                or t.lane != self.lane or t.tracked_lane != self.lane or t.lateral.requested is not None
                or not 0 <= t.last_transition-t.last_position <= 1.1):
            return False
        a, b = self.expected_wheels(index)
        # The outside wheel must grow as the inside shrinks. Reject extra
        # distance on both wheels, a reversed turn or a different radius.
        if ((left-a)*(right-b) > 0 or abs(left+right-a-b) > 5
                or max(abs(left-a), abs(right-b)) > 8):
            return False
        readings = self.curves.by_slot.get((self.lane+1, index), ())
        if (not readings or abs(left+right-median(l+r for l, r in readings)) > 5
                or abs(left-right) < median(abs(l-r) for l, r in readings) + 4):
            return False
        observed = self.exits[index][1]
        if not observed and (len(readings) < 2 or self.straight_codes != 3 or t.piece not in w.STRAIGHTS):
            return False
        # Require strong same-lane history for the widest splits. The
        # observed speed and time between exits must independently fit.
        if abs(left-right) > 18 and (len(readings) < 4 or abs(left+right-a-b) > 2
                                    or self.optical_speed < 1100):
            return False
        speed = 5 * (left+right) / elapsed
        slowest = min(self.optical_speed, t.measured or 0, speed)
        # Skull's 49/34 cm turn took 360 ms at a reported 1394 mm/s.
        # A fully read preceding straight and strong matching history allow
        # 25% spread for a throttle cut only, still within 85 ms of prediction.
        supported = (self.racing and not observed and len(readings) >= 3
                     and self.sections[index-1].kind == "S" and self.exits[index-1][1]
                     and abs(left+right-a-b) <= 4 and abs(left-right) <= 18)
        ratio = 1.25 if supported else 1.2
        return (slowest >= (550 if observed else 680)
                and max(self.optical_speed, t.measured, speed) <= ratio * slowest
                and abs(elapsed - 5*(left+right)/self.optical_speed) <= .085)

    def matches_unread_approach(self, t):
        # Big Bang can miss both 34 codes after two silent bends. Require
        # all three codes on the last straight and a learned arc for every
        # turn. Never combine this with a marginal turn or a skewed approach.
        left, right = t.wheels
        if (self.provisional_curve or (self.mixed_lane and not self.racing)
                or self.straight_codes != 3 or t.piece not in w.STRAIGHTS
                or not t.on_track or self.optical_speed < 800 or (t.measured or 0) < 750
                or not 0 <= t.last_transition - t.last_position <= 1.55
                or abs(left-right) > 2 or not 32 <= (left+right)/2 <= 36):
            return False
        for i, section in enumerate(self.sections):
            if section.kind in ("L", "R"):
                lane = self.curve_lanes.get(i) if self.racing else self.lane+1
                if not self.curves.matches(lane, i, self.exits[i][0]):
                    return False
        return True

    def can_confirm(self, t):
        # All exits must be present and in order (enforced by Navigator).
        # A fresh optical 33 is still mandatory after this check.
        if (not self.reference or len(self.exits) != len(self.sections) or not self.paired_straight
                or self.lane is None or not self.exits[0][1]
                or (not self.racing and (self.pending_lane or self.lane != t.tracked_lane))):
            return False
        if self.from_grid and (not self.assisted or not self.exits[len(self.sections)-1][1]):
            return False
        if self.exits[len(self.sections)-1][1]:
            # A driver can lift or use a lower speed limit after an assist.
            # At lower speed require every optical section, including 34.
            fully_read = self.assisted and all(seen for _, seen in self.exits.values())
            if not 0 <= t.last_transition - t.last_position <= .45 or not t.measured:
                return False
            if t.measured < 700 and not fully_read:
                return False
        elif not self.matches_unread_approach(t):
            return False
        left, right = t.wheels
        if not 30 <= (left+right)/2 <= 38 or abs(left-right) > 5:
            return False
        missed = consecutive = 0
        for i in range(1, len(self.sections)):
            wheels, seen = self.exits[i]
            if i not in self.speed_curves and any(
                    abs(a-b) > 4 for a, b in zip(wheels, self.expected_wheels(i))):
                return False
            if seen or self.sections[i].kind == "A":
                consecutive = 0
            else:
                missed += 1
                consecutive += 1
                # One unread straight can be bracketed by two real fixes.
                # Never combine it with an inferred start/finish.
                straight = (self.racing and self.assisted and self.unread_straight == i
                            and self.exits[i+1][1] and self.exits[len(self.sections)-1][1])
                if (not straight and self.sections[i].kind not in ("L", "R")) or consecutive > 2 or missed > 4:
                    return False
        return True

    def finish(self, direct, mixed):
        # Only learn optically identified turns between two real exits on
        # a direct return. Never feed recovered or interrupted laps back in.
        if mixed:
            # A race can have passes on every lap. Accept a reference when
            # all sections were read and every bend has its own known lane.
            direct = (direct and self.racing and len(self.exits) == len(self.sections)
                      and all(seen for _, seen in self.exits.values())
                      and all(i in self.curve_lanes for i, s in enumerate(self.sections) if s.kind in ("L", "R")))
        self.learned = self.candidates if direct else []
        self.candidates = []
        for sample in self.learned:
            self.curves.add(sample)
        if direct and len(self.exits) == len(self.sections):
            self.from_grid = False
            self.reference = {i: wheels for i, (wheels, _) in self.exits.items()}
            self.reference_offsets = self.offsets
        self.offsets = {}
        self.offset = None
        self.curve_lanes.clear()
        self.curve_offsets.clear()
        self.changing_on_curve = False
        self.mixed_lane = self.pending_lane = False
        self.exits.clear()
        self.unread_straight = None
        self.speed_curves.clear()
        self.straight_codes = 0
        self.confirming = self.provisional_curve = self.paired_straight = False
        self.assisted = False
        self.lane = None


class Navigator:
    """Build a course or follow a verified one. Feed one notification at a time.

    The cursor points at the section under the reader. An exit packet belongs
    to that section. Only a matching exit can advance it. Never score a timer.
    """
    def __init__(self, circuit=None, *, staged=False, park=False, high_speed=False, curve_samples=(),
                 progressive=False, assist=False, racing=False, grid_start=False):
        self.circuit = circuit
        enabled = high_speed and staged and not park and circuit is not None
        self.racing = enabled and racing and not progressive
        self.grid_start = self.racing and grid_start
        self.formation = None
        self.fast = LapReference(circuit, curve_samples, racing=self.racing) if enabled else None
        self.progressive = progressive and self.fast is not None
        self.allow_assist = assist and self.fast is not None
        self.park = park
        self.scan = []
        self.staged = staged
        self.rejoining = ""
        self.gap_reason = ""
        self._reset_progress()

    def _reset_progress(self):
        self.assist = None
        self.departure_deadline = None
        self.index = None
        self.observed = None
        self.paired_codes = False
        self.first_offset = None
        self.seeking = 0
        self.awaiting = False
        self.stripe_time = None
        self.approach = False
        self.pending = None
        self.last_fix = self.last_exit = None
        self.missing = self.hits = 0
        self.progress = 0.0
        self.last_index = None
        self.last_fraction = 0.0
        self.last_raw = None
        self.last_boundary = None
        self.approaching = None

    @property
    def expected(self):
        if self.circuit and self.index is not None:
            return self.circuit.sections[self.index]
        return None

    @property
    def sparse(self):
        return self.circuit is not None and self.hits < ceil((len(self.circuit.sections)-2) / 2)

    def check_lap_evidence(self):
        if self.sparse:
            raise TrackingGap("Too few optical checks to verify the lap.")

    def rejoin(self, t, now, reason):
        """Discard only this driver's unverified partial lap, never a scored lap."""
        if (not self.racing or not self.allow_assist or self.assist or self.rejoining
                or self.last_fix is None or not t.on_track or t.charging or not t.measured
                or t.lane is None or t.flags is None or t.flags & 0x20
                or not 0 <= now-t.last_position <= 1.1 or not self._on_route(t)):
            return False
        # Drop the suspect lap's samples but retain previously verified
        # geometry. One noisy bend must not disable assist on the next lap.
        self.fast.finish(False, self.fast.mixed_lane)
        self._reset_progress()
        self.formation = None
        self.grid_start = False
        self.last_fix = t.last_position
        self.gap_reason = self.rejoining = str(reason)
        self.assist = CurveAssist(-1, t.tracked_lane, t.optical, min(now+1.5, t.last_position+2))
        return True

    def _on_route(self, t):
        return any(s.piece == t.piece and s.reverse == bool(t.flags & 0x40) for s in self.circuit.sections)

    def read(self, t, boundary):
        """Live and replay use the same manual-race recovery rules."""
        self.gap_reason = ""
        if self.rejoining:
            if boundary:
                self.seeking += 1
                if self.seeking > len(self.circuit.sections):
                    raise ValueError("Could not find the stripe in one circuit.")
                return
            if t.lane is None or t.flags is None or t.flags & 0x20 or not t.on_track or not self._on_route(t):
                raise ValueError("Lost the mapped route during recovery.")
            self.last_fix = t.last_position
            if t.piece != w.LINE:
                if self.assist and self.assist.confirmed(self.index, t, racing=True):
                    self.assist = None
                return
            # Let position() check this optical 33 once. It starts a fresh
            # lap without earning credit or resetting the confirmation clock.
            self.rejoining = ""
            self.seeking = 0
        try:
            return self.transition(t) if boundary else self.position(t)
        except TrackingGap as error:
            now = t.last_transition if boundary else t.last_position
            if boundary and t.wheels and (abs(t.wheels[0]-t.wheels[1]) > 22
                                          or not 30 <= sum(t.wheels) <= 126):
                raise
            if not self.rejoin(t, now, error):
                raise
            if not boundary and t.piece == w.LINE:
                # A late 33 is too late to count but still starts a clean lap.
                self.rejoining = ""
                self.position(t)

    @property
    def needs_stripe(self):
        return self.fast is not None and self.fast.confirming

    def confirmation_expired(self, now):
        return self.needs_stripe and now - self.stripe_time > (.5 if self.approach else .35)

    def grid_approach(self):
        """Only the final, optically identified approach on a verified map."""
        return (self.park and self.expected is not None and self.expected.kind == "A"
                and self.observed == (w.APPROACH, self.expected.reverse))

    def _complete(self, now, evidence):
        # The 34 exit is the line. Confirmation can be a section later.
        mixed = assisted = False
        if self.fast:
            assisted = self.fast.assisted
            mixed = self.fast.mixed_lane or self.fast.pending_lane
            self.fast.finish(evidence == "optical" and self.approach and not assisted, mixed)
        result = Pass(self.stripe_time, evidence, self.missing, now, mixed, assisted)
        self.awaiting = False
        self.stripe_time = None
        self.missing = self.hits = 0
        return result

    def position(self, t):
        now = t.last_position
        if t.lane is None or t.flags is None or t.flags & 0x20:
            raise ValueError("Unknown or reverse code. Check placement and direction.")
        if self.departure_deadline is not None:
            if now > self.departure_deadline or (t.measured or 0) < 500:
                raise ValueError("No timely departure code. Check the track and retry.")
            self.departure_deadline = None
        if (self.pending or self.awaiting) and self.last_fix is not None and now - self.last_fix > 2:
            raise ValueError("No timely optical confirmation of the line.")
        self.last_fix = now
        optical = (t.piece, bool(t.flags & 0x40))
        if self.observed and self.observed != optical:
            raise TrackingGap("Missing piece boundary. Check the direction and rescan.")
        if (self.seeking == 1 and self.last_boundary is None and not self.observed
                and self.index == 1 and t.piece == w.LINE):
            # A short first exit from a parked reader could have been the
            # remaining part of 34. A live 33 disambiguates that departure.
            self.index = 0
        if self.index is None:
            # A first, unlabeled short exit can be either side of the
            # stripe. If a normal tile follows, find a fresh line first.
            if self.approaching == (w.APPROACH, None) and t.piece != w.LINE:
                self.approaching = None
            if self.approaching and t.piece != w.LINE:
                raise ValueError("No stripe after the start approach. Check the scan direction.")
            if t.piece == w.LINE:
                if self.seeking and not self.approaching:
                    raise ValueError("Missing start approach. Check direction.")
                self.index = 0
            elif self.staged and self.seeking == 0 and self.circuit and t.piece == self.circuit.sections[1].piece:
                # A reader already over the stripe can miss the departure half.
                self.index = 1
        expected = self.expected
        if expected and (expected.piece, expected.reverse) != optical:
            raise TrackingGap(f"Expected piece {expected.piece}, saw {t.piece}. Check direction or rescan.")
        if self.assist and self.assist.confirmed(self.index, t, racing=self.racing):
            self.assist = None
        progress = fraction(t)
        forward = (progress > self.last_fraction and
                   (t.optical == self.first_offset or (self.racing and t.piece in w.STRAIGHTS)))
        if self.fast:
            displaced = t.tracked_lane != self.fast.lane or t.lateral.pending is not None
            if self.needs_stripe and (self.confirmation_expired(now) or (not self.racing and displaced)):
                raise TrackingGap("Late or displaced stripe reading after missed codes.")
            self.fast.position(t, not self.observed, forward, repeated=progress == self.last_fraction)
        if not self.observed:
            self.first_offset = t.optical
            self.paired_codes = False
        elif forward:
            self.paired_codes = True
        self.observed = optical
        self.last_index, self.last_fraction = self.index, progress
        self.progress = self.last_fraction
        if self.pending:
            self.pending = None
            return self._complete(now, "wheel pair + next tile")
        if self.awaiting and t.piece == w.LINE:
            if self.assist:
                raise ValueError("Insufficient optical checks after curve assist.")
            if self.needs_stripe:
                return self._complete(now, "mapped wheels + stripe" if self.approach else "learned curves + stripe")
            if self.circuit is None:
                self.circuit = Circuit(tuple(self.scan))
            return self._complete(now, "optical")
        return None

    def _quick_departure(self, t, elapsed):
        # Skull reported the 34 and 33 exits 119.958 ms apart. Only the
        # identified departure after an already confirmed crossing qualifies.
        return (self.fast and .11 <= elapsed < .12 and self.index == 0 and not self.awaiting
                and self.observed and self.observed[0] == w.LINE and self.approach
                and self.last_exit < self.last_fix < t.last_transition
                and t.on_track and (t.measured or 0) >= 1100 and t.wheels
                and abs(t.wheels[0]-t.wheels[1]) <= 2 and 40 <= sum(t.wheels) <= 48)

    def _wide_bend(self, t, elapsed):
        if not (self.fast and t.wheels and self.expected.kind in ("L", "R")):
            return False
        # Leave well-supported speed tests at full power. Under manual
        # control a growing split can also prompt an earlier throttle trim.
        matches = self.fast.matches_fast_curve(self.index, t, elapsed)
        if self.progressive and (matches or abs(t.wheels[0]-t.wheels[1]) <= 13):
            return matches
        if self.allow_assist and self.fast.can_assist(self.index, t, elapsed):
            self.fast.assisted = True
            self.fast.speed_curves[self.index] = round(5 * sum(t.wheels) / elapsed)
            deadline = min(t.last_transition+1.25, t.last_position+2)
            self.assist = CurveAssist(self.index, t.tracked_lane, t.optical, deadline)
            return True
        return matches

    def transition(self, t):
        now = t.last_transition
        elapsed = now - self.last_exit if self.last_exit is not None else None
        if elapsed is not None and elapsed < .12 and not self._quick_departure(t, elapsed):
            if t.wheels == self.last_raw:
                return None
            raise ValueError("Overlapping boundary reports. Check the track.")
        if self.assist:
            # When the first fix after an unread bend is the final mark
            # on 34, the next optical 33 can be the second positive fix.
            at_approach = (self.racing and self.expected.kind == "A" and self.observed
                           and self.assist.first is not None and self.index == self.assist.slot+2)
            if now > self.assist.deadline or (self.index > self.assist.slot+1 and not at_approach):
                raise ValueError("Missing optical confirmation after curve assist.")
            if not self.observed:
                if (self.expected.kind not in ("L", "R") or not t.wheels
                        or wheel_kind(t.wheels) != self.expected.kind
                        or any(abs(a-b) > 4 for a, b in zip(t.wheels, self.fast.expected_wheels(self.index)))):
                    raise ValueError("Unexpected wheel travel during curve assist.")
        self.last_exit, self.last_raw = now, t.wheels
        if self.pending:
            raise ValueError("Missed the segment after a possible crossing.")
        if self.departure_deadline is not None:
            raise ValueError("Missed the departure code. Check the track and retry.")
        obs, self.observed = self.observed, None
        if (self.progressive or self.grid_start) and self.last_fix is None and t.wheels:
            # A restart can carry old wheel travel into the first exit.
            # Only a live, correctly oriented 33 can validate that case.
            left, right = t.wheels
            mean = (left+right)/2
            if self.progressive and self.seeking == 0 and 50 <= mean <= 62 and abs(left-right) <= 3:
                self.seeking, self.index = 1, 0
                self.departure_deadline = now + .45
                return None
            # When both stripe codes are unread, require the short exit
            # and a timely optical match on the next tile. The verified grid
            # can include the whole of 34 from before parking.
            initial_exit = (self.index == 1 if self.progressive else
                            self.approaching == (w.APPROACH, None))
            if (self.seeking == 1 and initial_exit and self.last_boundary is None
                    and .25 <= elapsed <= .55 and 18 <= mean <= 26 and abs(left-right) <= 3):
                self.last_boundary = now
                self.index = 1
                self.approaching = None
                self.seeking = 2
                self.departure_deadline = now + .55
                return None
        # The first exit may represent only the part of the tile after the
        # parked reader. Do not use it to score or estimate tile length.
        if self.index is None:
            self.seeking += 1
            if self.approaching:
                if self.approaching[1] is not None and wheel_kind(t.wheels) == "F" and not obs:
                    if self.circuit is None:
                        # The two zones are printed on a single tile. The
                        # observed approach supplies its parsing direction.
                        self.scan.append(Section(w.LINE, "F", self.approaching[1]))
                    self.last_boundary = now
                    self.index = 1
                    return None
                if self.grid_start:
                    raise ValueError("Missed the initial stripe. Ready up for a fresh formation lap.")
                raise ValueError("Missed the initial stripe. Stage just behind it and retry.")
            self.approaching = obs if obs and obs[0] == w.APPROACH else None
            if (self.grid_start and self.formation and self.seeking == 1
                    and self.approaching == (w.APPROACH, self.circuit.sections[-1].reverse)
                    and t.wheels and abs(t.wheels[0]-t.wheels[1]) <= 3 and 60 <= sum(t.wheels) <= 76):
                # The launch completes the last, previously parked section.
                # Use this lap for throttle reduction only. A first-lap assist
                # still requires a live departure, history and both finish codes.
                self.fast.reference = {i: pair for i, (pair, _) in self.formation.items()}
                self.fast.reference[len(self.circuit.sections)-1] = t.wheels
                self.fast.reference_offsets = {i: offset for i, (_, offset) in self.formation.items()}
                self.fast.from_grid = True
            if not obs and self.seeking == 1 and t.wheels:
                left, right = t.wheels
                if self.staged and self.circuit and abs(left-right) <= 3 and 30 <= (left+right)/2 <= 38:
                    # After parking just before the stripe, the wheels can
                    # include the part of 34 travelled before stopping. A
                    # fresh 33 still has to establish the unscored departure.
                    self.approaching = (w.APPROACH, None)
                    return None
                if abs(left-right) <= 3 and 1 <= (left+right)/2 <= (29 if self.progressive else 26):
                    if self.circuit:
                        self.index = 1
                    else:
                        # A partial first exit has no known length. Require
                        # an actual 33 before accepting the first scan tile.
                        self.approaching = (w.APPROACH, None)
                    return None
            if not self.circuit and not self.approaching:
                # Rolling start. The first exit may contain distance
                # accumulated before parking. Discard this partial loop,
                # checking later sections until the 34/33 start is found.
                if self.seeking > 1:
                    kind = wheel_kind(t.wheels, optical=obs, paired_curve=self.paired_codes)
                    if obs:
                        Section(obs[0], kind, obs[1])
                    elif kind == "A":
                        self.approaching = (w.APPROACH, None)
                elif not t.wheels:
                    raise ValueError("No initial wheel readings. Check the firmware.")
            if self.seeking > (len(self.circuit.sections) if self.circuit else 64):
                raise ValueError("No start stripe in one circuit. Place the car at the line.")
            return None
        if self.needs_stripe:
            raise TrackingGap("Missing optical 33 after a marginal approach.")
        if self.fast and t.wheels:
            self.fast.exit(self.index, t, obs, bool(obs and self.paired_codes), elapsed)
            if self.expected.kind == "A":
                skew = abs(t.wheels[0] - t.wheels[1]) > 3
                if self.sparse or skew or self.fast.provisional_curve:
                    self.fast.confirming = self.fast.can_confirm(t)
                    if self.fast.provisional_curve and not self.needs_stripe:
                        if not obs:
                            raise TrackingGap("Missed the approach code (34) after a marginal curve.")
                        raise TrackingGap("Insufficient evidence after a marginal curve.")
        if self.needs_stripe:
            kind = "A"
        elif self._wide_bend(t, elapsed):
            self.fast.provisional_curve = True
            kind = self.expected.kind
        elif self.index == 0 and not self.awaiting and obs and self.last_boundary is None:
            # Firmware 11866 can report the entire start straight (54/56)
            # on its first exit after a stop. Only the initial optical 33
            # can establish this departure. Never widen wheel_kind for laps.
            mean = sum(t.wheels)/2 if t.wheels else 0
            initial_straight = not self.seeking and 50 <= mean <= 62
            # Thermo included a short run-up before 33 (30/29 cm).
            # Only the initial, unscored exit can include this extra travel.
            run_up = (self.fast and not self.seeking and 26 < mean <= 30
                      and now - self.last_fix <= .25 and (t.measured or 0) >= 550)
            if (not t.wheels or abs(t.wheels[0]-t.wheels[1]) > 3
                    or not (0 < mean <= 26 or initial_straight or run_up)):
                raise ValueError("Invalid first start-line boundary.")
            kind = "F"
        else:
            kind = wheel_kind(t.wheels, expected=self.expected, optical=obs, paired_curve=self.paired_codes)
        self.last_boundary = now
        if self.expected and self.expected.kind != kind:
            raise TrackingGap(f"Wheel geometry {kind} conflicts with mapped {self.expected.kind}.")
        if obs:
            section = Section(obs[0], kind, obs[1])
        elif self.circuit is None and kind == "F" and self.awaiting and self.approach:
            self.circuit = Circuit(tuple(self.scan))
        elif self.circuit is None:
            raise ValueError("A scan tile had no optical ID. Clean the track and retry.")
        elif kind != "F":
            self.missing += 1
        if self.circuit is None:
            if len(self.scan) >= 65 or (kind == "F" and self.scan):
                raise ValueError("Invalid start sequence. Rescan the circuit.")
            self.scan.append(section)
            if kind != "A":
                Circuit.layout(self.scan)
        if kind in ("S","L","R") and obs:
            self.hits += 1
        result = None
        if kind == "A":
            self.stripe_time = now
            if self.circuit is None:
                Circuit(tuple(self.scan))  # geometry must close before accepting the stripe
            elif not self.needs_stripe:
                self.check_lap_evidence()
            self.index = 0
            self.awaiting = True
            self.approach = bool(obs)
            if self.park:
                if not obs or self.last_fix is None or now - self.last_fix > 2:
                    raise ValueError("No fresh approach code at the line. Reposition and retry.")
                if self.circuit is None:
                    self.circuit = Circuit(tuple(self.scan))
                # Brake here. Waiting for a code on the far half would
                # drive much of a car length beyond the start line.
                return self._complete(now, "grid stop")
        elif kind == "F":
            if self.awaiting:
                if self.last_fix is None or now-self.last_fix > 2:
                    raise ValueError("Optical signal stale at the line.")
                if self.approach:
                    result = self._complete(now, "approach + wheels")
                else:
                    # The two short wheel segments alone are insufficient.
                    # Require the correct first tile after the line as well.
                    self.pending = self.stripe_time
            self.index = 1
        else:
            self.index += 1
        self.progress = 0.0
        return result

    def marker(self, t, now):
        """Predict within one section for display only. Freeze on stale fixes."""
        if not self.circuit or self.last_index is None:
            return None
        age = max(0, now-t.last_position)
        stale = age > 1.2 or t.on_track is False
        if stale:
            return self.last_index, self.last_fraction, True
        interval = now - max(t.last_position, t.last_transition)
        section = self.circuit.sections[self.index]
        mm = section.mm + section.arc_delta(t.lateral.display_mm(now) or 0.)
        f = min(1, self.progress + max(0,interval) * (t.measured or 0) / mm)
        return self.index, f, False


class QuickLineup(Navigator):
    """Find the next stripe on a known circuit. Never produce a scored lap."""
    def __init__(self, circuit):
        super().__init__(circuit, park=True)
        self.candidates = set(range(len(circuit.sections)))
        self.needs_fix = False

    def _match(self, indices):
        self.candidates = set(indices)
        if not self.candidates:
            raise ValueError("Readings disagree with the saved map. Check direction or rescan.")
        self.index = next(iter(self.candidates)) if len(self.candidates) == 1 else None

    @property
    def speed(self):
        # Acquire a position and negotiate the approach at low speed. Accelerate
        # only on a unique match away from the stripe.
        cruising = not self.needs_fix and self.expected and self.expected.kind in ("S", "L", "R")
        return w.LINEUP_SPEED if cruising else w.CRAWL_SPEED

    def position(self, t):
        now = t.last_position
        if t.lane is None or t.flags is None or t.flags & 0x20:
            raise ValueError("Unknown lane or reverse direction.")
        reading = (t.piece, bool(t.flags & 0x40))
        if self.observed and self.observed != reading:
            raise ValueError("Missed a piece boundary.")
        sections = self.circuit.sections
        self._match(i for i in self.candidates if (sections[i].piece, sections[i].reverse) == reading)
        first = self.last_fix is None
        self.needs_fix = False
        self.last_fix, self.observed = now, reading
        self.last_index = self.index
        self.progress = self.last_fraction = fraction(t)
        if t.piece == w.LINE:
            # A car already on the stripe (often the scout) can hold where it
            # is. Only a fresh reading after ready is used. Check alignment by eye.
            if not first:
                raise ValueError("Missed the start approach.")
            return Pass(now, "already at line", 0, now)

    def transition(self, t):
        now = t.last_transition
        if self.last_exit is not None and now - self.last_exit < .12:
            if t.wheels == self.last_raw:
                return
            raise ValueError("Overlapping boundary reports.")
        first = self.last_exit is None
        self.last_exit, self.last_raw = now, t.wheels
        if not self.observed:
            if first:
                # The reader may have started between the final code and an exit.
                return
            # Hold a slow, straight course over one missed ordinary section
            # only if its slot was unique and the wheel exit agrees. The next
            # code still has to match. Never infer either half of the stripe.
            if (self.needs_fix or self.last_fix is None or not self.expected
                    or self.expected.kind not in ("L", "R", "S")):
                raise ValueError("No optical check for a section.")
            self.needs_fix = True
        if now - self.last_fix > 2:
            raise ValueError("Stale optical reading.")
        sections = self.circuit.sections
        if not first:
            kind = wheel_kind(t.wheels, expected=self.expected, optical=self.observed)
            self._match(i for i in self.candidates if sections[i].kind == kind)
        if self.observed and self.observed[0] == w.APPROACH:
            # Starting partway along 34 leaves only a partial straight to measure.
            # Never use a short wheel packet alone as evidence of the grid.
            if first and (not t.wheels or abs(t.wheels[0]-t.wheels[1]) > 3
                          or not 0 < sum(t.wheels)/2 <= 38):
                raise ValueError("Invalid first approach boundary.")
            return Pass(now, "grid stop", 0, now)
        self._match(i+1 for i in self.candidates if i+1 < len(sections))
        self.observed = None
        self.progress = 0.0
        self.seeking += 1
        if self.seeking >= len(sections):
            raise ValueError("Could not locate the start in one circuit.")


class RollingFormation(Navigator):
    """Find the stripe anywhere on the saved route, then do one full parking lap."""
    def __init__(self, circuit):
        super().__init__(circuit, staged=True, park=True)
        self.locator = QuickLineup(circuit)
        self.crossed_approach = False
        self.measurements = {}
        self.single_turns = 0

    def baseline(self, lane):
        """Only a fully read, settled lap can support first-lap curve assist."""
        if (lane is None or not self.grid_approach() or len(self.measurements) != len(self.circuit.sections)-1
                or any(abs(offset-w.LANES[lane]) > 9 for _, offset in self.measurements.values())):
            return None
        return self.measurements.copy()

    def position(self, t):
        if self.locator:
            if self.crossed_approach:
                if t.piece != w.LINE or t.last_position - self.last_exit > 2:
                    raise ValueError("Missing 33 at formation departure.")
            elif not self.locator.position(t):
                self.last_fix = t.last_position
                return
            # A verified 33 (including a car starting on 33) anchors the
            # unscored lap. Acquisition never schedules a parking brake.
            self.locator = None
        return super().position(t)

    def transition(self, t):
        if self.locator:
            if self.crossed_approach:
                raise ValueError("Missing 33 at formation departure.")
            if (self.locator.last_exit is None and self.locator.observed
                    and self.locator.observed[0] == w.APPROACH and t.wheels
                    and 0 <= t.last_transition - self.last_fix <= 2):
                # The first wheel report may include travel before this run.
                # Skull reported 145/83 cm just 59 ms after optical 34.
                # Discard that distance only while seeking the initial 33.
                # No map advance, braking or lap credit until a real fix.
                self.crossed_approach = True
                self.last_exit = t.last_transition
                return
            self.crossed_approach = bool(self.locator.transition(t))
            self.last_exit = self.locator.last_exit
            return
        slot = self.index
        single_turn = (not self.paired_codes and self.expected and self.expected.kind in ("R", "L")
                       and not self.single_turns and t.wheels and 5 <= abs(t.wheels[0]-t.wheels[1]) <= 13)
        measured = (self.observed and t.wheels and t.lateral.pending is None and t.optical == self.first_offset
                    and (self.paired_codes or single_turn or slot == 0 and 36 <= sum(t.wheels) <= 52))
        if super().transition(t):
            # Only the timed brake before this boundary can qualify the grid.
            raise ValueError("Passed the grid before braking. Ready up for another lap.")
        if measured and self.index != slot:
            if single_turn:
                self.single_turns += 1
            self.measurements[slot] = t.wheels, t.optical

    def marker(self, t, now):
        if self.locator:
            return self.locator.marker(t, now)
        return super().marker(t, now)
