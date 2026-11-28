"""Автозапуск Volt при входе в систему."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from . import paths

APP_ID = "ru.mazik23.volt"
RUN_VALUE = "Volt"


def _executable() -> str:
    exe = Path(sys.executable)
    if sys.platform == "win32" and exe.name.lower() == "python.exe":
        windowed = exe.with_name("pythonw.exe")
        if windowed.exists():
            return str(windowed)
    return str(exe)


def _command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [_executable()]
    return [_executable(), "-m", "batteryapp"]


def _command_line() -> str:
    args = _command() + ["--hidden"]
    if sys.platform == "win32":
        return subprocess.list2cmdline(args)
    return " ".join(shlex.quote(part) for part in args)


def _linux_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "autostart" / f"{APP_ID}.desktop"


def is_enabled() -> bool:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
            ) as key:
                winreg.QueryValueEx(key, RUN_VALUE)
            return True
        except OSError:
            return False
    return _linux_path().is_file()


def set_enabled(enabled: bool) -> bool:
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                if enabled:
                    winreg.SetValueEx(
                        key, RUN_VALUE, 0, winreg.REG_SZ, _command_line()
                    )
                else:
                    try:
                        winreg.DeleteValue(key, RUN_VALUE)
                    except FileNotFoundError:
                        pass
            return True

        path = _linux_path()
        if enabled:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=Volt\n"
                "Comment=Заряд беспроводных устройств\n"
                f"Exec={_command_line()}\n"
                "Terminal=false\n"
                "X-GNOME-Autostart-enabled=true\n",
                encoding="utf-8",
            )
        else:
            path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def ensure_default_enabled() -> bool:
    """Enable login startup once, unless the user has already chosen a setting."""
    marker = paths.CONFIG_DIR / "autostart-configured"
    try:
        if marker.is_file():
            return True
        if not set_enabled(True):
            return False
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("enabled\n", encoding="utf-8")
        return True
    except OSError:
        return False
