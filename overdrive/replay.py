"""Offline reconstruction using exactly the same decoder and navigator as live racing."""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import protocol as w
from .analysis import Trial, slot_summary
from .collection import Collection
from .drive import POSITION_TIMEOUT, RECOVERY_GRACE
from .session import summarize
from .saved_track import decode
from .track import Circuit, Navigator, Pass, QuickLineup, RollingFormation


@dataclass
class Replay:
    name: str = ""
    track: Circuit | None = None
    run: Navigator | None = None
    telemetry: w.Telemetry = field(default_factory=w.Telemetry)
    passes: list[Pass] = field(default_factory=list)
    reviews: list[str] = field(default_factory=list)
    counts: dict[int, int] = field(default_factory=dict)
    boundaries: int = 0
    starts: int = 0
    grid_stops: int = 0
    grid_start: bool = False
    formation: dict | None = None
    recovery_fix: float | None = None
    phase: str = ""
    trials: list[Trial] = field(default_factory=list)
    plan: tuple[int, int, int] = (0, 0, 0)
    curve_samples: list = field(default_factory=list)
    collection: Collection | None = None

    def stop(self):
        if self.run and self.run.assist and self.run.assist.slot >= 0:
            self.reviews.append(f"{self.run.last_exit:.3f}s · stopped before curve assist confirmation")
        elif self.run and self.run.needs_stripe:
            self.reviews.append(f"{self.run.stripe_time:.3f}s · stopped before optical 33 confirmation")
        elif self.run and self.run.fast and self.run.fast.provisional_curve:
            self.reviews.append(f"{self.run.last_exit:.3f}s · stopped before verifying a marginal curve")
        if self.run and self.run.pending:
            self.reviews.append(f"{self.run.pending:.3f}s · no confirming tile before stop")
        self.run = None
        self.collection = None
        self.recovery_fix = None

    def receive(self, now, event, value):
        # A polling deadline can expire between packets. Packet-driven gaps
        # are already handled by read(), including a late 33 that reanchors.
        if event == "lap_unverified" and self.run and self.run.racing and self.run.needs_stripe:
            if self.run.rejoin(self.telemetry, now, value):
                self.reviews.append(f"{now:.3f}s · lap unverified · {value}")
            return
        if event == "grid_lane" and self.phase == "Formation" and self.run and self.track:
            self.run = RollingFormation(self.track)
            return
        if (event == "grid_brake" and self.run and self.run.grid_approach()
                and self.phase in ("Formation", "Quick lineup")):
            # A pre-stripe stop never generates a 34 exit. A boundary or
            # initial 33 hold was already counted by the navigator below.
            self.grid_stops += 1
            self.grid_start = isinstance(self.run, RollingFormation)
            if self.grid_start:
                self.formation = self.run.baseline(self.telemetry.lane)
            self.trials[-1].layout = self.track.description
            self.stop()
            return
        if event == "recovering" and self.run and self.trials[-1].phase == "Racing":
            self.recovery_fix = self.run.last_fix
            return
        if event == "map" and self.trials and self.trials[-1].phase == "Scanning":
            self.trials[-1].outcome = "map accepted"
            return
        if event == "warning" and self.trials:
            # Earlier lineup and scan logs put the reason just after disarming.
            trial = self.trials[-1]
            if (trial.phase in ("Scanning", "Quick lineup") and trial.end is not None and not trial.outcome
                    and 0 <= now - trial.end <= .1):
                trial.outcome = value
            return
        if event == "phase":
            self.phase = value
            if value not in ("Lineup", "Countdown"):
                self.grid_start = False
                self.formation = None
            if self.run and value == "Scanning":
                self.run = Navigator(park=True)
                self.trials[-1].phase = value
            elif self.run and value == "Racing":
                self.trials[-1].phase = value
            return
        if event == "curve_seed":
            samples = json.loads(value)
            self.curve_samples = samples if isinstance(samples, list) else []
            return
        if event == "curve_assist" and self.trials and self.trials[-1].samples:
            # Only mark actual interventions, never a candidate found when
            # replaying an older session with the newer detector.
            self.trials[-1].samples[-1]["curve_assist"] = 1
            return
        if event == "trial":
            laps, speed, *ceiling = map(int, value.split())
            self.plan = laps, speed, ceiling[0] if ceiling else 0
            return
        if event in ("speed_lap", "speed_stop") and self.trials:
            row = json.loads(value)
            if not isinstance(row, dict) or row.get("target_mm_s") not in w.RECORDED_TEST_SPEEDS:
                raise ValueError("Invalid speed test record.")
            if event == "speed_lap":
                if (type(row.get("fixes")) is not int or not isinstance(row.get("median_mm_s"), (int, float))
                        or not isinstance(row.get("max_gap_s"), (int, float))):
                    raise ValueError("Incomplete speed lap record.")
                self.trials[-1].steps.append(row)
            else:
                self.trials[-1].interrupted = row
            return
        if self.collection and event in ("would_stop", "would_assist", "candidate"):
            self.trials[-1].reading(now, event, detail=value)
            return
        if event == "tx" and (self.run or self.collection):
            for op, data in w.frames(bytes.fromhex(value)):
                if op == 0x25:
                    self.telemetry.lateral.request(w.requested_lane(data), now)
                if op == 0x24 and (self.trials[-1].ceiling or self.collection):
                    self.trials[-1].active_target = int.from_bytes(data[:2], "little")
                    if self.collection:
                        self.trials[-1].reading(now, "command")
            return
        if event in ("observed", "detected", "trial_end") and self.trials:
            trial = self.trials[-1]
            if event == "observed":
                trial.marks.append(now)
                if self.collection:
                    trial.reading(now, "mark", detail=value)
            elif event == "detected":
                trial.live += 1
            else:
                trial.outcome = value
            return
        if event in ("claim", "released", "lost", "armed"):
            if self.trials and self.trials[-1].end is None and event in ("lost", "released", "armed"):
                self.trials[-1].end = now
            self.stop()
            if event == "claim":
                self.name = value
                self.telemetry = w.Telemetry()
            if event == "armed" and value == "yes":
                self.telemetry.lateral = w.LateralPosition()
                self.starts += 1
                self.trials.append(Trial(now, self.name, self.phase or "Drive", *self.plan))
                self.plan = (0, 0, 0)
                trial = self.trials[-1]
                if not trial.target and trial.speed and not trial.ceiling:
                    trial.phase = "Data collection"
                    self.collection = Collection(self.track, self.curve_samples)
                    if self.track:
                        trial.layout = self.track.description
                elif self.phase == "Quick lineup":
                    self.run = QuickLineup(self.track) if self.track else None
                else:
                    racing = self.phase in ("Countdown", "Racing")
                    self.run = Navigator(self.track, staged=self.phase in ("Formation", "Countdown", "Sampling", "Racing"),
                                         park=self.phase == "Formation", curve_samples=self.curve_samples,
                                         progressive=bool(trial.ceiling), assist=True,
                                         high_speed=bool(trial.ceiling) or racing, racing=racing,
                                         grid_start=self.grid_start)
                    if self.grid_start:
                        self.run.formation = self.formation
            self.curve_samples = []
            return
        if event != "rx":
            return
        t = self.telemetry
        for op, body in w.frames(bytes.fromhex(value)):
            prior = t.reports, t.transitions
            t.feed(w.packet(op, body), now)
            if t.reports > prior[0]:
                self.counts[t.piece] = self.counts.get(t.piece, 0)+1
            elif t.transitions > prior[1]:
                self.boundaries += 1
            else:
                if self.collection and op in (0x36, 0x2b, 0x3f, 0x1b):
                    kind = {0x36:"speed", 0x2b:"track_loss", 0x3f:"status", 0x1b:"battery"}[op]
                    self.trials[-1].reading(now, kind, speed_mm_s=t.measured, on_track=t.on_track,
                                            battery_mv=t.mv, charging=t.charging, battery_low=t.battery_low)
                if op in (0x2b, 0x3f) and (t.on_track is False or t.charging) and self.run and self.run.last_fix:
                    self.stop()
                continue
            if self.collection:
                self.trials[-1].collect(t, now, self.collection, op == 0x29)
                continue
            if not self.run:
                continue
            trial = self.trials[-1]
            sample = None
            try:
                if op == 0x27:
                    trial.position(t, now)
                else:
                    sample = trial.boundary(t, now, self.run)
                limit = POSITION_TIMEOUT + (RECOVERY_GRACE if self.recovery_fix == self.run.last_fix else 0)
                if self.run.last_fix is not None and now - self.run.last_fix > limit:
                    raise ValueError(f"optical gap over {limit:g} seconds")
                expected = self.run.expected
                cross = self.run.read(t, op == 0x29)
                if self.run.gap_reason:
                    self.reviews.append(f"{now:.3f}s · lap unverified · {self.run.gap_reason}")
                if sample and expected and self.run.fast and self.run.last_boundary == now:
                    # Keep the raw wheel columns, but show the mapped geometry
                    # accepted by the live detector for a provisional exit.
                    sample["geometry"] = expected.kind
                    if sample["slot"] in self.run.fast.speed_curves:
                        sample["curve_mm_s"] = self.run.fast.speed_curves[sample["slot"]]
                if cross:
                    if trial.ceiling and cross.assisted:
                        trial.assisted_lines.append(cross.at)
                        continue
                    if trial.ceiling and cross.mixed_lane:
                        trial.mixed_lines.append(cross.at)
                        continue
                    self.track = self.run.circuit
                    trial.layout = self.track.description
                    if self.run.park:
                        self.grid_stops += 1
                        self.stop()
                    else:
                        self.passes.append(cross)
                        trial.passes.append(cross)
            except ValueError as exc:
                if sample is None:
                    sample = dict(trial.current, at_s=round(now, 4), slot=self.run.index)
                    trial.samples.append(sample)
                sample["error"] = str(exc)
                self.reviews.append(f"{now:.3f}s · {exc}")
                self.stop()

    @property
    def collection_only(self):
        return bool(self.trials) and all(t.phase == "Data collection" for t in self.trials)

    def summary(self):
        lines = [f"{self.name} · {sum(self.counts.values())} fixes, {self.boundaries} boundaries"]
        if self.track:
            recovered = sum(p.evidence != "optical" for p in self.passes)
            lines.append(f"{len(self.track.tiles)} tiles · {self.track.description}")
            if not self.collection_only:
                lines.append(f"{len(self.passes)} supported circuits ({recovered} recovered). Includes any free driving.")
            if self.grid_stops:
                lines.append(f"  {self.grid_stops} scan/lineup stops excluded.")
            lines.extend(f"  {p.at:7.3f}s  {p.evidence} (confirmed {p.confirmed_at:.3f}s)" for p in self.passes)
        else:
            lines.append("No complete, verified map from this capture.")
        lines.extend(f"  Review  {msg}" for msg in self.reviews)
        for i, trial in enumerate(self.trials, 1):
            if trial.target or trial.phase in ("Scanning", "Quick lineup", "Data collection"):
                lines.extend(trial.summary(i))
                if trial.phase != "Quick lineup":
                    lines.extend(slot_summary(trial))
        return "\n".join(lines)


