"""Local diagnostic traces. No device addresses or advertisements from bystanders."""
from __future__ import annotations

import csv
import logging
import platform
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import monotonic

from .protocol import Telemetry, frames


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

    def track_gap(self, now):
        if self.moving_from is not None:
            self.max_gap = max(self.max_gap, now - self.moving_from)
            self.moving_from = now

    def record(self, when, event, value):
        if event == "claim":
            self.player = value
        elif event == "lost":
            self.losses += 1
            self.track_gap(when)
            self.moving_from = None
        elif event == "rx":
            prior = self.telemetry.reports
            self.telemetry.feed(bytes.fromhex(value), when)
            if self.telemetry.reports != prior:
                self.track_gap(when)
            self.peak = max(self.peak, self.telemetry.measured or 0)
        elif event == "tx":
            for op, data in frames(bytes.fromhex(value)):
                if op == 0x24:
                    if int.from_bytes(data[:2], "little"):
                        self.speeds += 1
                        if self.moving_from is None:
                            self.moving_from = when
                    else:
                        self.stops += 1
                        self.track_gap(when)
                        self.moving_from = None
                elif op == 0x25:
                    self.lanes += 1


def summarize(path):
    vehicles = {}
    mode, last, warnings = "unknown", 0.0, []
    with Path(path).open(newline="", encoding="utf-8") as source:
        rows = csv.DictReader(source)
        if rows.fieldnames != ["seconds", "tag", "event", "value"]:
            raise ValueError("Expected a Trackside session CSV.")
        for row in rows:
            last = float(row["seconds"])
            tag, event, value = row["tag"], row["event"], row["value"]
            if event == "mode":
                mode = value
            if event == "warning":
                warnings.append(f"{last:7.2f}s  {value}")
            elif event in ("acquiring", "recovering", "recovered"):
                warnings.append(f"{last:7.2f}s  {tag}  {event} · {value}")
            if tag:
                vehicles.setdefault(tag, Stats()).record(last, event, value)
    count = len(vehicles)
    lines = [f"Trackside / {mode} / {last:.1f} seconds / {count} vehicle{'s' if count != 1 else ''}"]
    for tag, s in vehicles.items():
        s.track_gap(last)
        t = s.telemetry
        lines += [
            f"{tag}  {s.player}  firmware {t.firmware or '?'}  {t.mv or '?'} mV",
            f"  {t.reports} position reports, peak {s.peak} mm/s, longest gap under throttle {s.max_gap:.2f}s",
            f"  {s.speeds} speed writes, {s.stops} zero-speed writes, {s.lanes} lane writes, {s.losses} link losses",
        ]
    return "\n".join(lines + warnings)
