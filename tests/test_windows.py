"""Проверки Windows-бэкенда, которые можно запускать на любой ОС."""

from __future__ import annotations

import sys
import unittest

from batteryapp import core, windows


class DeviceKeyTests(unittest.TestCase):
    def test_key_is_stable_for_same_path(self):
        info = {
            "vendor_id": 0x046D,
            "product_id": 0xB023,
            "path": b"\\\\?\\hid#vid_046d&pid_b023#8&1",
        }
        first = windows._device_key("winhid", info)
        second = windows._device_key("winhid", info)
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("winhid:046d:b023:"))

    def test_key_differs_for_different_serial(self):
        a = windows._device_key("winhid", {"vendor_id": 1, "product_id": 2, "serial_number": "A"})
        b = windows._device_key("winhid", {"vendor_id": 1, "product_id": 2, "serial_number": "B"})
        self.assertNotEqual(a, b)


class BluetoothSourceTests(unittest.TestCase):
    def test_poll_is_noop_outside_windows(self):
        source = windows.WindowsBluetoothSource()
        if sys.platform == "win32":
            self.assertIsInstance(source.poll(), list)
        else:
            self.assertEqual(source.poll(), [])

    def test_hid_source_is_noop_without_hidapi(self):
        source = windows.WindowsHidBatterySource()
        if sys.platform != "win32":
            self.assertEqual(source.poll(), [])


class MonitorFactoryTests(unittest.TestCase):
    def test_factory_picks_platform_monitor(self):
        monitor = core.create_monitor(notify=False, history=False)
        if sys.platform == "win32":
            self.assertIsInstance(monitor, windows.WindowsMonitor)
        else:
            self.assertIsInstance(monitor, core.Monitor)


if __name__ == "__main__":
    unittest.main(verbosity=2)
