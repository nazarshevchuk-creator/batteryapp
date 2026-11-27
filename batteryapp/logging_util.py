"""Простой журнал в файл: приложение GUI, консоли на Windows нет."""

from __future__ import annotations

import threading
import time

from . import paths

_MAX_BYTES = 512 * 1024
_lock = threading.Lock()


def log(message: str) -> None:
    try:
        paths.ensure_config_dir()
        if paths.LOG_PATH.exists() and paths.LOG_PATH.stat().st_size > _MAX_BYTES:
            old = paths.LOG_PATH.with_name("volt.old.log")
            paths.LOG_PATH.replace(old)
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n"
        with _lock, open(paths.LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
