"""Эффекты зарядки Volt: искры по дуге кольца, круговые волны от карточки и волна света по окну."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPen,
    QRadialGradient,
)

from .ui_theme import (
    ACCENT_COLOR,
    ACCENT_END_COLOR,
    ARC_SPARK_COUNT,
    ARC_SPARK_SPEED_MAX,
    ARC_SPARK_SPEED_MIN,
    CARD_RADIUS,
    CARD_RIPPLE_COUNT,
    CARD_RIPPLE_MAX_SPREAD,
    CARD_RIPPLE_PERIOD,
    SHOCKWAVE_DURATION_SEC,
    SHOCKWAVE_FLASH_ALPHA,
    SHOCKWAVE_RING_WIDTH,
    lerp_color,
)


@dataclass
class _Spark:
    progress: float     # 0.0 .. 1.0 вдоль заполненной дуги
    speed_deg: float    # угловая скорость (град/с)
    size: float         # радиус ядра искры
    jitter_phase: float # фаза радиального дрожания
    hue_mix: float      # 0..1


class ArcSparksEffect:
    """Яркие искры, бегущие вдоль заполненной дуги кольца во время зарядки."""

    def __init__(self, count: int = ARC_SPARK_COUNT, seed: int = 77) -> None:
        self._rng = random.Random(seed)
        self.sparks: list[_Spark] = [self._spawn() for _ in range(count)]

    def _spawn(self) -> _Spark:
        return _Spark(
            progress=self._rng.uniform(0.0, 1.0),
            speed_deg=self._rng.uniform(ARC_SPARK_SPEED_MIN, ARC_SPARK_SPEED_MAX),
            size=self._rng.uniform(1.5, 3.0),
            jitter_phase=self._rng.uniform(0.0, math.tau),
            hue_mix=self._rng.uniform(0.0, 1.0),
        )

    def step(self, dt: float, span_deg: float) -> None:
        dt = max(0.0, min(0.1, dt))
        eff_span = max(30.0, span_deg)
        for sp in self.sparks:
            sp.progress += (sp.speed_deg * dt) / eff_span
            sp.jitter_phase += dt * 9.5
            if sp.progress >= 1.0:
                sp.progress -= 1.0
                sp.hue_mix = self._rng.uniform(0.0, 1.0)

    def paint(
        self,
        painter: QPainter,
        center: QPointF,
        arc_radius: float,
        span_deg: float,
        stroke: float,
    ) -> None:
        if span_deg <= 8.0 or arc_radius <= 8.0:
            return
        painter.save()
        painter.setPen(Qt.NoPen)

        c_cyan = QColor(65, 240, 255)
        c_gold = QColor(200, 250, 255)

        for sp in self.sparks:
            # Угол на дуге: старт с 90° (верх) по часовой стрелке
            angle_deg = 90.0 - sp.progress * span_deg
            rad = math.radians(angle_deg)

            # Плавное появление в начале дуги и затухание у конца
            fade_in = min(1.0, sp.progress / 0.14)
            fade_out = min(1.0, (1.0 - sp.progress) / 0.16)
            alpha = max(0.0, min(1.0, fade_in * fade_out))
            if alpha <= 0.04:
                continue

            radial_offset = math.sin(sp.jitter_phase) * (stroke * 0.34)
            r = arc_radius + radial_offset
            px = center.x() + r * math.cos(rad)
            py = center.y() - r * math.sin(rad)

            col = lerp_color(c_cyan, c_gold, sp.hue_mix)
            glow_r = sp.size * 3.1
            grad = QRadialGradient(QPointF(px, py), glow_r)
            grad.setColorAt(0.0, QColor(255, 255, 255, int(245 * alpha)))
            grad.setColorAt(0.35, QColor(col.red(), col.green(), col.blue(), int(185 * alpha)))
            grad.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
            painter.setBrush(grad)
            painter.drawEllipse(QPointF(px, py), glow_r, glow_r)

        painter.restore()


class CardRippleEffect:
    """Мягкие круговые/контурные волны, расходящиеся от карточки во время зарядки."""

    def __init__(self) -> None:
        self.time_acc: float = 0.0

    def step(self, dt: float) -> None:
        dt = max(0.0, min(0.1, dt))
        self.time_acc = (self.time_acc + dt) % CARD_RIPPLE_PERIOD

    def paint(self, painter: QPainter, card_rect: QRectF) -> None:
        painter.save()
        painter.setBrush(Qt.NoBrush)

        for i in range(CARD_RIPPLE_COUNT):
            phase = ((self.time_acc / CARD_RIPPLE_PERIOD) + i / CARD_RIPPLE_COUNT) % 1.0
            spread = phase * CARD_RIPPLE_MAX_SPREAD
            # Плавное угасание по мере удаления от карточки
            alpha = int(115 * (1.0 - phase) ** 1.65)
            if alpha <= 2:
                continue

            col = lerp_color(ACCENT_END_COLOR, ACCENT_COLOR, phase)
            col.setAlpha(alpha)
            width = max(1.0, 2.2 * (1.0 - phase * 0.55))
            r_rect = card_rect.adjusted(-spread, -spread, spread, spread)
            painter.setPen(QPen(col, width))
            painter.drawRoundedRect(
                r_rect,
                CARD_RADIUS + spread,
                CARD_RADIUS + spread,
            )

        painter.restore()


class ChargingShockwaveEffect:
    """Вспышка и круговая волна света по всему окну в момент подключения зарядки."""

    def __init__(self) -> None:
        self.active: bool = False
        self.elapsed: float = 0.0
        self.origin: QPointF = QPointF(0.0, 0.0)

    def trigger(self, origin: QPointF) -> None:
        self.active = True
        self.elapsed = 0.0
        self.origin = QPointF(origin)

    def step(self, dt: float) -> bool:
        if not self.active:
            return False
        dt = max(0.0, min(0.1, dt))
        self.elapsed += dt
        if self.elapsed >= SHOCKWAVE_DURATION_SEC:
            self.active = False
            self.elapsed = 0.0
        return True

    def paint(self, painter: QPainter, width: int, height: int) -> None:
        if not self.active:
            return
        t = max(0.0, min(1.0, self.elapsed / max(0.05, SHOCKWAVE_DURATION_SEC)))
        ease = 1.0 - (1.0 - t) ** 2.6  # быстрый старт, мягкое затухание

        max_dim = math.hypot(float(width), float(height)) * 1.1
        radius = max(24.0, ease * max_dim)

        painter.save()
        painter.setPen(Qt.NoPen)

        # 1. Короткая мягкая вспышка по всему окну в первые ~250 мс
        if t < 0.35:
            flash_k = (1.0 - t / 0.35) ** 2.0
            flash_grad = QRadialGradient(self.origin, max_dim * 0.75)
            flash_grad.setColorAt(
                0.0, QColor(145, 245, 255, int(SHOCKWAVE_FLASH_ALPHA * flash_k))
            )
            flash_grad.setColorAt(
                0.5, QColor(80, 175, 255, int(SHOCKWAVE_FLASH_ALPHA * 0.45 * flash_k))
            )
            flash_grad.setColorAt(1.0, QColor(0, 180, 255, 0))
            painter.setBrush(flash_grad)
            painter.drawRect(0, 0, width, height)

        # 2. Бегущее кольцо световой волны через всё окно
        ring_alpha = int(175 * (1.0 - t) ** 1.4)
        if ring_alpha > 2:
            ring_w = SHOCKWAVE_RING_WIDTH * (0.7 + 0.6 * ease)
            outer_r = radius + ring_w * 0.5
            inner_stop = max(0.0, min(0.92, (radius - ring_w * 0.5) / max(1.0, outer_r)))
            peak_stop = max(inner_stop + 0.02, min(0.97, radius / max(1.0, outer_r)))

            wave_grad = QRadialGradient(self.origin, outer_r)
            wave_grad.setColorAt(0.0, QColor(0, 229, 255, 0))
            wave_grad.setColorAt(inner_stop, QColor(0, 229, 255, 0))
            wave_grad.setColorAt(peak_stop, QColor(165, 248, 255, ring_alpha))
            wave_grad.setColorAt(1.0, QColor(107, 111, 255, 0))
            painter.setBrush(wave_grad)
            painter.drawEllipse(self.origin, outer_r, outer_r)

        painter.restore()
