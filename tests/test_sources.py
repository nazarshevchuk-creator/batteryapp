"""Проверки стандартных источников заряда: sysfs, BlueZ, UPower."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from batteryapp import sources


UPOWER_DUMP = """\
Device: /org/freedesktop/UPower/devices/mouse_hidpp_battery_0
  native-path:          /sys/devices/pci0000:00/power_supply/hidpp_battery_0
  vendor:               Logitech
  model:                MX Master 3
  serial:               1234
  power supply:         yes
  updated:              Sat 28 Nov 2026 10:00:00 AM MSK (10 seconds ago)
  has history:          yes
  has statistics:       yes
  mouse
    present:             yes
    rechargeable:        yes
    state:               discharging
    warning-level:       none
    percentage:          78%
    icon-name:          'battery-good-symbolic'

Device: /org/freedesktop/UPower/devices/keyboard_bluez_AA_BB
  native-path:          /org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF
  vendor:               Keychron
  model:                K8 Pro
  power supply:         yes
  updated:              Sat 28 Nov 2026 10:00:00 AM MSK (10 seconds ago)
  has history:          no
  has statistics:       no
  keyboard
    present:             yes
    rechargeable:        yes
    state:               charging
    warning-level:       none
    percentage:          42%
    icon-name:          'battery-good-charging-symbolic'

Device: /org/freedesktop/UPower/devices/headset_bluez_11_22
  native-path:          /org/bluez/hci0/dev_11_22_33_44_55_66
  vendor:               Logitech
  model:                G435
  power supply:         yes
  updated:              Sat 28 Nov 2026 10:00:00 AM MSK (10 seconds ago)
  has history:          no
  has statistics:       no
  headset
    present:             yes
    state:               discharging
    percentage:          55%
    icon-name:          'battery-good-symbolic'

Device: /org/freedesktop/UPower/devices/DisplayDevice
  power supply:         no
  updated:              Sat 28 Nov 2026 10:00:00 AM MSK (10 seconds ago)
  has history:          no
  has statistics:       no
  unknown
    warning-level:       none
    percentage:          0%
    icon-name:          'battery-missing-symbolic'
