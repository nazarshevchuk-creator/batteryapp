"""Пути к данным приложения на Linux и Windows."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def config_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return Path(base) / "Volt"
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    # Старое имя оставляем, чтобы не потерять историю у существующих
    # пользователей Linux.
    return Path(base) / "batteryapp"


CONFIG_DIR = config_dir()
HISTORY_PATH = CONFIG_DIR / "history.json"
LAST_KNOWN_PATH = CONFIG_DIR / "last_known.json"
NOTIFIER_PATH = CONFIG_DIR / "state.json"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
LOG_PATH = CONFIG_DIR / "volt.log"
DIAGNOSE_PATH = CONFIG_DIR / "diagnose.txt"


def ensure_config_dir() -> Path:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    return CONFIG_DIR
