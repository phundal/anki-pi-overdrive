"""Identify candidates without opening a connection to every nearby device."""
from __future__ import annotations

import asyncio
import platform
from dataclasses import dataclass, replace
from typing import Any

from . import protocol as wire


@dataclass(frozen=True)
class Vehicle:
    key: str
    model: int
    device: Any   # Bleak BLEDevice, or None for a simulated device
    charging: bool | None = None

    @property
    def name(self) -> str:
        return wire.MODELS.get(self.model, "Overdrive")

    @property
    def tag(self) -> str:
        return self.key.replace(":", "")[-6:].upper()

    @property
    def truck(self) -> bool:
        return self.model in wire.TRUCKS


def candidate(device, ad, *, known=False) -> Vehicle | None:
    raw = ad.manufacturer_data.get(wire.COMPANY, b"")
    if not known and wire.SERVICE not in {s.lower() for s in ad.service_uuids} and len(raw) < 6:
        return None
    model = raw[1] if len(raw) >= 2 else -1
    # Some generations omit or repeat manufacturer data. Keep distinct
    # Core Bluetooth UUIDs distinct even when two cars share a model.
    name = ad.local_name or ""
    charging = None
    if len(name) >= 6 and name[1:6].isdigit():
        charging = bool(ord(name[0]) & 0x40)
    return Vehicle(device.address, model, device, charging)


async def scan(seconds: float = 5.0) -> list[Vehicle]:
    from bleak import BleakScanner

    cars = {}

    def observe(device, ad):
        car = candidate(device, ad, known=device.address in cars)
        if not car:
            return
        # macOS can deliver the name and manufacturer data separately.
        previous = cars.get(car.key)
        if previous:
            car = replace(car, model=car.model if car.model >= 0 else previous.model,
                          charging=previous.charging if car.charging is None else car.charging)
        cars[car.key] = car

    # Early Monterey misses all scan results without at least one service filter.
    version = platform.mac_ver()[0].split(".")[:2]
    early = version in (["12", "0"], ["12", "1"], ["12", "2"])
    async with BleakScanner(observe, service_uuids=[wire.SERVICE] if early else None):
        await asyncio.sleep(seconds)
    return sorted(cars.values(), key=lambda v: (v.name, v.key))
