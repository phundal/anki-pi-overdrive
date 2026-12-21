"""Offline evidence for tuning. No feedback from observer marks to the car."""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean, median

from .performance import near_target
from .track import Pass, wheel_kind

MATCH_SECONDS = 1.25


@dataclass
class Trial:
    start: float
    name: str
    phase: str
    target: int = 0
    speed: int = 0
    ceiling: int = 0
    active_target: int = 0
    steps: list[dict] = field(default_factory=list)
    interrupted: dict | None = None
    marks: list[float] = field(default_factory=list)
    passes: list[Pass] = field(default_factory=list)
    samples: list[dict] = field(default_factory=list)
    live: int = 0
    mixed_lines: list[float] = field(default_factory=list)
    assisted_lines: list[float] = field(default_factory=list)
    outcome: str = ""
    end: float | None = None
    first_piece: int | None = None
    layout: str = ""
    last_fix: float | None = None
    gap: float = 0
    fixes: int = 0
    speeds: list[int] = field(default_factory=list)
    current: dict = field(default_factory=dict)
    readings: list[dict] = field(default_factory=list)
    last_boundary: float | None = None

    @property
    def mixed_laps(self):
        return len(self.mixed_lines)

    def reading(self, now, event, **fields):
        self.readings.append(dict(at_s=now, elapsed_s=round(now-self.start, 6), event=event,
                                  written_mm_s=self.active_target or None, **fields))

    def collect(self, t, now, collection, boundary):
        """Export every optical and wheel report, including duplicates and rejected exits."""
        nav = collection.nav
        fields = dict(on_track=t.on_track, speed_mm_s=t.measured, battery_mv=t.mv,
                      lane=t.tracked_lane+1 if t.tracked_lane is not None else None,
                      optical_mm=t.optical, raw_offset_mm=t.raw_offset,
                      fix_gap_s=round(now-self.last_fix, 6) if self.last_fix is not None else None)
        if boundary:
            self.boundary(t, now, nav)
            fields["slot"] = nav.index
            if self.last_boundary is not None:
                fields["exit_gap_s"] = round(now-self.last_boundary, 6)
            self.last_boundary = now
            if t.wheels:
                left, right = t.wheels
                fields.update(left_cm=left, right_cm=right, mean_cm=(left+right)/2, split_cm=left-right)
        else:
            self.position(t, now)
            fields.update(piece=t.piece, location=t.location, flags=t.flags,
                          raw_lane=t.lane+1 if t.lane is not None else None)
        result = collection.observe(t, boundary)
        if not boundary:
            fields["slot"] = collection.nav.index
        if result:
            fields["replay_event"], fields["detail"] = result
        self.reading(now, "boundary" if boundary else "position", **fields)

    def position(self, t, now):
        if not self.fixes:
            self.first_piece = t.piece
        self.fixes += 1
        if self.last_fix is not None:
            self.gap = max(self.gap, now - self.last_fix)
        self.last_fix = now
        self.speeds.append(t.measured)
        s = self.current
        s["fixes"] = s.get("fixes", 0) + 1
        s.update(piece=t.piece, lane=1+t.tracked_lane if t.tracked_lane is not None else "",
                 optical_mm=t.optical, raw_lane=1+t.lane if t.lane is not None else "",
                 location=t.location, flags=t.flags, speed_mm_s=t.measured)

    def boundary(self, t, now, nav):
        if (self.phase != "Data collection" and nav.last_exit is not None
                and now-nav.last_exit < .12 and t.wheels == nav.last_raw):
            return None
        item, self.current = self.current, {}
        if self.ceiling:
            item["target_mm_s"] = self.active_target or ""
        try:
            kind = wheel_kind(t.wheels, expected=nav.expected, optical=nav.observed, paired_curve=nav.paired_codes)
        except ValueError:
            kind = "?"
        left, right = t.wheels or ("", "")
        item.update(at_s=round(now, 4), slot=nav.index, fixes=item.get("fixes", 0),
                    expected=nav.expected.piece if nav.expected else None,
                    geometry=kind, left_cm=left, right_cm=right,
                    first_exit=int(not self.samples))
        self.samples.append(item)
        return item

    def compare(self):
        # A missed mark must not misalign every later pair. Match nearby
        # timestamps once, starting with the smallest absolute difference.
        candidates = sorted((abs(obs - p.at), i, j)
                            for i, p in enumerate(self.passes)
                            for j, obs in enumerate(self.marks)
                            if abs(obs - p.at) <= MATCH_SECONDS)
        pairs, used = {}, set()
        for _, i, j in candidates:
            if i not in pairs and j not in used:
                pairs[i] = self.marks[j]
                used.add(j)
        return pairs, [m for j, m in enumerate(self.marks) if j not in used]

    def attempt(self):
        first = self.samples[0] if self.samples else {}
        return dict(start_s=round(self.start, 4),
                    end_s=round(self.end, 4) if self.end is not None else None,
                    ceiling_mm_s=self.ceiling or None,
                    last_verified_target_mm_s=self.steps[-1]["target_mm_s"] if self.steps else None,
                    interrupted_target_mm_s=self.interrupted["target_mm_s"] if self.interrupted else None,
                    fixes=self.fixes, first_piece=self.first_piece,
                    boundaries=sum("geometry" in sample for sample in self.samples),
                    first_left_cm=first.get("left_cm"), first_right_cm=first.get("right_cm"),
                    live_laps=self.live, replay_laps=len(self.passes), mixed_laps=self.mixed_laps,
                    assisted_laps=len(self.assisted_lines), marks=len(self.marks),
                    result=self.outcome or ("disarmed" if self.end is not None else "no end event"))

    def summary(self, number):
        a = self.attempt()
        plan = "Quick Lineup" if self.phase == "Quick lineup" else "track scan"
        if self.target:
            plan = f"requested {self.target} lap{'s' if self.target != 1 else ''} at {self.speed} mm/s"
        if self.ceiling:
            plan = f"progressive speed test {self.speed} to {self.ceiling} mm/s"
        if self.phase == "Data collection":
            plan = f"data collection at {self.speed} mm/s"
        fixes = "1 fix" if self.fixes == 1 else f"{self.fixes} fixes"
        exits = "1 boundary" if a["boundaries"] == 1 else f"{a['boundaries']} boundaries"
        lines = [f"Trial {number} · {self.name} · {plan} · started {self.start:.3f}s",
                 f"  {fixes} · {exits} · {a['result']}"]
        if self.target:
            lines.append(f"  Live {self.live} · replay {len(self.passes)}")
        if self.phase == "Data collection":
            events = [r["event"] for r in self.readings]
            lines.append(f"  Candidate laps {events.count('candidate')} · Observer marks {len(self.marks)} · "
                         f"Stop flags {events.count('would_stop')} · Assist flags {events.count('would_assist')}")
            lines.append("  Constant target. No scored laps or profile updates.")
            flags = [r for r in self.readings if r["event"] in ("would_stop", "would_assist")]
            for row in flags[:5]:
                action = "stop" if row["event"] == "would_stop" else "assist"
                lines.append(f"  {row['at_s']:.3f}s · Would {action} · {row['detail']}")
        if self.ceiling:
            if self.mixed_laps:
                lines.append(f"  Excluded {self.mixed_laps} crossing(s) with a lane change or unsettled lane.")
            if self.assisted_lines:
                lines.append(f"  Excluded {len(self.assisted_lines)} crossing(s) with curve assist.")
            for step in self.steps:
                result = "near target" if near_target(step) else "limited evidence"
                lines.append(f"  {step['target_mm_s']} mm/s · median {step['median_mm_s']:g} · "
                             f"{step['fixes']} fixes · gap {step['max_gap_s']:.3f}s · {result}")
            if self.interrupted:
                lines.append(f"  Stopped at {self.interrupted['target_mm_s']} mm/s target · incomplete lap")
        if self.layout:
            lines.append(f"  Route {self.layout}")
        if self.speeds:
            lines.append(f"  Median speed {median(self.speeds):g} mm/s · largest fix gap {self.gap:.3f}s")
        if self.passes:
            delays = [round((p.confirmed_at-p.at)*1000) for p in self.passes]
            optical = sum(p.evidence == "optical" for p in self.passes)
            lines.append(f"  {optical} optical · {len(delays)-optical} recovered · "
                         f"confirmation delay {median(delays):g} ms median, {max(delays)} ms max")
        if self.marks and self.phase != "Data collection":
            pairs, extra = self.compare()
            lines.append(f"  Observer match within {MATCH_SECONDS}s · {len(pairs)} paired · "
                         f"{len(extra)} marks only · {len(self.passes)-len(pairs)} detections only")
            direct = sum(self.passes[i].evidence == "optical" for i in pairs)
            lines.append(f"  Paired observations · {direct} direct · {len(pairs)-direct} recovered")
            if extra:
                lines.append("  Inspect marks at " + ", ".join(f"{t:.3f}s" for t in extra))
            if len(pairs) != len(self.passes):
                lines.append("  Check detections without marks against your observation notes.")
        elif self.target:
            lines.append("  No observer marks. Detection accuracy is unverified.")
        return lines

    def lap_rows(self):
        pairs, extra = self.compare()
        last = None
        excluded = iter(sorted(self.mixed_lines + self.assisted_lines))
        skipped = next(excluded, None)
        for i, p in enumerate(self.passes):
            # A repeated target starts at the excluded crossing. Avoid
            # combining the mixed lap and the clean repeat in one interval.
            while skipped is not None and skipped < p.at:
                last, skipped = skipped, next(excluded, None)
            obs = pairs.get(i)
            step = self.steps[i] if i < len(self.steps) else {}
            yield dict(lap=i+1, line_s=round(p.at, 4), evidence=p.evidence,
                       target_mm_s=step.get("target_mm_s", "" if self.ceiling else self.speed or ""),
                       median_mm_s=step.get("median_mm_s"), peak_mm_s=step.get("peak_mm_s"),
                       start_lane=step.get("start_lane"), lane=step.get("lane"),
                       min_offset_mm=step.get("min_offset_mm"), max_offset_mm=step.get("max_offset_mm"),
                       fixes=step.get("fixes"), max_gap_s=step.get("max_gap_s"),
                       interval_s=round(p.at-last, 4) if last is not None else None,
                       confirmation_ms=round(1000*(p.confirmed_at-p.at)),
                       missed_sections=p.missed,
                       observer_s=round(obs, 4) if obs is not None else None,
                       observer_minus_line_ms=round(1000*(obs-p.at)) if obs is not None else None,
                       match="paired" if obs is not None else "detection only" if self.marks else "unmarked")
            last = p.at
        for obs in extra:
            yield dict(observer_s=round(obs, 4), match="mark only")


