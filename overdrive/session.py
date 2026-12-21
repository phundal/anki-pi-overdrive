"""Local diagnostic traces. No device addresses or advertisements from bystanders."""
from __future__ import annotations

import csv
import json
import logging
import platform
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import median
from time import monotonic

from .protocol import STOP, LateralPosition, Telemetry, frames, packet, requested_lane


class Recorder:
    def __init__(self, path, demo):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        prefix = "demo" if demo else "drive"
        self.path = path or Path("logs") / f"{prefix}-{stamp}.csv"
        self.mode = "simulation" if demo else "hardware"
        self.start = monotonic()
        self.failed = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("x", newline="", encoding="utf-8", buffering=1)
        self.log = csv.writer(self.file)
        self.log.writerow(("seconds", "tag", "event", "value"))
        self("", "mode", self.mode)
        self("", "system", f"{platform.system()} {platform.mac_ver()[0]} {platform.machine()} Python {platform.python_version()}")
        logging.info("Session log at %s", self.path)
        return self

    def __call__(self, tag, kind, value):
        if self.failed:
            return
        try:
            self.log.writerow((f"{monotonic() - self.start:.6f}", tag, kind, value))
        except OSError as exc:
            # Failed logging must never interrupt the vehicle stop path.
            self.failed = True
            logging.error("Stopped logging. %s", exc)

    def __exit__(self, *args):
        self.file.close()


@dataclass
class Stats:
    telemetry: Telemetry = field(default_factory=Telemetry)
    player: str = ""
    speeds: int = 0
    stops: int = 0
    lanes: int = 0
    losses: int = 0
    peak: int = 0
    max_gap: float = 0
    moving_from: float | None = None
    at_limit: bool = False
    limit_readings: list[int] = field(default_factory=list)
    armed: bool = False
    target: int = 0
    brakes: int = 0
    boosts: int = 0
    pending_lane: int | None = None
    lane_matches: int = 0
    trigger_changes: int = 0
    lane_presses: int = 0
    joint_reports: int = 0

    def gap(self, now):
        if self.moving_from is None:
            return self.max_gap
        return max(self.max_gap, now - self.moving_from)

    def track_gap(self, now):
        if self.moving_from is not None:
            self.max_gap = self.gap(now)
            self.moving_from = now

    def record(self, when, event, value, speed_limit=None):
        if event == "claim":
            self.player = value
            self.at_limit = False
        elif event == "armed":
            self.armed = value == "yes"
            self.pending_lane = None
            if self.armed:
                self.telemetry.lateral = LateralPosition()
        elif event == "triggers":
            self.trigger_changes += 1
        elif event == "turbo" and value == "start":
            self.boosts += 1
        elif event == "button" and value.endswith((" left", " right")):
            self.lane_presses += 1
        elif event == "lost":
            self.at_limit = False
            self.losses += 1
            self.track_gap(when)
            self.moving_from = None
        elif event == "rx":
            # A notification can carry several optical readings and a speed reply.
            for op, body in frames(bytes.fromhex(value)):
                prior = self.telemetry.reports
                self.telemetry.feed(packet(op, body), when)
                if self.telemetry.reports != prior:
                    self.track_gap(when)
                    if self.pending_lane is not None and self.telemetry.tracked_lane == self.pending_lane:
                        self.lane_matches += 1
                        self.pending_lane = None
                    if self.at_limit:
                        self.limit_readings.append(self.telemetry.measured)
                self.peak = max(self.peak, self.telemetry.measured or 0)
        elif event == "tx":
            for op, data in frames(bytes.fromhex(value)):
                if op == 0x24:
                    target = int.from_bytes(data[:2], "little")
                    # The same STOP packet is also used during setup and disarm.
                    if self.armed and self.target and data == STOP[2:]:
                        self.brakes += 1
                    self.target = target
                    self.at_limit = target == speed_limit
                    if target:
                        self.speeds += 1
                        if self.moving_from is None:
                            self.moving_from = when
                    else:
                        self.stops += 1
                        self.pending_lane = None
                        self.track_gap(when)
                        self.moving_from = None
                elif op == 0x25:
                    self.lanes += 1
                    self.pending_lane = requested_lane(data)
                    self.telemetry.lateral.request(self.pending_lane, when)


