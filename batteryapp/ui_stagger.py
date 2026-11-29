"""Плавное каскадное появление карточек при запуске (stagger entrance)."""

from __future__ import annotations

from .ui_theme import (
    STAGGER_DELAY_SEC,
    STAGGER_DURATION_SEC,
    STAGGER_SLIDE_PX,
)


def _ease_out_cubic(t: float) -> float:
    k = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - k) ** 3


class CardStaggerEffect:
    """Управляет каскадным появлением карточки с задержкой по её порядковому индексу."""

    def __init__(self, index: int = 0) -> None:
        self.index: int = max(0, index)
        self.elapsed: float = 0.0
        self.progress: float = 0.0
        self.finished: bool = False

    def restart(self, index: int | None = None) -> None:
        if index is not None:
            self.index = max(0, index)
        self.elapsed = 0.0
        self.progress = 0.0
        self.finished = False

    def needs_animation(self) -> bool:
        return not self.finished

    def step(self, dt: float) -> bool:
        if self.finished:
            return False
        dt = max(0.0, min(0.1, dt))
        self.elapsed += dt
        delay = self.index * STAGGER_DELAY_SEC
        if self.elapsed <= delay:
            self.progress = 0.0
            return True

        raw = (self.elapsed - delay) / max(0.05, STAGGER_DURATION_SEC)
        if raw >= 1.0:
            self.progress = 1.0
            self.finished = True
        else:
            self.progress = _ease_out_cubic(raw)
        return True

    @property
    def opacity(self) -> float:
        return 1.0 if self.finished else max(0.0, min(1.0, self.progress))

    @property
    def slide_offset_y(self) -> float:
        if self.finished:
            return 0.0
        return (1.0 - self.progress) * STAGGER_SLIDE_PX
