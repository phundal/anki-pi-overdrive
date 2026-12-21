import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from overdrive import discovery, protocol
from overdrive.console import Console
from overdrive.drive import CONNECT_TIMEOUT, SETUP_TIMEOUT
from overdrive.simulator import Simulator


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_split_advertisements_and_monterey(self):
        observed = []
        class Scanner:
            def __init__(self, callback, service_uuids):
                self.callback = callback
                observed.append(service_uuids)

            async def __aenter__(self):
                unrelated = SimpleNamespace(service_uuids=[], manufacturer_data={}, local_name="Mouse")
                self.callback(SimpleNamespace(address="other"), unrelated)
                for tag in ("aabbcc", "ddeeff"):
                    device = SimpleNamespace(address=tag)
                    self.callback(device, SimpleNamespace(service_uuids=[protocol.SERVICE],
                                  manufacturer_data={protocol.COMPANY: bytes([0, 15, 0, 2, 6, 7])},
                                  local_name=None))
                    self.callback(device, SimpleNamespace(service_uuids=[], manufacturer_data={},
                                  local_name="@11866Freewheel"))

            async def __aexit__(self, *args):
                return False

        with patch("bleak.BleakScanner", Scanner), patch("overdrive.discovery.platform.mac_ver",
                                                           return_value=("12.2.1", "", "")):
            result = await discovery.scan(0)
        self.assertEqual(observed, [[protocol.SERVICE]])
        self.assertEqual([car.tag for car in result], ["AABBCC", "DDEEFF"])
        self.assertTrue(all(car.truck and car.charging for car in result))

    async def test_live_selection_uses_scanned_device_and_requires_pad(self):
        c = Console()
        self.addAsyncCleanup(c.shutdown)
        device = SimpleNamespace(address="apple-test")
        c.cars = [discovery.Vehicle(device.address, 16, device)]
        c.choose(c.focus)
        self.assertIsNone(c.focus.drive)
        p = c.attach("DualShock 4")
        def make_client(ble_device, *, timeout, **kwargs):
            self.assertIs(ble_device, device)
            self.assertEqual(timeout, CONNECT_TIMEOUT)
            self.assertLess(timeout, SETUP_TIMEOUT)
            return Simulator(1, **kwargs)
        with patch("bleak.BleakClient", side_effect=make_client) as mock:
            c.choose(p)
            async with asyncio.timeout(2):
                while not p.drive.ready:
                    await asyncio.sleep(.01)
            mock.assert_called_once()
        self.assertFalse(p.drive.armed)

    async def test_scan_failure_is_actionable(self):
        c = Console()
        with patch("overdrive.discovery.scan", side_effect=OSError("Radio off")):
            c.scan()
            await c.scanner
        self.assertIsNone(c.scanner)
        self.assertTrue(c.warning)
        self.assertIn("Radio off", c.message)

    async def test_connection_timeout_explains_rescan_before_any_write(self):
        class Unreachable(Simulator):
            async def connect(self):
                raise TimeoutError

        c = Console()
        p = c.attach("Pad")
        c.cars = [discovery.Vehicle("abc", 8, object())]
        client = Unreachable(1, disconnected_callback=None)
        with patch("bleak.BleakClient", return_value=client), self.assertLogs("overdrive", level="WARNING"):
            c.choose(p)
            await p.task
        c.poll()
        self.assertFalse(client.written)
        self.assertIsNone(p.drive)
        self.assertIn("Bluetooth setup timed out", c.message)
        self.assertIn("press S", c.message)