class DriverCheck:
    """One fixed set of connected drivers, measured from the same events live and on replay."""

    def __init__(self, roster, start):
        self.start = start
        self.end = None
        self.reason = ""
        self.drivers = {tag: Stats(player=name) for tag, name in roster}
        if not self.drivers or len(self.drivers) != len(roster):
            raise ValueError("Choose vehicles with distinct garage tags for the driver check.")
        self.joint_start = None
        self.duration = 0.
        self.awaiting_stop = set()
        self.stops_written = set()

    def record(self, when, tag, event, value):
        if self.end is not None:
            # Stop writes finish asynchronously. Never credit a later reconnect,
            # new drive, or shutdown retry after the connection has gone away.
            if tag in self.awaiting_stop:
                if event in ("claim", "armed", "lost", "released"):
                    self.awaiting_stop.discard(tag)
                elif event == "tx" and value == STOP.hex():
                    self.stops_written.add(tag)
                    self.awaiting_stop.discard(tag)
            return
        if tag not in self.drivers:
            return
        driver = self.drivers[tag]
        before = driver.telemetry.reports
        driver.record(when, event, value)
        if self.joint_start is not None:
            driver.joint_reports += driver.telemetry.reports - before
            if driver.moving_from is None:
                self.duration = self.joint_time(when)
                self.joint_start = None
        elif event == "tx" and all(s.moving_from is not None for s in self.drivers.values()):
            self.joint_start = when

    def joint_time(self, now):
        return self.duration + (now - self.joint_start if self.joint_start is not None else 0.)

    def finish(self, when, reason):
        self.end, self.reason = when, reason
        self.duration = self.joint_time(when)
        self.joint_start = None
        for tag, driver in self.drivers.items():
            driver.track_gap(when)
            driver.moving_from = None
            if not driver.losses:
                self.awaiting_stop.add(tag)

    def summary(self, number):
        drivers = self.drivers.values()
        count = len(drivers)
        reporting = sum(s.joint_reports > 0 for s in drivers)
        gap = max(s.max_gap for s in drivers)
        gap_text = f"{gap:.2f}s" if any(s.speeds for s in drivers) else "—"
        return (f"Check {number} · {count} driver{'s' if count != 1 else ''} · all on throttle {self.duration:.1f}s"
                f" · reporting {reporting}/{count} · worst gap {gap_text} · losses {sum(s.losses for s in drivers)}")

    def details(self, number):
        def counted(n, unit):
            return f"{n} {unit}" + ("" if n == 1 else "s")

        yield (f"Check {number} · {self.end-self.start:.1f}s · final stop writes {len(self.stops_written)}"
               f"/{len(self.drivers)} · {self.reason}")
        for tag, s in self.drivers.items():
            yield (f"  {s.player} {tag} · {counted(s.trigger_changes, 'trigger change')}"
                   f" · {counted(s.speeds, 'speed write')} · {counted(s.brakes, 'brake write')}")
            yield (f"    {counted(s.lane_presses, 'lane tap')} · {counted(s.lanes, 'lane write')}"
                   f" · {counted(s.lane_matches, 'target lane')} observed · link losses {s.losses}")
            gap = f"{s.max_gap:.2f}s" if s.speeds else "—"
            yield (f"    {counted(s.telemetry.reports, 'position report')} · {s.joint_reports} with all on throttle"
                   f" · longest gap {gap}" + ("" if tag in self.stops_written else " · no final stop write"))


def summarize(path):
    vehicles = {}
    checks = []
    current = None
    mode, last, warnings = "unknown", 0.0, []
    speed_limit = turbo_seconds = turbo_cooldown = None
    turbo_speed = 800  # Earlier recordings had a fixed ceiling and logged only duration.
    with Path(path).open(newline="", encoding="utf-8") as source:
        rows = csv.DictReader(source)
        if rows.fieldnames != ["seconds", "tag", "event", "value"]:
            raise ValueError("Expected a Trackside session CSV.")
        for row in rows:
            last = float(row["seconds"])
            tag, event, value = row["tag"], row["event"], row["value"]
            if event == "mode":
                mode = value
            elif event == "speed_limit":
                speed_limit = int(value)
            elif event == "turbo_speed":
                turbo_speed = int(value)
            elif event == "turbo_seconds":
                turbo_seconds = int(value)
            elif event == "turbo_cooldown":
                turbo_cooldown = int(value)
            elif event == "check_start":
                if current and current.end is None:
                    current.finish(last, "Incomplete recording")
                current = DriverCheck(json.loads(value), last)
                checks.append(current)
            elif event == "check_end" and current and current.end is None:
                current.finish(last, value)
            if event == "warning":
                warnings.append(f"{last:7.2f}s  {value}")
            elif event in ("acquiring", "recovering", "recovered", "curve_assist", "curve_progress", "curve_clear",
                          "lap_unverified", "race_synced"):
                warnings.append(f"{last:7.2f}s  {tag}  {event} · {value}")
            if tag:
                stats = vehicles.setdefault(tag, Stats())
                low = stats.telemetry.battery_low
                stats.record(last, event, value, speed_limit)
                if not low and stats.telemetry.battery_low:
                    warnings.append(f"{last:7.2f}s  {tag}  Low battery reported by vehicle.")
                if current:
                    current.record(last, tag, event, value)
    if current and current.end is None:
        current.finish(last, "Incomplete recording")
    count = len(vehicles)
    lines = [f"Trackside / {mode} / {last:.1f} seconds / {count} vehicle{'s' if count != 1 else ''}"]
    if speed_limit:
        lines.append(f"Full throttle target {speed_limit} mm/s")
        if turbo_seconds and speed_limit < turbo_speed:
            lines.append(f"Turbo target up to {turbo_speed} mm/s for {turbo_seconds}s")
            if turbo_cooldown:
                lines.append(f"Turbo cooldown {turbo_cooldown}s")
    if checks:
        lines.extend(check.summary(i) for i, check in enumerate(checks, 1))
        lines.append("Reporting counts drivers with a position reading while everyone had a positive speed command.")
        for i, check in enumerate(checks, 1):
            lines.extend(check.details(i))
    for tag, s in vehicles.items():
        s.track_gap(last)
        t = s.telemetry
        lines += [
            f"{tag}  {s.player}  firmware {t.firmware or '?'}  {t.mv or '?'} mV",
            f"  {t.reports} position reports, peak {s.peak} mm/s, longest gap under throttle {s.max_gap:.2f}s",
            f"  {s.speeds} speed writes, {s.stops} zero-speed writes, {s.lanes} lane writes, {s.losses} link losses",
        ]
        if s.boosts:
            lines.append(f"  {s.boosts} turbo activation{'s' if s.boosts != 1 else ''}")
        if s.limit_readings:
            count = len(s.limit_readings)
            lines.append(f"  At {speed_limit} mm/s target, median reported speed {median(s.limit_readings):g} mm/s"
                         f" ({count} position report{'s' if count != 1 else ''})")
    return "\n".join(lines + warnings)