def reconstruct(path):
    sessions = {}
    track = None
    phase = ""
    track_source = None
    with Path(path).open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != ["seconds", "tag", "event", "value"]:
            raise ValueError("Expected a Trackside session CSV.")
        for row in reader:
            tag, event, value = row["tag"], row["event"], row["value"]
            now = float(row["seconds"])
            if event == "mode" and not tag:
                track_source = "simulator" if value == "simulation" else value
            elif event == "saved_track" and not tag:
                # Replay the geometry from this session, even after a later rescan.
                track = decode(value, track_source)
            elif tag:
                if tag not in sessions:
                    sessions[tag] = Replay(track=track, phase=phase)
                session = sessions[tag]
                session.receive(now, event, value)
                if event == "map" and session.track and session.track.description == value:
                    # Share only a scout's independently validated route.
                    track = session.track
                    for driver in sessions.values():
                        driver.track = track
            elif event in ("phase", "warning"):
                phase = value if event == "phase" else ""
                for driver in sessions.values():
                    if event == "warning":
                        driver.receive(now, event, value)
                    driver.receive(now, "phase", phase)
    for session in sessions.values():
        session.stop()
    return sessions


def session_report(path):
    sessions = reconstruct(path)
    summary = "\n".join([summarize(path), *(s.summary() for s in sessions.values())])
    best = max((s for s in sessions.values() if s.track), key=lambda s: len(s.passes), default=None)
    return sessions, summary, best
