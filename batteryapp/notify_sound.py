"""Лёгкий звук уведомления без внешних зависимостей.

Linux: проигрываем короткий мягкий сигнал через первый доступный плеер
(PipeWire/PulseAudio/ALSA). Windows: звук по умолчанию даёт сам тост,
поэтому там звук нужен только для ручной проверки.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from . import resources

# Порядок важен: PipeWire и PulseAudio звучат одинаково, ALSA — запасной путь.
_LINUX_PLAYERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("paplay", ()),
    ("pw-play", ()),
    ("aplay", ("-q",)),
)

_DISABLED_VALUES = {"0", "off", "false", "no", "none"}


def sound_path() -> str:
    return resources.resource_path("assets", "notify.wav")


def enabled() -> bool:
    value = os.environ.get("VOLT_NOTIFY_SOUND", "").strip().lower()
    return value not in _DISABLED_VALUES


def play() -> bool:
    """Проигрывает сигнал асинхронно. Возвращает True, если запуск удался."""
    if not enabled():
        return False
    path = sound_path()
    if not os.path.isfile(path):
        return False

    if sys.platform == "win32":
        try:
            import winsound

            winsound.PlaySound(
                path,
                winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
            )
            return True
        except Exception:  # noqa: BLE001 — звук не должен ломать уведомление
            return False

    for name, extra in _LINUX_PLAYERS:
        player = shutil.which(name)
        if not player:
            continue
        try:
            subprocess.Popen(
                [player, *extra, path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except OSError:
            continue
    return False
