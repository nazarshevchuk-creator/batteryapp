"""Визуальные эффекты Volt: плывущие градиентные пятна фона и частицы зарядки."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from .ui_theme import (
    BG_BASE_ALERT,
    BG_BASE_CHARGING,
    BG_BASE_NORMAL,
    BLOB_ALERT_1,
    BLOB_ALERT_2,
    BLOB_ALERT_3,
    BLOB_CHARGING_1,
    BLOB_CHARGING_2,
    BLOB_CHARGING_3,
    BLOB_NORMAL_1,
    BLOB_NORMAL_2,
    BLOB_NORMAL_3,
    BLOB_SPEED_1,
    BLOB_SPEED_2,
    BLOB_SPEED_3,
    PARTICLE_COUNT,
    lerp_color,
)


@dataclass
class RisingParticle:
    """Светящаяся частица, плавно поднимающаяся вверх во время зарядки."""

    x: float          # относительная координата X (0.06 .. 0.94)
    y: float          # относительная координата Y (0.05 .. 0.98, уменьшается вверх)
    speed: float      # доля высоты в секунду
    radius: float     # радиус ядра в пикселях
    phase: float      # фаза горизонтального покачивания
    hue_mix: float    # 0..1 смесь индиго и циана


class ParticleField:
    """Генератор и рендерер светящихся частиц для заряжающейся карточки."""

    def __init__(self, count: int = PARTICLE_COUNT, seed: int = 42):
        self._rng = random.Random(seed)
        self.particles: list[RisingParticle] = [
            self._spawn(initial=True) for _ in range(count)
        ]

    def _spawn(self, initial: bool = False) -> RisingParticle:
        return RisingParticle(
            x=self._rng.uniform(0.06, 0.92),
            y=self._rng.uniform(0.08, 0.96) if initial else self._rng.uniform(0.84, 0.98),
            speed=self._rng.uniform(0.18, 0.36),
            radius=self._rng.uniform(1.6, 3.3),
            phase=self._rng.uniform(0.0, math.tau),
            hue_mix=self._rng.uniform(0.0, 1.0),
        )

    def step(self, dt: float) -> None:
        dt = max(0.0, min(0.1, dt))
        for i, p in enumerate(self.particles):
            p.y -= p.speed * dt
            p.phase += dt * 2.2
            if p.y <= 0.06:
                self.particles[i] = self._spawn(initial=False)

    def paint(self, painter: QPainter, rect: QRectF, intensity: float = 1.0) -> None:
        if intensity <= 0.01:
            return
        w, h = rect.width(), rect.height()
        c_indigo = QColor(125, 130, 255)
        c_cyan = QColor(45, 235, 255)

        painter.save()
        painter.setPen(Qt.NoPen)
        for p in self.particles:
            fade_bottom = max(0.0, min(1.0, (0.98 - p.y) / 0.16))
            fade_top = max(0.0, min(1.0, (p.y - 0.06) / 0.24))
            alpha = fade_bottom * fade_top * max(0.0, min(1.0, intensity))
            if alpha <= 0.02:
                continue

            sway = math.sin(p.phase) * 6.0
            px = rect.left() + p.x * w + sway
            py = rect.top() + p.y * h
            base = lerp_color(c_indigo, c_cyan, p.hue_mix)

            glow_r = p.radius * 3.4
            grad = QRadialGradient(QPointF(px, py), glow_r)
            c0 = QColor(220, 248, 255, int(225 * alpha))
            c1 = QColor(base.red(), base.green(), base.blue(), int(130 * alpha))
            c2 = QColor(base.red(), base.green(), base.blue(), 0)
            grad.setColorAt(0.0, c0)
            grad.setColorAt(0.38, c1)
            grad.setColorAt(1.0, c2)
            painter.setBrush(grad)
            painter.drawEllipse(QPointF(px, py), glow_r, glow_r)
        painter.restore()


class AmbientBackground:
    """Анимированный фон окна с медленно плывущими градиентными пятнами.

    Цветовая гамма плавно меняется от состояния устройств:
    - норма: фиолетовый (charging_mix = 0, alert_mix = 0)
    - зарядка: голубой (charging_mix = 1)
    - ниже порога: красный (alert_mix = 1)
    """

    def __init__(self) -> None:
        self.phase: float = 0.0
        self.charging_mix: float = 0.0
        self.target_charging_mix: float = 0.0
        self.alert_mix: float = 0.0
        self.target_alert_mix: float = 0.0

    @property
    def mood(self) -> float:
        return self.alert_mix

    @mood.setter
    def mood(self, value: float) -> None:
        self.alert_mix = max(0.0, min(1.0, float(value)))

    @property
    def target_mood(self) -> float:
        return self.target_alert_mix

    @target_mood.setter
    def target_mood(self, value: float) -> None:
        self.target_alert_mix = max(0.0, min(1.0, float(value)))

    def set_state_targets(self, any_charging: bool, any_low: bool) -> None:
        self.target_charging_mix = 1.0 if any_charging else 0.0
        self.target_alert_mix = 1.0 if any_low else 0.0

    def step(self, dt: float, lerp_speed: float = 3.2) -> bool:
        dt = max(0.0, min(0.1, dt))
        self.phase += dt
        k = min(1.0, dt * lerp_speed)

        if abs(self.target_charging_mix - self.charging_mix) > 0.002:
            self.charging_mix += (self.target_charging_mix - self.charging_mix) * k
        else:
            self.charging_mix = self.target_charging_mix

        if abs(self.target_alert_mix - self.alert_mix) > 0.002:
            self.alert_mix += (self.target_alert_mix - self.alert_mix) * k
        else:
            self.alert_mix = self.target_alert_mix
        return True

    def _blend_state_color(
        self,
        normal: QColor,
        charging: QColor,
        alert: QColor,
    ) -> QColor:
        c = lerp_color(normal, charging, self.charging_mix)
        return lerp_color(c, alert, self.alert_mix)

    def paint(self, painter: QPainter, width: int, height: int) -> None:
        w = float(max(1, width))
        h = float(max(1, height))

        # 1. Базовый глубокий фон (норма = фиолетовый, зарядка = голубой, низкий = красный)
        base_top = self._blend_state_color(
            BG_BASE_NORMAL, BG_BASE_CHARGING, BG_BASE_ALERT
        )
        base_bottom = self._blend_state_color(
            QColor("#110d24"), QColor("#081c2c"), QColor("#1e0a12")
        )
        bg_grad = QLinearGradient(0.0, 0.0, w * 0.4, h)
        bg_grad.setColorAt(0.0, base_top)
        bg_grad.setColorAt(1.0, base_bottom)
        painter.fillRect(0, 0, width, height, bg_grad)

        # 2. Три медленно плывущих градиентных пятна (Lissajous trajectories)
        t = self.phase
        b1 = self._blend_state_color(BLOB_NORMAL_1, BLOB_CHARGING_1, BLOB_ALERT_1)
        b2 = self._blend_state_color(BLOB_NORMAL_2, BLOB_CHARGING_2, BLOB_ALERT_2)
        b3 = self._blend_state_color(BLOB_NORMAL_3, BLOB_CHARGING_3, BLOB_ALERT_3)

        blobs = (
            (
                w * (0.24 + 0.16 * math.sin(t * BLOB_SPEED_1)),
                h * (0.28 + 0.18 * math.cos(t * BLOB_SPEED_1 * 0.85)),
                max(w, h) * 0.50,
                b1,
            ),
            (
                w * (0.76 + 0.15 * math.cos(t * BLOB_SPEED_2 + 1.4)),
                h * (0.66 + 0.17 * math.sin(t * BLOB_SPEED_2 * 0.9 + 0.8)),
                max(w, h) * 0.46,
                b2,
            ),
            (
                w * (0.52 + 0.20 * math.sin(t * BLOB_SPEED_3 + 2.7)),
                h * (0.48 + 0.20 * math.cos(t * BLOB_SPEED_3 * 1.1 + 2.1)),
                max(w, h) * 0.44,
                b3,
            ),
        )

        painter.save()
        painter.setPen(Qt.NoPen)
        for cx, cy, radius, color in blobs:
            grad = QRadialGradient(QPointF(cx, cy), radius)
            edge = QColor(color.red(), color.green(), color.blue(), 0)
            mid = QColor(color.red(), color.green(), color.blue(), int(color.alpha() * 0.45))
            grad.setColorAt(0.0, color)
            grad.setColorAt(0.55, mid)
            grad.setColorAt(1.0, edge)
            painter.setBrush(grad)
            painter.drawEllipse(QPointF(cx, cy), radius, radius)
        painter.restore()


def draw_lightning_bolt(
    painter: QPainter,
    center: QPointF,
    scale: float,
    color: QColor,
    glow_alpha: int = 120,
) -> None:
    """Рисует векторную иконку молнии с мягким свечением."""
    pts = [
        QPointF(1.5, -13.0),
        QPointF(-7.5, 1.5),
        QPointF(-1.0, 1.5),
        QPointF(-3.0, 13.0),
        QPointF(7.5, -2.0),
        QPointF(0.8, -2.0),
    ]
    path = QPainterPath()
    for idx, pt in enumerate(pts):
        p = QPointF(center.x() + pt.x() * scale, center.y() + pt.y() * scale)
        if idx == 0:
            path.moveTo(p)
        else:
            path.lineTo(p)
    path.closeSubpath()

    painter.save()
    if glow_alpha > 0:
        glow_r = 16.0 * scale
        grad = QRadialGradient(center, glow_r)
        grad.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), glow_alpha))
        grad.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(center, glow_r, glow_r)

    painter.setPen(QPen(QColor(255, 255, 255, min(255, color.alpha())), max(1.0, 0.9 * scale)))
    painter.setBrush(color)
    painter.drawPath(path)
    painter.restore()


def draw_warning_badge(
    painter: QPainter,
    center: QPointF,
    radius: float,
    pulse: float,
) -> None:
    """Рисует пульсирующий треугольный значок предупреждения при низком заряде."""
    painter.save()
    alpha = int(170 + 80 * pulse)
    glow_r = radius * (1.7 + 0.35 * pulse)
    glow = QRadialGradient(center, glow_r)
    glow.setColorAt(0.0, QColor(255, 48, 64, int(115 * (0.6 + 0.4 * pulse))))
    glow.setColorAt(1.0, QColor(255, 48, 64, 0))
    painter.setPen(Qt.NoPen)
    painter.setBrush(glow)
    painter.drawEllipse(center, glow_r, glow_r)

    tri = QPainterPath()
    tri.moveTo(center.x(), center.y() - radius * 0.92)
    tri.lineTo(center.x() + radius * 0.92, center.y() + radius * 0.78)
    tri.lineTo(center.x() - radius * 0.92, center.y() + radius * 0.78)
    tri.closeSubpath()

    painter.setPen(QPen(QColor(255, 190, 190, alpha), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor(224, 28, 36, min(255, alpha)))
    painter.drawPath(tri)

    pen = QPen(QColor(255, 255, 255, min(255, alpha + 25)), max(1.6, radius * 0.22), Qt.SolidLine, Qt.RoundCap)
    painter.setPen(pen)
    painter.drawLine(
        QPointF(center.x(), center.y() - radius * 0.32),
        QPointF(center.x(), center.y() + radius * 0.18),
    )
    painter.drawPoint(QPointF(center.x(), center.y() + radius * 0.48))
    painter.restore()
