"""Deterministic loopback for hardware-free bench tests. No radio access."""
from __future__ import annotations

import asyncio
import struct
from contextlib import suppress
from types import SimpleNamespace

from . import protocol as wire
from .discovery import Vehicle


def fleet():
    return [Vehicle(f"demo-{i + 1:06}", model, i) for i, model in
            enumerate((19, 16, 18, 15, 17, 8, 9, 10, 11, 12, 14))]


class Simulator:
    def __init__(self, device, *, disconnected_callback, lane=1):
        self.index = device
        self.disconnected = disconnected_callback
        self.is_connected = False
        self.lane = lane
        self.position = 0.0
        self.velocity = self.target = 0
        self.acceleration = 750
        self.task = None
        self.notify = None
        self.written = []
        service = SimpleNamespace(get_characteristic=lambda uuid: uuid in (wire.NOTIFY, wire.WRITE))
        self.services = SimpleNamespace(get_service=lambda uuid: service if uuid == wire.SERVICE else None)

    async def connect(self):
        self.is_connected = True

    async def start_notify(self, uuid, callback):
        assert uuid == wire.NOTIFY
        self.notify = callback
        self.task = asyncio.create_task(self._report())

    async def disconnect(self):
        self.is_connected = False
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task

    async def write_gatt_char(self, uuid, data, response):
        if not self.is_connected:
            raise ConnectionError("Simulated disconnect")
        assert uuid == wire.WRITE and not response
        self.written.append(data)
        if len(self.written) > 100:
            self.written.pop(0)
        op = data[1]
        if op == 0x18:
            self.notify(None, wire.packet(0x19, struct.pack("<H", 11866)))
        elif op == 0x1A:
            self.notify(None, wire.packet(0x1B, struct.pack("<H", 4070 - self.index * 15)))
        elif op == 0x16:
            self.notify(None, wire.packet(0x17))
        elif op == 0x24:
            self.target, self.acceleration = struct.unpack_from("<hh", data, 2)
        elif op == 0x25:
            self.lane = wire.LANES.index(struct.unpack_from("<f", data, 6)[0])

    async def _report(self):
        pieces = (33, 17, 18, 36, 20, 23, 34)
        while self.is_connected:
            await asyncio.sleep(0.08)
            change = round(self.acceleration * 0.08)
            self.velocity += min(change, max(-change, self.target - self.velocity))
            self.position += self.velocity * 0.08 / 480
            piece = pieces[int(self.position) % len(pieces)]
            code = (0, 5, 10, 15)[self.lane]
            if piece in (33, 34, 36):
                width = {33: 1, 34: 2, 36: 3}[piece]
                location = code * width + int((self.position % 1) * width)
            else:
                location = code * 2 + max(0, code - 10)
            body = struct.pack("<BBfHB", location, piece, wire.LANES[self.lane], self.velocity, 0)
            self.notify(None, wire.packet(0x27, body))
