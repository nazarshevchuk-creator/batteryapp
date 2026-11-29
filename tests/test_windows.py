"""Проверки Windows-бэкенда, которые можно запускать на любой ОС."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from unittest import mock

from batteryapp import core, windows
from batteryapp.sources import make_state


class _FakeDevice:
    def __init__(self, reply: list[int]):
        self.reply = reply
        self.sent = b""
        self.closed = False

    def open_path(self, _path) -> None:
        pass

    def send_feature_report(self, data) -> None:
        self.sent = bytes(data)

    def get_feature_report(self, _report_id, _size) -> list[int]:
        return list(self.reply)

    def close(self) -> None:
        self.closed = True


class _FakeHidModule:
    def __init__(self, reply: list[int]):
        self.reply = reply
        self.last_device: _FakeDevice | None = None

    def device(self) -> _FakeDevice:
        self.last_device = _FakeDevice(self.reply)
        return self.last_device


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


class MouseProtocolTests(unittest.TestCase):
    def _reader(self):
        with mock.patch.object(windows, "load_last_known", return_value={}), \
             mock.patch.object(windows, "save_last_known"):
            reader = windows.WindowsMouseReader()
        return reader

    def test_two_identical_frames_confirm_level(self):
        reader = self._reader()
        with mock.patch.object(windows, "save_last_known"):
            frame = bytes([0x03, 0x55, 0x40, 0x01, 0x64])
            reader._handle(frame)
            self.assertIsNone(reader.snapshot()["level"])
            reader._handle(frame)
        snap = reader.snapshot()
        self.assertEqual(snap["level"], 100)
        self.assertTrue(snap["online"])
        self.assertFalse(snap["charging"])
        self.assertEqual(snap["model"], "Attack Shark X11")

    def test_charging_frame(self):
        reader = self._reader()
        reader._handle(bytes([0x03, 0x55, 0x40, 0x02, 0x64]))
        snap = reader.snapshot()
        self.assertTrue(snap["charging"])
        self.assertTrue(snap["online"])


class KeyboardProtocolTests(unittest.TestCase):
    def _query(self, reply: list[int]):
        fake = _FakeHidModule(reply)
        info = {
            "path": b"fake",
            "vendor_id": 0x3151,
            "product_id": 0x4011,
            "product_string": "2.4G Wireless Keyboard",
        }
        with mock.patch.object(windows, "hid", fake):
            reading = windows.WindowsKeyboardReader()._query(info)
        self.assertEqual(fake.last_device.sent[1], 0xF7)
        return reading

    def test_online_level(self):
        reply = [0, 0, 80, 0, 0] + [0] * 60
        reading = self._query(reply)
        self.assertEqual(reading.level, 80)
        self.assertTrue(reading.online)
        self.assertEqual(reading.status, "")

    def test_wired_identify_reply_has_no_level(self):
        reply = [0, 0x8F] + [0] * 63
        reading = self._query(reply)
        self.assertIsNone(reading.level)
        self.assertTrue(reading.online)
        self.assertIn("не отдаёт заряд", reading.status)

    def test_pending_level(self):
        reply = [0, 0, 0, 0, 0] + [0] * 60
        reading = self._query(reply)
        self.assertIsNone(reading.level)
        self.assertTrue(reading.online)
        self.assertEqual(reading.status, "уровень ещё не получен")


class BluetoothSourceTests(unittest.TestCase):
    def test_poll_is_noop_outside_windows(self):
        source = windows.WindowsBluetoothSource()
        if sys.platform == "win32":
            self.assertIsInstance(source.poll(), list)
        else:
            self.assertEqual(source.poll(), [])

    def test_parses_pnp_battery_and_filters_audio(self):
        payload = [
            {
                "name": "MX Master 3",
                "instance": "BTHENUM\\DEV_1234",
                "class": "Mouse",
                "battery": 77,
            },
            {
                "name": "MX Keys Mini",
                "instance": "BTHLE\\DEV_9ABC",
                "class": "Keyboard",
                "battery": 82,
            },
            {
                "name": "G435 Wireless Gaming Headset",
                "instance": "BTHENUM\\DEV_5678",
                "class": "AudioEndpoint",
                "battery": 55,
            },
        ]
        completed = mock.Mock(stdout=json.dumps(payload), returncode=0)
        with mock.patch.object(windows.sys, "platform", "win32"), \
             mock.patch.object(windows.subprocess, "run", return_value=completed):
            states = windows.WindowsBluetoothSource().poll()
        self.assertEqual({state["kind"] for state in states}, {"mouse", "keyboard"})
        self.assertEqual(
            {(state["kind"], state["level"]) for state in states},
            {("mouse", 77), ("keyboard", 82)},
        )
        self.assertEqual(
            {state["model"] for state in states}, {"MX Master 3", "MX Keys Mini"}
        )

    def test_pnp_query_includes_bluetooth_le(self):
        self.assertIn("InstanceId -like 'BTH*'", windows.POWERSHELL_SCRIPT)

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

    def test_auxiliary_sources_have_separate_refresh_rates(self):
        self.assertEqual(windows.WindowsHidBatterySource.SCAN_INTERVAL, 2.0)
        self.assertEqual(windows.WindowsBluetoothSource.SCAN_INTERVAL, 5.0)

    def test_external_device_tolerates_transient_scan_misses(self):
        class FakeSource:
            def __init__(self, states):
                self.states = states

            def poll(self):
                return list(self.states)

        monitor = windows.WindowsMonitor(notify=False, history=False)
        source = FakeSource(
            [
                make_state(
                    key="vendor:mouse",
                    kind="mouse",
                    model="2.4G mouse",
                    level=72,
                    source="test",
                )
            ]
        )
        monitor.sources = [source]
        with (
            mock.patch.object(windows, "save_last_known", lambda *a, **kw: None),
            mock.patch.object(windows.time, "time", return_value=100),
        ):
            monitor.scan_sources()

        source.states = []
        with (
            mock.patch.object(windows, "save_last_known", lambda *a, **kw: None),
            mock.patch.object(
                windows.time,
                "time",
                return_value=100 + monitor.MOUSE_OFFLINE_GRACE - 1,
            ),
        ):
            monitor.scan_sources()
        self.assertTrue(monitor._external["vendor:mouse"]["online"])

        with (
            mock.patch.object(windows, "save_last_known", lambda *a, **kw: None),
            mock.patch.object(
                windows.time,
                "time",
                return_value=100 + monitor.MOUSE_OFFLINE_GRACE,
            ),
        ):
            monitor.scan_sources()
        self.assertFalse(monitor._external["vendor:mouse"]["online"])
        self.assertEqual(
            monitor._external["vendor:mouse"]["status"], "не найдено"
        )

    def test_vendor_devices_publish_before_slow_bluetooth_scan(self):
        state = make_state(
            key="vendor:keyboard",
            kind="keyboard",
            model="2.4G keyboard",
            level=72,
            source="vendor-hid",
        )

        class VendorSource:
            name = "vendor-hid"

            def poll(self):
                return [state]

        class SlowSource:
            name = "windows-bluetooth"

            def poll(self):
                entered.set()
                release.wait(timeout=2)
                return []

        entered = threading.Event()
        release = threading.Event()
        monitor = windows.WindowsMonitor(notify=False, history=False)
        monitor.sources = [VendorSource(), SlowSource()]
        thread = threading.Thread(target=monitor.scan_sources)
        with mock.patch.object(windows, "save_last_known", lambda *a, **kw: None):
            thread.start()
            try:
                self.assertTrue(entered.wait(timeout=2))
                self.assertIn("vendor:keyboard", monitor.snapshot())
            finally:
                release.set()
                thread.join(timeout=2)
        self.assertFalse(thread.is_alive())

    def test_auxiliary_source_states_expire_independently(self):
        monitor = windows.WindowsMonitor(notify=False, history=False)
        state = make_state(
            key="winbt:mouse",
            kind="mouse",
            model="Bluetooth mouse",
            level=72,
            source="windows-bluetooth",
        )
        monitor._publish_auxiliary({"winbt:mouse": state}, now=100)
        self.assertTrue(monitor.snapshot()["winbt:mouse"]["online"])

        monitor._publish_auxiliary({}, now=100 + monitor.EXTERNAL_OFFLINE_GRACE)
        snapshot = monitor.snapshot()["winbt:mouse"]
        self.assertFalse(snapshot["online"])
        self.assertEqual(snapshot["status"], "не найдено")

    def test_auxiliary_source_update_does_not_stale_other_sources(self):
        monitor = windows.WindowsMonitor(notify=False, history=False)
        hid_state = make_state(
            key="winhid:mouse",
            kind="mouse",
            model="HID mouse",
            level=72,
            source="windows-hid",
        )
        bt_state = make_state(
            key="winbt:mouse",
            kind="mouse",
            model="Bluetooth mouse",
            level=72,
            source="windows-bluetooth",
        )
        monitor._publish_auxiliary(
            {"winhid:mouse": hid_state, "winbt:mouse": bt_state}, now=100
        )

        monitor._publish_auxiliary(
            {}, now=100 + monitor.EXTERNAL_OFFLINE_GRACE, source="windows-bluetooth"
        )
        snapshot = monitor.snapshot()

        self.assertTrue(snapshot["winhid:mouse"]["online"])
        self.assertFalse(snapshot["winbt:mouse"]["online"])

    def test_keyboard_remains_online_longer_after_transient_scan_misses(self):
        class FakeSource:
            def __init__(self, state):
                self.states = [state]

            def poll(self):
                return list(self.states)

        monitor = windows.WindowsMonitor(notify=False, history=False)
        source = FakeSource(
            make_state(
                key="vendor:keyboard",
                kind="keyboard",
                model="2.4G keyboard",
                level=72,
                source="test",
            )
        )
        monitor.sources = [source]
        with (
            mock.patch.object(windows, "save_last_known", lambda *a, **kw: None),
            mock.patch.object(windows.time, "time", return_value=100),
        ):
            monitor.scan_sources()

        source.states = []
        with (
            mock.patch.object(windows, "save_last_known", lambda *a, **kw: None),
            mock.patch.object(
                windows.time,
                "time",
                return_value=100 + monitor.MOUSE_OFFLINE_GRACE,
            ),
        ):
            monitor.scan_sources()
        self.assertTrue(monitor._external["vendor:keyboard"]["online"])

        with (
            mock.patch.object(windows, "save_last_known", lambda *a, **kw: None),
            mock.patch.object(
                windows.time,
                "time",
                return_value=100 + monitor.KEYBOARD_OFFLINE_GRACE,
            ),
        ):
            monitor.scan_sources()
        self.assertFalse(monitor._external["vendor:keyboard"]["online"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
