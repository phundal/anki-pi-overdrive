"""Per-vehicle speed test evidence, separate from racing and fixed-speed trials."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median

from .protocol import MAX_SPEED, TEST_SPEEDS, TURBO_SPEED
from .track import CurveHistory

DEFAULT_CEILING = 1200
CEILINGS = (TEST_SPEEDS.start, MAX_SPEED, DEFAULT_CEILING, TURBO_SPEED, TEST_SPEEDS[-1])
GOALS = (MAX_SPEED, TURBO_SPEED)


def layout(track):
    return [[s.piece, s.kind, s.reverse] for s in track.sections]


class SpeedTest:
    def __init__(self, drive, track, ceiling, now):
        car, t = drive.vehicle, drive.telemetry
        self.drive = drive
        self.vehicle = car
        self.ceiling = ceiling
        self.target = TEST_SPEEDS.start
        self.rows = []
        self.data = dict(started=datetime.now(timezone.utc).isoformat(), name=car.name, tag=car.tag,
                         firmware=t.firmware, battery_mv=t.mv, layout=layout(track), ceiling=ceiling,
                         laps=self.rows, repeats=[])
        self.start = self.last_fix = now
        self.gap = 0.
        self.start_lane = self.lane = None
        self.offsets = []
        self.speeds = []
        self.assist = None

    def position(self, telemetry, now):
        self.gap = max(self.gap, now - self.last_fix)
        self.last_fix = now
        self.lane = telemetry.tracked_lane + 1
        if self.start_lane is None:
            self.start_lane = self.lane
        self.offsets.append(telemetry.optical)
        self.speeds.append(telemetry.measured)

    def sample(self, now):
        result = dict(target_mm_s=self.target, written_mm_s=self.drive.test_written or None,
                      median_mm_s=median(self.speeds) if self.speeds else None,
                      peak_mm_s=max(self.speeds, default=None), fixes=len(self.speeds), lane=self.lane,
                      start_lane=self.start_lane, min_offset_mm=min(self.offsets, default=None),
                      max_offset_mm=max(self.offsets, default=None),
                      max_gap_s=round(max(self.gap, now-self.last_fix), 3),
                      elapsed_s=round(now-self.start, 3))
        if self.assist:
            result["curve_assist"] = self.assist
        return result

    def complete(self, crossing, now):
        row = self.sample(now)
        row.update(evidence=crossing.evidence, missed=crossing.missed)
        self.rows.append(row)
        return row

    def advance(self, now, *, repeat=False):
        self.assist = None
        if not repeat:
            self.target += TEST_SPEEDS.step
        self.start = self.last_fix = now
        self.speeds.clear()
        self.offsets.clear()
        self.gap = 0.
        self.start_lane = self.lane
        self.lane = None


class Profiles:
    """Keep all attempts, including incomplete ones. Only write after disarming."""
    def __init__(self, store):
        self.store = store
        self.runs = {}
        self.pending = False
        self.error = ""
        if store:
            try:
                self.runs = store.load_profiles()
            except (ValueError, OSError, RecursionError):
                self.error = "Could not read performance profiles. Check the file and reopen Calibration."

    def record(self, test, reason, interrupted):
        test.data.update(result=reason, interrupted=interrupted)
        self.runs.setdefault(test.vehicle.key, []).append(test.data)
        self.pending = True

    def save(self):
        if self.pending and self.store and not self.error:
            try:
                self.store.save_profiles(self.runs)
            except OSError:
                self.error = "Profile save failed. Check disk space. Review this attempt in Reports."
            else:
                self.pending = False

    def on_track(self, vehicle, track):
        if not vehicle or not track:
            return []
        route = layout(track)
        return [r for r in self.runs.get(vehicle.key, ()) if r["layout"] == route]

    def curve_samples(self, drive, track):
        """Carry forward only direct, near-target calibration evidence."""
        history = CurveHistory(track)
        firmware = drive.telemetry.firmware
        if firmware is None:
            return []
        for run in self.on_track(drive.vehicle, track):
            if run.get("firmware") != firmware:
                continue
            for lap in run["laps"]:
                samples = lap.get("curves_cm")
                if not isinstance(samples, list) or lap.get("evidence") != "optical" or not near_target(lap):
                    continue
                for sample in samples:
                    if isinstance(sample, list) and sample and sample[0] == lap.get("lane"):
                        history.add(sample)
        return history.snapshot()


def near_target(row):
    """Count only completed laps with a meaningful sample near the requested speed."""
    target = row["target_mm_s"]
    return ("evidence" in row and not row.get("curve_assist") and row["fixes"] >= 3
            and abs(row["median_mm_s"] - target) <= .05 * target)
