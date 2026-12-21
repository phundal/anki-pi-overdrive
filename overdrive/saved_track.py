"""Only complete, verified maps are retained. Real and simulated tracks stay separate."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .track import BUMPER_SETTINGS, Circuit, Section
from .protocol import RECORDED_TEST_SPEEDS


def encode(circuit, source):
    return json.dumps(dict(version=1, source=source,
                           sections=[[s.piece, s.kind, s.reverse] for s in circuit.sections]))


def decode(data, source):
    obj = json.loads(data)
    if not isinstance(obj, dict) or obj.get("version") != 1 or obj.get("source") != source:
        raise ValueError("Wrong map source or version.")
    rows = obj.get("sections")
    if not isinstance(rows, list) or not 7 <= len(rows) <= 65:
        raise ValueError("Invalid circuit data.")
    sections = []
    for row in rows:
        if (not isinstance(row, list) or len(row) != 3 or type(row[0]) is not int
                or not isinstance(row[1], str) or type(row[2]) is not bool):
            raise ValueError("Invalid section data.")
        sections.append(Section(*row))
    return Circuit(tuple(sections))


class TrackStore:
    def __init__(self, directory, demo):
        self.source = "simulator" if demo else "hardware"
        self.path = Path(directory) / f"{self.source}.json"

    def load(self):
        try:
            data = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        return decode(data, self.source)

    def save(self, circuit):
        self._write(self.path, encode(circuit, self.source))

    def load_bumpers(self):
        try:
            data = self.path.with_name(f"{self.source}-bumpers.json").read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        values = json.loads(data)
        if not isinstance(values, dict) or any(type(n) is not int or n not in BUMPER_SETTINGS
                                                for n in values.values()):
            raise ValueError("Invalid bumper settings.")
        return values

    def save_bumpers(self, values):
        self._write(self.path.with_name(f"{self.source}-bumpers.json"), json.dumps(values))

    @property
    def profiles_path(self):
        return self.path.with_name(f"{self.source}-performance.json")

    def load_profiles(self):
        try:
            obj = json.loads(self.profiles_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if (not isinstance(obj, dict) or obj.get("version") != 1 or obj.get("source") != self.source
                or not isinstance(obj.get("vehicles"), dict)):
            raise ValueError("Invalid performance profiles.")
        for runs in obj["vehicles"].values():
            if not isinstance(runs, list):
                raise ValueError("Invalid vehicle history.")
            for run in runs:
                if (not isinstance(run, dict) or not isinstance(run.get("layout"), list)
                        or not isinstance(run.get("laps"), list) or not isinstance(run.get("result"), str)):
                    raise ValueError("Invalid speed test.")
                for row in run["laps"]:
                    if (not isinstance(row, dict) or row.get("target_mm_s") not in RECORDED_TEST_SPEEDS
                            or type(row.get("fixes")) is not int
                            or not isinstance(row.get("median_mm_s"), (float, int))):
                        raise ValueError("Invalid speed result.")
        return obj["vehicles"]

    def save_profiles(self, vehicles):
        data = dict(version=1, source=self.source, vehicles=vehicles)
        self._write(self.profiles_path, json.dumps(data, indent=2))

    @staticmethod
    def _write(path, data):
        path.parent.mkdir(exist_ok=True, parents=True)
        f = NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
        temp = Path(f.name)
        try:
            with f:
                f.write(data + "\n")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
