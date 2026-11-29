"""Волна жидкости внутри кольца заряда Volt (две синусоиды с разной фазой)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)

from .ui_theme import (
    LIQUID_CHARGE_SPEED_MULT,
    LIQUID_WAVE_AMP_BASE,
    LIQUID_WAVE_AMP_CHARGE,
    LIQUID_WAVE_FREQ_1,
    LIQUID_WAVE_FREQ_2,
    LIQUID_WAVE_SPEED_1,
    LIQUID_WAVE_SPEED_2,
    lerp_color,
)


class LiquidWaveEffect:
    """Анимированная жидкость внутри круглого индикатора заряда.

    - Уровень заполнения равен проценту заряда (0..100%).
    - Поверхность состоит из двух наложенных волн с разной фазой и частотой.
    - При зарядке волны бегут быстрее, выше и подсвечиваются неоновым гребнем.
    """

    def __init__(self) -> None:
        self.phase1: float = 0.0
        self.phase2: float = 1.85

    def step(self, dt: float, charging: bool = False) -> None:
        dt = max(0.0, min(0.1, dt))
        mult = LIQUID_CHARGE_SPEED_MULT if charging else 1.0
        self.phase1 = (self.phase1 + dt * LIQUID_WAVE_SPEED_1 * mult) % math.tau
        self.phase2 = (self.phase2 + dt * LIQUID_WAVE_SPEED_2 * mult) % math.tau

    def _build_wave_path(
        self,
        circle_rect: QRectF,
        fill_ratio: float,
        amp: float,
        phase_primary: float,
        phase_secondary: float,
        freq_primary: float,
        freq_secondary: float,
    ) -> tuple[QPainterPath, QPainterPath]:
        """Строит путь заливки жидкости и путь линии гребня волны."""
        left = circle_rect.left()
        right = circle_rect.right()
        top = circle_rect.top()
        bottom = circle_rect.bottom()
        w = max(1.0, circle_rect.width())
        h = max(1.0, circle_rect.height())

        clamped = max(0.0, min(1.0, fill_ratio))
        base_y = bottom - h * clamped

        # У самого дна и у самой верхушки амплитуда плавно затухает
        edge_damp = math.sin(clamped * math.pi)
        eff_amp = amp * (0.25 + 0.75 * edge_damp)

        steps = 28
        dx = w / steps
        crest = QPainterPath()
        fill = QPainterPath()

        for i in range(steps + 1):
            x = left + i * dx
            norm_x = i / steps
            w1 = math.sin(norm_x * math.tau * freq_primary + phase_primary)
            w2 = math.sin(norm_x * math.tau * freq_secondary + phase_secondary)
            y = base_y + (w1 * 0.62 + w2 * 0.38) * eff_amp
            y = max(top - 4.0, min(bottom + 4.0, y))
            if i == 0:
                crest.moveTo(x, y)
                fill.moveTo(x, y)
            else:
                crest.lineTo(x, y)
                fill.lineTo(x, y)

        fill.lineTo(right, bottom + 6.0)
        fill.lineTo(left, bottom + 6.0)
        fill.closeSubpath()
        return fill, crest

    def paint(
        self,
        painter: QPainter,
        center: QPointF,
        inner_radius: float,
        level_pct: float,
        c_start: QColor,
        c_end: QColor,
        charging: bool,
    ) -> None:
        if inner_radius <= 8.0 or level_pct <= 0.2:
            return

        fill_ratio = max(0.02, min(0.995, level_pct / 100.0))
        circle_rect = QRectF(
            center.x() - inner_radius,
            center.y() - inner_radius,
            inner_radius * 2.0,
            inner_radius * 2.0,
        )

        clip = QPainterPath()
        clip.addEllipse(center, inner_radius, inner_radius)

        amp = LIQUID_WAVE_AMP_CHARGE if charging else LIQUID_WAVE_AMP_BASE

        # Задняя волна (второй слой глубины жидкости)
        back_fill, back_crest = self._build_wave_path(
            circle_rect,
            fill_ratio,
            amp * 0.92,
            self.phase2,
            self.phase1 * 0.8,
            LIQUID_WAVE_FREQ_2,
            LIQUID_WAVE_FREQ_1,
        )
        # Передняя основная волна
        front_fill, front_crest = self._build_wave_path(
            circle_rect,
            fill_ratio,
            amp,
            self.phase1,
            self.phase2,
            LIQUID_WAVE_FREQ_1,
            LIQUID_WAVE_FREQ_2,
        )

        painter.save()
        painter.setClipPath(clip)

        # 1. Задний слой жидкости
        back_grad = QLinearGradient(0.0, circle_rect.top(), 0.0, circle_rect.bottom())
        back_top = QColor(c_end.red(), c_end.green(), c_end.blue(), 76 if charging else 48)
        back_bot = QColor(c_start.red(), c_start.green(), c_start.blue(), 110 if charging else 74)
        back_grad.setColorAt(0.0, back_top)
        back_grad.setColorAt(1.0, back_bot)
        painter.fillPath(back_fill, back_grad)

        if charging:
            painter.setPen(
                QPen(QColor(c_end.red(), c_end.green(), c_end.blue(), 105), 1.4)
            )
            painter.drawPath(back_crest)

        # 2. Передний слой жидкости
        front_grad = QLinearGradient(0.0, circle_rect.top(), 0.0, circle_rect.bottom())
        alpha_top = 128 if charging else 78
        alpha_bot = 172 if charging else 115
        front_top = QColor(c_end.red(), c_end.green(), c_end.blue(), alpha_top)
        front_bot = QColor(c_start.red(), c_start.green(), c_start.blue(), alpha_bot)
        front_grad.setColorAt(0.0, front_top)
        front_grad.setColorAt(1.0, front_bot)
        painter.fillPath(front_fill, front_grad)

        # 3. Светящийся гребень волны (при зарядке ярче и с ореолом)
        crest_col = lerp_color(c_end, QColor(255, 255, 255), 0.55 if charging else 0.30)
        if charging:
            glow_pen = QPen(
                QColor(c_end.red(), c_end.green(), c_end.blue(), 145),
                4.2,
                Qt.SolidLine,
                Qt.RoundCap,
            )
            painter.setPen(glow_pen)
            painter.drawPath(front_crest)

        crest_col.setAlpha(220 if charging else 140)
        painter.setPen(QPen(crest_col, 1.8 if charging else 1.3, Qt.SolidLine, Qt.RoundCap))
        painter.drawPath(front_crest)

        painter.restore()
