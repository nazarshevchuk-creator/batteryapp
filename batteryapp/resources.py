"""Поиск ресурсов и в исходниках, и внутри PyInstaller-сборки."""

from __future__ import annotations

import sys
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        # PyInstaller кладёт datas в _MEIPASS, сохраняя путь batteryapp/assets.
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "batteryapp"
    return Path(__file__).resolve().parent


def resource_path(*parts: str) -> str:
    return str(_base_dir().joinpath(*parts))


def icon_path() -> str:
    name = "icon.ico" if sys.platform == "win32" else "icon.png"
    return resource_path("assets", name)
