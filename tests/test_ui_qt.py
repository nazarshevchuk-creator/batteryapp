"""Проверки Qt-интерфейса: чистые функции и сборка окна без дисплея."""

from __future__ import annotations

import os
import time
import unittest
from unittest import mock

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

        with (
            mock.patch.object(ui_qt, "get_notify_threshold", return_value=15),
            mock.patch.object(ui_qt, "set_notify_threshold", side_effect=lambda v: v),
        ):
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

            # Клик по карточке открывает встроенную панель истории с анимацией
            window._open_detail("keyboard")
            self.assertEqual(window.stack.currentIndex(), 1)
            self.assertEqual(window.detail_panel.key, "keyboard")
            window._on_anim_frame()
            window._close_detail_panel()
            self.assertEqual(window.stack.currentIndex(), 0)

            window.grab()
            window.hide()
            self.assertFalse(window.anim_timer.isActive())
            window.deleteLater()

    def test_animations_particles_hover_and_gradient_rules(self):
        # Градиент дуги по уровню: >50% зелёный->бирюзовый, 20-50% жёлтый, <20% красный
        c_high_s, c_high_e = ui_qt.gauge_gradient_colors(78, False, True)
        self.assertEqual((c_high_s.name(), c_high_e.name()), ("#2fc27d", "#00e5ff"))

        c_mid_s, c_mid_e = ui_qt.gauge_gradient_colors(35, False, True)
        self.assertEqual((c_mid_s.name(), c_mid_e.name()), ("#f5a623", "#ffd54f"))

        c_low_s, c_low_e = ui_qt.gauge_gradient_colors(14, False, True)
        self.assertEqual((c_low_s.name(), c_low_e.name()), ("#e01c24", "#ff5252"))

        # Count-up анимация и вспышка при 100% на кольце
        gauge = ui_qt.RingGauge(122)
        gauge.set_value(80, charging=True, online=True)
        self.assertLess(gauge._display_level, 80.0)
        for _ in range(30):
            gauge.step_animation(0.05)
        self.assertAlmostEqual(gauge._display_level, 80.0, places=0)

        gauge.set_value(100, charging=True, online=True)
        self.assertGreater(gauge._full_flash, 0.5)
        gauge.grab()

        # Карточка: частицы при зарядке, hover-подъём и низкий заряд
        card = ui_qt.DeviceCard("keyboard")
        card.update_state(
            {
                "key": "keyboard",
                "name": "Клавиатура",
                "kind": "keyboard",
                "model": "ROYUAN 2.4G Wireless Keyboard",
                "level": 32,
                "charging": True,
                "online": True,
                "status": "заряжается",
            }
        )
        card._hovered = True
        for _ in range(10):
            card.step_animation(0.03)
        self.assertGreater(card._hover_progress, 0.5)
        card.grab()

        card.update_state(
            {
                "key": "keyboard",
                "name": "Клавиатура",
                "kind": "keyboard",
                "model": "ROYUAN 2.4G Wireless Keyboard",
                "level": 12,
                "charging": False,
                "online": True,
                "status": "",
            }
        )
        self.assertTrue(card._low)
        card.step_animation(0.03)
        card.grab()
        card.deleteLater()
        gauge.deleteLater()

    def test_next_level_wow_effects(self):
        from PySide6.QtCore import QPointF

        # 1. Крупные карточки и большое кольцо
        card = ui_qt.DeviceCard("keyboard", stagger_index=1)
        self.assertGreaterEqual(card.minimumWidth(), 520)
        self.assertGreaterEqual(card.height(), 270)
        self.assertGreaterEqual(card.gauge.width(), 170)

        # 2. Волна жидкости внутри кольца (две волны с разной фазой + ускорение при зарядке)
        p1_before, p2_before = card.gauge.liquid.phase1, card.gauge.liquid.phase2
        card.gauge.liquid.step(0.05, charging=True)
        self.assertNotEqual(card.gauge.liquid.phase1, p1_before)
        self.assertNotEqual(card.gauge.liquid.phase2, p2_before)

        # 3. Искры по дуге и круговые волны от карточки при зарядке
        card.gauge.sparks.step(0.05, 180.0)
        card.ripples.step(0.1)
        self.assertGreater(card.ripples.time_acc, 0.0)

        # 4. Вспышка и волна света по окну в момент подключения зарядки
        shock = ui_qt.ChargingShockwaveEffect()
        shock.trigger(QPointF(300.0, 200.0))
        self.assertTrue(shock.active)
        shock.step(0.2)
        self.assertTrue(shock.active)

        # 5. 3D-наклон карточки за курсором (tilt) и блик за мышью
        card.tilt.set_cursor(QPointF(480.0, 40.0), card.width(), card.height())
        card.tilt.step(0.1)
        self.assertGreater(card.tilt.norm_x, 0.1)
        self.assertLess(card.tilt.norm_y, -0.1)

        # 6. Фон: зарядка = голубой, норма = фиолетовый, ниже порога = красный
        bg = ui_qt.AmbientBackground()
        bg.set_state_targets(any_charging=True, any_low=False)
        for _ in range(5):
            bg.step(0.08)
        self.assertGreater(bg.charging_mix, 0.5)

        # 7. Мини-график на карточке и оценка времени до полной зарядки (ETA)
        now = time.time()
        samples = [
            {"t": now - 600, "l": 30, "o": 1, "c": 1},
            {"t": now - 300, "l": 35, "o": 1, "c": 1},
            {"t": now, "l": 40, "o": 1, "c": 1},
        ]
        eta_mins = ui_qt.estimate_full_charge_minutes(40, True, samples)
        self.assertIsNotNone(eta_mins)
        self.assertGreater(eta_mins, 0)
        eta_str = ui_qt.format_charge_eta(40, True, samples)
        self.assertIn("До 100%", eta_str)

        # Сигнал подключения зарядки при переходе False -> True
        triggered = []
        card.chargingStarted.connect(triggered.append)
        card.update_state(
            {"key": "keyboard", "name": "Клавиатура", "level": 40, "charging": False, "online": True},
            samples=samples,
        )
        card.update_state(
            {"key": "keyboard", "name": "Клавиатура", "level": 41, "charging": True, "online": True},
            samples=samples,
        )
        self.assertEqual(triggered, ["keyboard"])
        self.assertFalse(card.eta_label.isHidden())
        self.assertIn("До 100%", card.eta_label.text())

        # 8. Плавное появление карточек при запуске (stagger)
        self.assertFalse(card.stagger.finished)
        for _ in range(20):
            card.step_animation(0.05)
        self.assertTrue(card.stagger.finished)
        card.grab()
        card.deleteLater()


if __name__ == "__main__":
    unittest.main(verbosity=2)