def slot_summary(trial):
    groups = defaultdict(list)
    for s in trial.samples:
        if "error" not in s and s["slot"] is not None and not s["first_exit"]:
            groups[s["slot"]].append(s)
    if not groups:
        return []
    lines = ["  Slot  ID  Exits  Missing ID  Mean L/R cm"]
    for slot, samples in sorted(groups.items()):
        piece = next((s["expected"] or s.get("piece") for s in samples if s["expected"] or s.get("piece")), "?")
        misses = sum(not s["fixes"] for s in samples)
        valid = [s for s in samples if s["left_cm"] != ""]
        wheels = (f"{mean(s['left_cm'] for s in valid):.1f}/{mean(s['right_cm'] for s in valid):.1f}"
                  if valid else "—")
        lines.append(f"  {slot:4} {piece:3} {len(samples):6} {misses:11}  {wheels}")
    return lines


def write_analysis(directory, sessions, report):
    """Export per-trial data in a fresh directory beside the raw recording."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    common = "tag name run phase target_laps target_mm_s".split()
    with (directory/"sections.csv").open("x", newline="", encoding="utf-8") as sf, \
         (directory/"laps.csv").open("x", newline="", encoding="utf-8") as lf, \
         (directory/"attempts.csv").open("x", newline="", encoding="utf-8") as af:
        attempts = csv.DictWriter(af, common + ("start_s end_s ceiling_mm_s last_verified_target_mm_s "
                                  "interrupted_target_mm_s fixes first_piece boundaries "
                                  "first_left_cm first_right_cm live_laps replay_laps mixed_laps assisted_laps marks result").split())
        sections = csv.DictWriter(sf, common + ("at_s slot expected piece geometry fixes lane optical_mm raw_lane "
                                  "location flags speed_mm_s left_cm right_cm curve_mm_s curve_assist first_exit error").split())
        laps = csv.DictWriter(lf, common + ("lap line_s interval_s evidence confirmation_ms "
                              "median_mm_s peak_mm_s fixes max_gap_s "
                              "start_lane lane min_offset_mm max_offset_mm "
                              "missed_sections observer_s observer_minus_line_ms match").split())
        attempts.writeheader()
        sections.writeheader()
        laps.writeheader()
        for tag, session in sessions.items():
            for number, trial in enumerate(session.trials, 1):
                info = dict(tag=tag, name=trial.name, run=number,
                            phase="Progressive" if trial.ceiling else trial.phase,
                            target_laps=trial.target or "", target_mm_s="" if trial.ceiling else trial.speed or "")
                attempts.writerow(info | trial.attempt())
                sections.writerows(info | sample for sample in trial.samples)
                if trial.phase != "Data collection":
                    laps.writerows(info | row for row in trial.lap_rows())
    if any(t.phase == "Data collection" for s in sessions.values() for t in s.trials):
        with (directory/"telemetry.csv").open("x", newline="", encoding="utf-8") as f:
            data = csv.DictWriter(f, common + ("at_s elapsed_s event written_mm_s speed_mm_s slot piece "
                                  "location flags lane raw_lane optical_mm raw_offset_mm fix_gap_s exit_gap_s "
                                  "left_cm right_cm mean_cm split_cm on_track battery_mv charging battery_low "
                                  "replay_event detail").split())
            data.writeheader()
            for tag, session in sessions.items():
                for number, trial in enumerate(session.trials, 1):
                    info = dict(tag=tag, name=trial.name, run=number, phase=trial.phase,
                                target_mm_s=trial.speed)
                    data.writerows(info | row for row in trial.readings)
    (directory/"summary.txt").write_text(report+"\n", encoding="utf-8")
    return directory
