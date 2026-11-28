"""Tests for first-run login startup configuration."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from batteryapp import autostart


class AutostartDefaultTests(unittest.TestCase):
    def test_enables_once_and_preserves_a_later_opt_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp)
            with (
                mock.patch.object(autostart.paths, "CONFIG_DIR", config_dir),
                mock.patch.object(
                    autostart, "set_enabled", return_value=True
                ) as set_enabled,
            ):
                self.assertTrue(autostart.ensure_default_enabled())
                self.assertTrue((config_dir / "autostart-configured").is_file())
                set_enabled.assert_called_once_with(True)

                set_enabled.reset_mock()
                self.assertTrue(autostart.ensure_default_enabled())
                set_enabled.assert_not_called()

    def test_does_not_mark_default_when_enable_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp)
            with (
                mock.patch.object(autostart.paths, "CONFIG_DIR", config_dir),
                mock.patch.object(autostart, "set_enabled", return_value=False),
            ):
                self.assertFalse(autostart.ensure_default_enabled())
                self.assertFalse((config_dir / "autostart-configured").exists())

    def test_windows_startup_uses_registry_and_hidden_flag(self):
        run_key = object()
        winreg = SimpleNamespace(
            HKEY_CURRENT_USER=object(),
            KEY_SET_VALUE=object(),
            REG_SZ=object(),
            OpenKey=mock.MagicMock(),
            SetValueEx=mock.Mock(),
        )
        winreg.OpenKey.return_value.__enter__.return_value = run_key

        with (
            mock.patch.dict(sys.modules, {"winreg": winreg}),
            mock.patch.object(autostart.sys, "platform", "win32"),
            mock.patch.object(
                autostart.sys, "executable", r"C:\Users\Volt App\Volt.exe"
            ),
            mock.patch.object(autostart.sys, "frozen", True, create=True),
        ):
            self.assertTrue(autostart.set_enabled(True))

        args = winreg.SetValueEx.call_args.args
        self.assertEqual(args[:4], (run_key, "Volt", 0, winreg.REG_SZ))
        self.assertEqual(args[4], '"C:\\Users\\Volt App\\Volt.exe" --hidden')


if __name__ == "__main__":
    unittest.main()