"""


class UPowerParseTests(unittest.TestCase):
    def test_parses_mouse_and_keyboard(self):
        states = sources.parse_upower_dump(UPOWER_DUMP)
        by_key = {s["key"]: s for s in states}

        mouse = by_key["power:hidpp_battery_0"]
        self.assertEqual(mouse["kind"], "mouse")
        self.assertEqual(mouse["level"], 78)
        self.assertFalse(mouse["charging"])
        self.assertEqual(mouse["model"], "MX Master 3")

        keyboard = by_key["upower:keyboard_bluez_AA_BB"]
        self.assertEqual(keyboard["kind"], "keyboard")
        self.assertEqual(keyboard["level"], 42)
        self.assertTrue(keyboard["charging"])

    def test_audio_and_display_are_ignored(self):
        states = sources.parse_upower_dump(UPOWER_DUMP)
        models = {s["model"] for s in states}
        self.assertNotIn("G435", models)
        self.assertEqual(len(states), 2)


class SysfsSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self._write("mouse_battery", type="Battery", scope="Device",
                    capacity="64", status="Discharging", model_name="Wireless Mouse")
        self._write("kbd_battery", type="Battery", scope="Device",
                    capacity="37", status="Charging", model_name="Wireless Keyboard")
        self._write("headset_battery", type="Battery", scope="Device",
                    capacity="55", status="Discharging", model_name="G435 Headset")
        self._write("hidpp_battery_0", type="Battery", scope="Device",
                    capacity="73", status="Discharging", model_name="MX Master 3")
        self._write("phone_battery", type="Battery", scope="Device",
                    capacity="99", status="Discharging", model_name="Pixel 9")
        self._write("BAT0", type="Battery", scope="System",
                    capacity="90", status="Discharging", model_name="Laptop")
        self._write("ac", type="Mains", scope="System")
        patcher = mock.patch.object(sources, "POWER_SUPPLY", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _write(self, name, **values):
        directory = os.path.join(self.root, name)
        os.makedirs(directory)
        for key, value in values.items():
            with open(os.path.join(directory, key), "w", encoding="utf-8") as f:
                f.write(value + "\n")

    def test_finds_peripherals_only(self):
        states = sources.SysfsSource().poll()
        by_key = {s["key"]: s for s in states}
        self.assertEqual(
            set(by_key),
            {
                "power:mouse_battery",
                "power:kbd_battery",
                "power:hidpp_battery_0",
            },
        )

        self.assertEqual(by_key["power:mouse_battery"]["level"], 64)
        self.assertEqual(by_key["power:mouse_battery"]["kind"], "mouse")
        self.assertFalse(by_key["power:mouse_battery"]["charging"])

        self.assertEqual(by_key["power:kbd_battery"]["level"], 37)
        self.assertTrue(by_key["power:kbd_battery"]["charging"])

        # Имя без слова «mouse», но это HID-батарея — показываем.
        self.assertEqual(by_key["power:hidpp_battery_0"]["kind"], "device")
        self.assertEqual(by_key["power:hidpp_battery_0"]["level"], 73)


class BluezHelpersTests(unittest.TestCase):
    def test_icon_mapping(self):
        self.assertEqual(sources.kind_from_bluetooth_icon("input-mouse"), "mouse")
        self.assertEqual(sources.kind_from_bluetooth_icon("input-keyboard"), "keyboard")
        self.assertEqual(sources.kind_from_bluetooth_icon("audio-headset"), "headset")

    def test_class_mapping(self):
        self.assertEqual(sources.kind_from_bluetooth_class(0x000540), "keyboard")
        self.assertEqual(sources.kind_from_bluetooth_class(0x000580), "mouse")
        self.assertEqual(sources.kind_from_bluetooth_class(0x0005C0), "keyboard")
        self.assertIsNone(sources.kind_from_bluetooth_class(0x000100))

    def test_audio_detection(self):
        self.assertTrue(sources.is_audio("Logitech G435 Headset"))
        self.assertTrue(sources.is_audio(None, "audio-headphones"))
        self.assertFalse(sources.is_audio("MX Master 3"))


class MergeTests(unittest.TestCase):
    def state(self, key, kind="mouse", model="MX Master 3", level=80, source="test"):
        return sources.make_state(
            key=key, kind=kind, model=model, level=level, source=source
        )

    def test_same_key_keeps_first(self):
        merged = sources.merge_states(
            [self.state("power:x", level=80), self.state("power:x", level=79)]
        )
        self.assertEqual(list(merged), ["power:x"])
        self.assertEqual(merged["power:x"]["level"], 80)

    def test_upower_upgrades_generic_sysfs_kind(self):
        merged = sources.merge_states(
            [
                self.state("power:x", kind="device", source="sysfs"),
                self.state("power:x", kind="mouse", source="upower"),
            ]
        )
        self.assertEqual(merged["power:x"]["kind"], "mouse")

    def test_same_model_from_different_sources_is_deduped(self):
        merged = sources.merge_states(
            [
                self.state("power:x", model="MX Master 3", source="sysfs"),
                self.state("bluez:AA", model="MX  Master 3", source="bluez"),
            ]
        )
        self.assertEqual(list(merged), ["power:x"])

    def test_same_model_same_source_is_kept(self):
        merged = sources.merge_states(
            [
                self.state("power:x", model="MX Master 3", source="sysfs"),
                self.state("power:y", model="MX Master 3", source="sysfs"),
            ]
        )
        self.assertEqual(set(merged), {"power:x", "power:y"})

    def test_same_model_with_very_different_level_is_kept(self):
        merged = sources.merge_states(
            [
                self.state("power:x", level=64, source="sysfs"),
                self.state("bluez:AA", level=20, source="bluez"),
            ]
        )
        self.assertEqual(len(merged), 2)

    def test_different_kind_is_not_deduped(self):
        merged = sources.merge_states(
            [
                self.state("power:x", kind="mouse", model="Combo", source="sysfs"),
                self.state("bluez:AA", kind="keyboard", model="Combo", source="bluez"),
            ]
        )
        self.assertEqual(len(merged), 2)


class FakeSource:
    def __init__(self, states):
        self.states = states

    def poll(self):
        return list(self.states)


class MonitorExternalTests(unittest.TestCase):
    def setUp(self):
        from batteryapp import core

        self.core = core
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(core, "save_last_known", lambda *a, **kw: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_external_device_tolerates_transient_scan_misses(self):
        monitor = self.core.Monitor(notify=False, history=False)
        state = sources.make_state(
            key="power:x",
            kind="mouse",
            model="MX Master 3",
            level=64,
            source="test",
        )
        source = FakeSource([state])
        monitor.sources = [source]
        with mock.patch.object(self.core.time, "time", return_value=100):
            monitor.scan_sources()

        source.states = []
        with mock.patch.object(
            self.core.time,
            "time",
            return_value=100 + self.core.EXTERNAL_OFFLINE_GRACE - 1,
        ):
            monitor.scan_sources()

        snap = monitor.snapshot()
        self.assertTrue(snap["power:x"]["online"])

        source.states = [
            sources.make_state(
                key="power:x",
                kind="mouse",
                model="MX Master 3",
                level=63,
                source="test",
            )
        ]
        with mock.patch.object(
            self.core.time, "time", return_value=100 + self.core.EXTERNAL_OFFLINE_GRACE
        ):
            monitor.scan_sources()

        snap = monitor.snapshot()
        self.assertIn("power:x", snap)
        self.assertTrue(snap["power:x"]["online"])
        self.assertEqual(snap["power:x"]["level"], 63)

        source.states = []
        with mock.patch.object(
            self.core.time,
            "time",
            return_value=100 + 2 * self.core.EXTERNAL_OFFLINE_GRACE - 1,
        ):
            monitor.scan_sources()
        self.assertTrue(monitor.snapshot()["power:x"]["online"])

        with mock.patch.object(
            self.core.time,
            "time",
            return_value=100 + 2 * self.core.EXTERNAL_OFFLINE_GRACE,
        ):
            monitor.scan_sources()
        snap = monitor.snapshot()
        self.assertFalse(snap["power:x"]["online"])
        self.assertEqual(snap["power:x"]["level"], 63)
        self.assertEqual(snap["power:x"]["status"], "не найдено")

    def test_last_known_fills_missing_level(self):
        monitor = self.core.Monitor(notify=False, history=False)
        monitor._last_known = {"power:x": 55}
        monitor.sources = [
            FakeSource(
                [
                    sources.make_state(
                        key="power:x",
                        kind="mouse",
                        model="MX Master 3",
                        level=None,
                        source="test",
                    )
                ]
            )
        ]
        monitor.scan_sources()
        self.assertEqual(monitor.snapshot()["power:x"]["level"], 55)


if __name__ == "__main__":
    unittest.main(verbosity=2)
