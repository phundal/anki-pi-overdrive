"""Only complete, verified maps are retained. Real and simulated tracks stay separate."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .track import Circuit, Section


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
        self.path.parent.mkdir(exist_ok=True, parents=True)
        f = NamedTemporaryFile("w", dir=self.path.parent, encoding="utf-8", delete=False)
        temp = Path(f.name)
        try:
            with f:
                f.write(encode(circuit, self.source) + "\n")
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)
