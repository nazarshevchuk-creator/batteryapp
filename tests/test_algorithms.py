"""Проверки алгоритмов Volt: парсер мыши, состояние клавиатуры, история, оповещения."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from unittest import mock

from batteryapp import core


class MouseParserTests(unittest.TestCase):
    def test_x11_100(self):
        self.assertEqual(
            core.parse_mouse_frame(bytes.fromhex("03 55 40 01 64")),
            (0x55, 100, False, ""),
        )

    def test_x11_69(self):
        self.assertEqual(
            core.parse_mouse_frame(bytes.fromhex("03 55 40 01 45")),
            (0x55, 69, False, ""),
        )

    def test_state_02_fully_charged(self):
        self.assertEqual(
            core.parse_mouse_frame(bytes.fromhex("03 55 40 02 64")),
            (0x55, None, True, "заряжается"),
        )

    def test_state_03_charging(self):
        self.assertEqual(
            core.parse_mouse_frame(bytes.fromhex("03 55 40 03 64")),
            (0x55, None, True, "заряжается"),
        )

    def test_zero_level_is_not_measured(self):
        code, level, charging, status = core.parse_mouse_frame(
            bytes.fromhex("03 55 40 01 00")
        )
        self.assertEqual((code, level, charging), (0x55, None, False))
        self.assertIn("не измерен", status)

    def test_tens_code_scales(self):
        # 0x10 и 0x85 присылают уровень в десятках.
        self.assertEqual(
            core.parse_mouse_frame(bytes.fromhex("03 10 40 01 08")),
            (0x10, 80, False, ""),
        )
        self.assertEqual(
            core.parse_mouse_frame(bytes.fromhex("03 85 41 01 07")),
            (0x85, 70, False, ""),
        )

    def test_tens_code_out_of_range(self):
        code, level, charging, status = core.parse_mouse_frame(
            bytes.fromhex("03 10 40 01 0B")
        )
        self.assertIsNone(level)
        self.assertEqual(status, "неизвестный уровень")

    def test_level_out_of_range(self):
        code, level, charging, status = core.parse_mouse_frame(
            bytes.fromhex("03 55 40 01 FF")
        )
        self.assertIsNone(level)
        self.assertEqual(status, "неизвестный уровень")

    def test_invalid_frames(self):
        for raw in (
            "",
            "03 55 40 01",
            "04 55 40 01 64",
            "03 55 42 01 64",
        ):
            self.assertIsNone(core.parse_mouse_frame(bytes.fromhex(raw)))


class MouseReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(
            core, "load_last_known", return_value={}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.saved = []
        save_patcher = mock.patch.object(
            core, "save_last_known", side_effect=lambda k, v: self.saved.append((k, v))
        )
        save_patcher.start()
        self.addCleanup(save_patcher.stop)
        self.reader = core.MouseReader()
        self.reader._last_frame = time.monotonic()

    def feed(self, raw: str):
        self.reader._handle(bytes.fromhex(raw))
        return self.reader.snapshot()

    def test_first_frame_is_not_confirmed(self):
        snap = self.feed("03 55 40 01 64")
        self.assertIsNone(snap["level"])
        self.assertEqual(snap["status"], "подключение…")

    def test_two_equal_frames_confirm(self):
        self.feed("03 55 40 01 64")
        snap = self.feed("03 55 40 01 64")
        self.assertEqual(snap["level"], 100)
        self.assertTrue(snap["online"])
        self.assertFalse(snap["charging"])
        self.assertEqual(snap["model"], "Attack Shark X11")
        self.assertIn(("mouse", 100), self.saved)

    def test_change_updates_after_two_frames(self):
        for _ in range(2):
            self.feed("03 55 40 01 64")
        self.feed("03 55 40 01 45")
        snap = self.feed("03 55 40 01 45")
        self.assertEqual(snap["level"], 69)
        self.assertIn(("mouse", 69), self.saved)

    def test_charging_keeps_last_level(self):
        for _ in range(2):
            self.feed("03 55 40 01 45")
        snap = self.feed("03 55 40 03 64")
        self.assertTrue(snap["charging"])
        self.assertEqual(snap["level"], 69)
        self.assertEqual(snap["status"], "заряжается")

    def test_unknown_level_keeps_last(self):
        for _ in range(2):
            self.feed("03 55 40 01 45")
        snap = self.feed("03 55 40 01 00")
        self.assertEqual(snap["level"], 69)
        self.assertFalse(snap["charging"])

    def test_garbage_is_ignored(self):
        before = self.reader.snapshot()
        self.assertIsNone(core.parse_mouse_frame(b"\x01\x02\x03"))
        after = self.reader.snapshot()
        self.assertEqual(before["level"], after["level"])


class KeyboardDecisionTests(unittest.TestCase):
    def reading(self, level, online=True, status="", name="2.4G Wireless Keyboard"):
        return core.KbReading(
            node=core.HidrawInfo(
                path="/dev/hidraw9", vid=0x3151, pid=0x4015, name=name, descriptor=b""
            ),
            level=level,
            online=online,
            status=status,
        )

    def test_prefers_lowest_valid_level(self):
        decision = core.decide_keyboard_state(
            [self.reading(85), self.reading(40)], wired=False, last_level=None
        )
        self.assertEqual(decision.level, 40)
        self.assertFalse(decision.charging)
        self.assertEqual(decision.wait, 2.0)

    def test_wireless_charging_from_receiver_reply(self):
        reading = core.KbReading(
            node=core.HidrawInfo(
                path="/dev/hidraw9", vid=0x3151, pid=0x4011, name="2.4G Wireless Keyboard", descriptor=b""
            ),
            level=64,
            online=True,
            status="заряжается",
            charging=True,
        )
        decision = core.decide_keyboard_state([reading], wired=False, last_level=64)
        self.assertTrue(decision.charging)
        self.assertTrue(decision.online)
        self.assertEqual(decision.level, 64)
        self.assertEqual(decision.status, "заряжается")

    def test_wired_charges_and_keeps_last(self):
        decision = core.decide_keyboard_state([], wired=True, last_level=85)
        self.assertTrue(decision.charging)
        self.assertTrue(decision.online)
        self.assertEqual(decision.level, 85)
        self.assertEqual(decision.status, "по кабелю")

    def test_no_data_keeps_last(self):
        decision = core.decide_keyboard_state(
            [self.reading(None, status="уровень ещё не получен")],
            wired=False,
            last_level=85,
        )
        self.assertEqual(decision.level, 85)
        self.assertEqual(decision.status, "уровень ещё не получен")

    def test_not_found(self):
        decision = core.decide_keyboard_state([], wired=False, last_level=85)
        self.assertFalse(decision.online)
        self.assertEqual(decision.level, 85)
        self.assertEqual(decision.status, "клавиатура не найдена")

    def test_rising_battery_trend_marks_royuan_keyboard_charging(self):
        with (
            mock.patch.object(core, "load_last_known", return_value={"keyboard": 14}),
            mock.patch.object(core, "HISTORY_PATH", "/nonexistent/history.json"),
        ):
            reader = core.KeyboardReader()
        d1 = core.decide_keyboard_state([self.reading(14)], wired=False, last_level=14)
        self.assertFalse(reader._update_charging_trend(d1).charging)
        d2 = core.decide_keyboard_state([self.reading(32)], wired=False, last_level=14)
        res = reader._update_charging_trend(d2)
        self.assertTrue(res.charging)
        self.assertEqual(res.status, "заряжается")
        # Остаётся на зарядке пока процент держится на 32%
        d3 = core.decide_keyboard_state([self.reading(32)], wired=False, last_level=32)
        self.assertTrue(reader._update_charging_trend(d3).charging)
        # Снимается с зарядки когда процент пошёл вниз
        d4 = core.decide_keyboard_state([self.reading(31)], wired=False, last_level=32)
        self.assertFalse(reader._update_charging_trend(d4).charging)


class HistoryStoreTests(unittest.TestCase):
    def test_records_changes_and_heartbeat(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "history.json")
            store = core.HistoryStore(path=path)
            store.record({"key": "mouse", "level": 100, "online": True})
            store.record({"key": "mouse", "level": 100, "online": True})
            samples = store.samples("mouse")
            self.assertEqual(len(samples), 1)  # без изменений и без heartbeat

            store.record({"key": "mouse", "level": 99, "online": True})
            samples = store.samples("mouse")
            self.assertEqual(len(samples), 2)
            self.assertEqual(samples[-1]["l"], 99)

    def test_persists_and_filters_old(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "history.json")
            store = core.HistoryStore(path=path)
            old = time.time() - core.HISTORY_MAX_AGE - 60
            store._data["mouse"] = [
                {"t": int(old), "l": 50, "o": 1, "c": 0},
                {"t": int(time.time()), "l": 100, "o": 1, "c": 0},
            ]
            store.save()
            reloaded = core.HistoryStore(path=path)
            samples = reloaded.samples("mouse")
            self.assertEqual(len(samples), 1)
            self.assertEqual(samples[0]["l"], 100)


class NotifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        patcher = mock.patch.object(
            core.subprocess,
            "Popen",
            side_effect=lambda args, **kw: self.calls.append(args),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        # На Windows уведомления идут через winotify; тест проверяет
        # Linux-ветку notify-send, поэтому фиксируем платформу.
        platform_patcher = mock.patch.object(core.sys, "platform", "linux")
        platform_patcher.start()
        self.addCleanup(platform_patcher.stop)
        sound_patcher = mock.patch.object(core.notify_sound, "play")
        self.sound = sound_patcher.start()
        self.addCleanup(sound_patcher.stop)
        settings_patcher = mock.patch.object(
            core, "SETTINGS_PATH", os.path.join(self.tmp.name, "settings.json")
        )
        settings_patcher.start()
        self.addCleanup(settings_patcher.stop)
        core.Notifier.THRESHOLD = 15
        core.Notifier.REARM = 20
        self.notifier = core.Notifier(path=os.path.join(self.tmp.name, "state.json"))

    def check(self, level, **kw):
        state = {
            "key": "mouse",
            "level": level,
            "online": True,
            "charging": False,
            "name": "Мышь",
            "model": "Attack Shark X11",
        }
        state.update(kw)
        self.notifier.check(state)

    def test_threshold_and_no_spam(self):
        self.check(16)
        self.assertEqual(len(self.calls), 0)
        self.check(15)
        self.assertEqual(len(self.calls), 1)
        self.check(14)
        self.assertEqual(len(self.calls), 1)
        self.check(20)
        self.check(15)
        self.assertEqual(len(self.calls), 1)
        self.check(21)
        self.check(15)
        self.assertEqual(len(self.calls), 2)

    def test_charging_and_offline_are_ignored(self):
        self.check(5, charging=True)
        self.check(5, online=False)
        self.assertEqual(len(self.calls), 0)

    def test_notification_uses_volt_name_and_icon(self):
        self.check(7)
        args = self.calls[-1]
        self.assertIn("Volt", args)
        self.assertTrue(any(str(a).endswith("assets/icon.png") for a in args))
        self.assertIn("осталось 7%", " ".join(args))
        self.sound.assert_called_once_with()

    def test_linux_sound_can_be_disabled_by_env(self):
        with mock.patch.dict(os.environ, {"VOLT_NOTIFY_SOUND": "off"}):
            self.assertFalse(core.notify_sound.enabled())
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOLT_NOTIFY_SOUND", None)
            self.assertTrue(core.notify_sound.enabled())

    def test_windows_tray_sender_takes_priority(self):
        toast = mock.Mock()
        winotify = mock.Mock()
        winotify.Notification.return_value = toast
        sender = mock.Mock(return_value=True)

        with (
            mock.patch.object(core.sys, "platform", "win32"),
            mock.patch.dict("sys.modules", {"winotify": winotify}),
        ):
            self.notifier.set_sender(sender)
            self.check(15)

        sender.assert_called_once()
        self.assertIn("осталось 15%", sender.call_args.args[0])
        winotify.Notification.assert_not_called()

    def test_windows_falls_back_to_winotify_when_tray_fails(self):
        toast = mock.Mock()
        winotify = mock.Mock()
        winotify.Notification.return_value = toast
        sender = mock.Mock(return_value=False)

        with (
            mock.patch.object(core.sys, "platform", "win32"),
            mock.patch.dict("sys.modules", {"winotify": winotify}),
        ):
            self.notifier.set_sender(sender)
            self.check(15)

        winotify.Notification.assert_called_once()
        toast.show.assert_called_once_with()

    def test_windows_notification_triggers_at_fifteen_percent(self):
        toast = mock.Mock()
        winotify = mock.Mock()
        winotify.Notification.return_value = toast

        with (
            mock.patch.object(core.sys, "platform", "win32"),
            mock.patch.dict("sys.modules", {"winotify": winotify}),
        ):
            self.check(16)
            self.check(15)

        winotify.Notification.assert_called_once()
        self.assertIn("осталось 15%", winotify.Notification.call_args.kwargs["title"])
        toast.show.assert_called_once_with()

    def test_custom_threshold_persists_and_triggers(self):
        settings_path = os.path.join(self.tmp.name, "settings.json")
        with mock.patch.object(core, "SETTINGS_PATH", settings_path):
            self.assertEqual(self.notifier.set_threshold(35), 35)
            self.assertEqual(core.get_notify_threshold(), 35)
            self.check(36)
            self.assertEqual(len(self.calls), 0)
            self.check(35)
            self.assertEqual(len(self.calls), 1)
            self.notifier.set_threshold(15)


if __name__ == "__main__":
    unittest.main(verbosity=2)
