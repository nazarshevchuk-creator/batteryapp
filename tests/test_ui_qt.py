"""Проверки Qt-интерфейса: чистые функции и сборка окна без дисплея."""

from __future__ import annotations

import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("QT_STYLE_OVERRIDE", None)

try:
    from PySide6.QtWidgets import QApplication

    from batteryapp import ui_qt
except ImportError:  # PySide6 не установлен — тесты UI пропускаются
    ui_qt = None


@unittest.skipIf(ui_qt is None, "PySide6 не установлен")
class UiLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_chip_state(self):
        self.assertEqual(ui_qt.chip_state({"level": 80, "online": True})[1], "online")
        self.assertEqual(ui_qt.chip_state({"level": 80, "online": False})[1], "offline")
        self.assertEqual(
            ui_qt.chip_state({"level": 80, "online": True, "charging": True})[1],
            "charging",
        )
        self.assertEqual(
            ui_qt.chip_state({"level": 100, "online": True, "status": "заряжена"}),
            ("✓  Заряжено", "charged"),
        )
        self.assertEqual(ui_qt.chip_state({"level": None, "online": False})[1], "muted")

    def test_gauge_colors(self):
        self.assertEqual(ui_qt.gauge_color(10, False, True).name(), "#e01c24")
        self.assertEqual(ui_qt.gauge_color(15, False, True).name(), "#e01c24")
        self.assertEqual(ui_qt.gauge_color(16, False, True).name(), "#f5a623")
        self.assertEqual(ui_qt.gauge_color(30, False, True).name(), "#f5a623")
        self.assertEqual(ui_qt.gauge_color(80, False, True).name(), "#2fc27d")
        self.assertEqual(ui_qt.gauge_color(80, True, True).name(), "#6b6fff")
        self.assertEqual(ui_qt.gauge_color(80, False, False).name(), "#8a8a8a")

    def test_compute_stats(self):
        now = time.time()
        samples = [
            {"t": now - 1800, "l": 80, "o": 1},
            {"t": now - 900, "l": 76, "o": 1},
            {"t": now - 60, "l": 74, "o": 1},
        ]
        stats = ui_qt.compute_stats(samples, 3600)
        self.assertIsNotNone(stats)
        self.assertEqual(stats["first"], 80)
        self.assertEqual(stats["last"], 74)
        self.assertEqual(stats["min"], 74)
        self.assertEqual(stats["max"], 80)
        self.assertEqual(stats["count"], 3)

    def test_hides_missing_native_cards_when_external_device_is_present(self):
        snapshot = {
            "mouse": {
                "key": "mouse",
                "kind": "mouse",
                "status": "донгл мыши не найден",
            },
            "keyboard": {
                "key": "keyboard",
                "kind": "keyboard",
                "status": "клавиатура не найдена",
            },
            "vendor:mouse": {
                "key": "vendor:mouse",
                "kind": "mouse",
                "status": "",
            },
        }

        states = ui_qt._visible_states(snapshot)

        self.assertEqual(
            {state["key"] for state in states},
            {"keyboard", "vendor:mouse"},
        )

        snapshot["vendor:keyboard"] = {
            "key": "vendor:keyboard",
            "kind": "keyboard",
            "status": "не найдено",
        }

        states = ui_qt._visible_states(snapshot)

        self.assertEqual(
            {state["key"] for state in states},
            {"vendor:mouse", "vendor:keyboard"},
        )

        # Generic sysfs/UPower HID battery (kind='device') also hides empty placeholders.
        generic_snapshot = {
            "mouse": {
                "key": "mouse",
                "kind": "mouse",
                "online": False,
                "model": None,
                "status": "донгл мыши не найден",
            },
            "keyboard": {
                "key": "keyboard",
                "kind": "keyboard",
                "online": False,
                "model": None,
                "status": "клавиатура не найдена",
            },
            "power:hidpp_battery_0": {
                "key": "power:hidpp_battery_0",
                "kind": "device",
                "online": True,
                "model": "MX Master 3",
                "status": "",
            },
        }
        self.assertEqual(
            {state["key"] for state in ui_qt._visible_states(generic_snapshot)},
            {"power:hidpp_battery_0"},
        )

    def test_window_builds_cards(self):
        class FakeMonitor:
            history = None

            def snapshot(self):
                return {
                    "mouse": {
                        "key": "mouse",
                        "name": "Мышь",
                        "kind": "mouse",
                        "model": "Attack Shark X11",
                        "level": 42,
                        "charging": False,
                        "online": True,
                        "status": "",
                        "updated": time.time(),
                    },
                    "keyboard": {
                        "key": "keyboard",
                        "name": "Клавиатура",
                        "kind": "keyboard",
                        "model": "Attack Shark K86",
                        "level": 88,
                        "charging": True,
                        "online": True,
                        "status": "по кабелю",
                        "updated": time.time(),
                    },
                }

            def tick(self):
                pass

            def scan_sources(self):
                pass

            def stop(self):
                pass

        window = ui_qt.MainWindow(FakeMonitor())
        window.show()
        self.app.processEvents()
        self.assertEqual(set(window.cards), {"mouse", "keyboard"})
        self.assertEqual(window.cards["mouse"].chip.text(), "●  в сети")
        self.assertEqual(window.cards["keyboard"].chip.text(), "⚡  На зарядке")
        window.threshold_spin.setValue(25)
        self.assertEqual(window.threshold_slider.value(), 25)
        self.assertIn("25%", window.threshold_chip.text())
        window.threshold_spin.setValue(15)
        window.grab()
        window.hide()
        window.deleteLater()


if __name__ == "__main__":
    unittest.main(verbosity=2)
