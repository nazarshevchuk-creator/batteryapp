"""Кольцевой индикатор заряда Volt с жидкостью внутри, искрами по дуге, count-up и эффектами."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from .core import Notifier
from .ui_effects import draw_lightning_bolt, draw_warning_badge
from .ui_liquid import LiquidWaveEffect
from .ui_sparks import ArcSparksEffect
from .ui_theme import (
    ACCENT_COLOR,
    ACCENT_END_COLOR,
    CHARGE_BREATHE_SPEED,
    CHARGE_SHIMMER_SPEED,
    FULL_FLASH_DURATION,
    LOW_COLOR,
    LOW_END_COLOR,
    LOW_PULSE_SPEED,
    OFF_COLOR,
    OK_COLOR,
    OK_END_COLOR,
    RING_LERP_SPEED,
    RING_SIZE_CARD,
    TRACK_COLOR,
    WARN_COLOR,
    WARN_END_COLOR,
    lerp_color,
)


def gauge_color(level: int | None, charging: bool, online: bool) -> QColor:
    """Основной цвет дуги по уровню заряда и порогу уведомлений."""
    if charging:
        return ACCENT_COLOR
    if not online:
        return OFF_COLOR
    threshold = Notifier.THRESHOLD
    if level is not None and level <= threshold:
        return LOW_COLOR
    if level is not None and level <= max(50, threshold + 15):
        return WARN_COLOR
    return OK_COLOR


def gauge_gradient_colors(
    level: float | int | None, charging: bool, online: bool
) -> tuple[QColor, QColor]:
    """Возвращает (start_color, end_color) градиентной дуги по уровню заряда."""
    if not online and not charging:
        return OFF_COLOR, QColor("#b0b7c6")
    if charging:
        if level is not None and level >= 100:
            return OK_COLOR, OK_END_COLOR
        return ACCENT_COLOR, OK_END_COLOR
    if level is None:
        return OFF_COLOR, OFF_COLOR
    threshold = Notifier.THRESHOLD
    if level < 20 or level <= threshold:
        return LOW_COLOR, LOW_END_COLOR
    if level <= 50:
        return WARN_COLOR, WARN_END_COLOR
    return OK_COLOR, OK_END_COLOR


class RingGauge(QWidget):
    """Большое кольцо заряда с колышущейся жидкостью внутри, искрами и молнией."""

    def __init__(self, size: int = RING_SIZE_CARD, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        self._level: int | None = None
        self._display_level: float = 0.0
        self._has_display: bool = False
        self._charging: bool = False
        self._online: bool = False

        self._phase: float = 0.0
        self._shimmer_deg: float = 0.0
        self._full_flash: float = 0.0  # 1.0 -> 0.0 при достижении 100%

        self.liquid = LiquidWaveEffect()
        self.sparks = ArcSparksEffect()

    def set_value(self, level: int | None, charging: bool, online: bool) -> None:
        prev_level = self._level
        prev_charging = self._charging

        if level == 100 and (
            (prev_level is not None and prev_level < 100)
            or (charging and not prev_charging)
        ):
            self._full_flash = 1.0

        self._level = level
        self._charging = charging
        self._online = online

        if level is not None and not self._has_display:
            self._display_level = 0.0
            self._has_display = True
        elif level is None:
            self._has_display = False
            self._display_level = 0.0

        self.update()

    def is_low_alert(self) -> bool:
        if self._charging or not self._online or self._level is None:
            return False
        return self._level <= Notifier.THRESHOLD or self._level < 20

    def needs_animation(self) -> bool:
        # Жидкость плавно колышется всегда, когда есть уровень или идёт зарядка
        if self._level is not None or self._charging or self._full_flash > 0.01:
            return True
        return False

    def step_animation(self, dt: float) -> bool:
        dt = max(0.0, min(0.1, dt))
        dirty = False
        self._phase += dt

        if self._level is not None:
            diff = float(self._level) - self._display_level
            if abs(diff) > 0.08:
                self._display_level += diff * min(1.0, dt * RING_LERP_SPEED)
            else:
                self._display_level = float(self._level)
            self.liquid.step(dt, charging=self._charging)
            dirty = True
        elif self._charging:
            self.liquid.step(dt, charging=True)
            dirty = True

        if self._charging:
            self._shimmer_deg = (self._shimmer_deg + dt * CHARGE_SHIMMER_SPEED) % 360.0
            span_deg = (
                360.0 * (max(0.0, min(100.0, self._display_level)) / 100.0)
                if self._level is not None
                else 360.0
            )
            self.sparks.step(dt, span_deg)
            dirty = True

        if self.is_low_alert():
            dirty = True

        if self._full_flash > 0.0:
            self._full_flash = max(0.0, self._full_flash - dt / FULL_FLASH_DURATION)
            dirty = True

        if dirty:
            self.update()
        return dirty

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        side = float(min(self.width(), self.height()))
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        center = QPointF(cx, cy)

        margin = max(12.0, side * 0.10)
        rect = QRectF(
            cx - side / 2.0 + margin,
            cy - side / 2.0 + margin,
            side - margin * 2.0,
            side - margin * 2.0,
        )
        radius = rect.width() / 2.0
        stroke = max(8.0, side * 0.078)

        low_alert = self.is_low_alert()
        low_pulse = 0.5 + 0.5 * math.sin(self._phase * LOW_PULSE_SPEED) if low_alert else 0.0
        charge_pulse = (
            0.5 + 0.5 * math.sin(self._phase * CHARGE_BREATHE_SPEED)
            if self._charging
            else 0.0
        )

        shown_pct = (
            max(0.0, min(100.0, self._display_level))
            if self._level is not None
            else (65.0 if self._charging else 0.0)
        )
        c_start, c_end = gauge_gradient_colors(
            shown_pct if self._level is not None else None,
            self._charging,
            self._online,
        )
        if low_alert:
            c_start = lerp_color(LOW_COLOR, QColor("#ff757b"), low_pulse * 0.65)
            c_end = lerp_color(LOW_END_COLOR, QColor("#ffb3b6"), low_pulse * 0.65)

        # 1. Внутренняя стеклянная сфера и волна жидкости
        inner_r = radius - stroke * 0.72
        inner_grad = QRadialGradient(center, inner_r)
        if self._charging:
            inner_grad.setColorAt(0.0, QColor(20, 48, 82, int(90 + 30 * charge_pulse)))
            inner_grad.setColorAt(1.0, QColor(10, 16, 30, 155))
        elif low_alert:
            inner_grad.setColorAt(0.0, QColor(90, 18, 28, int(80 + 45 * low_pulse)))
            inner_grad.setColorAt(1.0, QColor(22, 10, 16, 155))
        else:
            inner_grad.setColorAt(0.0, QColor(24, 30, 50, 95))
            inner_grad.setColorAt(1.0, QColor(10, 14, 24, 150))
        painter.setPen(Qt.NoPen)
        painter.setBrush(inner_grad)
        painter.drawEllipse(center, inner_r, inner_r)

        # Колышущаяся жидкость внутри сферы (две волны с разной фазой)
        if self._level is not None or self._charging:
            self.liquid.paint(
                painter,
                center,
                inner_r - 1.5,
                shown_pct,
                c_start,
                c_end,
                self._charging,
            )

        # Стеклянный блик поверх сферы жидкости
        glass_cap = QRadialGradient(
            QPointF(cx - inner_r * 0.28, cy - inner_r * 0.32),
            inner_r * 0.95,
        )
        glass_cap.setColorAt(0.0, QColor(255, 255, 255, 28))
        glass_cap.setColorAt(0.5, QColor(255, 255, 255, 6))
        glass_cap.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(glass_cap)
        painter.drawEllipse(center, inner_r, inner_r)

        # 2. Фоновый трек кольца
        track_pen = QPen(TRACK_COLOR, stroke, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(track_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(rect, 0, 360 * 16)

        # 3. Основная градиентная дуга заряда + бегущий блик + искры
        if self._level is not None or self._charging:
            span_deg = 360.0 * (shown_pct / 100.0) if self._level is not None else 360.0
            span_16 = -int(span_deg * 16)

            glow_alpha = 68
            if self._charging:
                glow_alpha = int(78 + 60 * charge_pulse)
            elif low_alert:
                glow_alpha = int(70 + 80 * low_pulse)
            glow_color = QColor(c_end.red(), c_end.green(), c_end.blue(), glow_alpha)
            painter.setPen(QPen(glow_color, stroke * 1.65, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(rect, 90 * 16, span_16)

            conical = QConicalGradient(center, 90.0)
            conical.setColorAt(0.0, c_start)
            conical.setColorAt(0.5, c_end)
            conical.setColorAt(1.0, c_start)

            arc_width = stroke * (1.0 + 0.08 * low_pulse)
            arc_pen = QPen(conical, arc_width, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(rect, 90 * 16, span_16)

            if self._charging and span_deg > 12.0:
                travel = self._shimmer_deg % max(25.0, span_deg)
                highlight_span = min(40.0, span_deg * 0.45)
                start_angle = 90.0 - travel
                shimmer_pen = QPen(
                    QColor(235, 252, 255, int(190 + 55 * charge_pulse)),
                    stroke * 0.85,
                    Qt.SolidLine,
                    Qt.RoundCap,
                )
                painter.setPen(shimmer_pen)
                painter.drawArc(
                    rect,
                    int(start_angle * 16),
                    -int(highlight_span * 16),
                )

                # Бегущие по дуге искры при зарядке
                self.sparks.paint(painter, center, radius, span_deg, stroke)

        # 4. Короткая вспышка при достижении 100%
        if self._full_flash > 0.01:
            flash_r = radius + stroke * (1.0 + (1.0 - self._full_flash) * 1.4)
            flash_grad = QRadialGradient(center, flash_r)
            a = int(195 * self._full_flash)
            flash_grad.setColorAt(0.0, QColor(180, 255, 230, a))
            flash_grad.setColorAt(0.6, QColor(47, 194, 125, int(a * 0.6)))
            flash_grad.setColorAt(1.0, QColor(0, 229, 255, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(flash_grad)
            painter.drawEllipse(center, flash_r, flash_r)

        # 5. Центральный контент: count-up число %, пульсирующая молния или галочка 100%
        is_full_charged = (
            self._level is not None
            and round(self._display_level) >= 100
            and (self._charging or self._full_flash > 0.05)
        )

        if self._charging and self._level is None:
            bolt_scale = (side / 108.0) * (1.08 + 0.16 * charge_pulse)
            bolt_color = QColor(200, 245, 255, int(220 + 35 * charge_pulse))
            draw_lightning_bolt(
                painter,
                center,
                bolt_scale,
                bolt_color,
                glow_alpha=int(140 + 75 * charge_pulse),
            )
        elif self._level is None:
            font = QFont(self.font())
            font.setBold(True)
            font.setPointSize(int(side * 0.16))
            painter.setFont(font)
            painter.setPen(QColor("#8c96b2"))
            painter.drawText(self.rect(), Qt.AlignCenter, "—")
        else:
            pct_int = int(round(shown_pct))
            text = f"{pct_int}%"
            font = QFont(self.font())
            font.setBold(True)
            base_pt = int(side * (0.145 if len(text) >= 4 else 0.165))
            font.setPointSize(max(14, base_pt))
            painter.setFont(font)

            text_offset_y = -side * 0.075 if (self._charging or is_full_charged) else 0.0
            text_rect = QRectF(
                0.0,
                text_offset_y,
                float(self.width()),
                float(self.height()),
            )
            # Лёгкая тёмная подложка под цифрами для идеальной читаемости поверх волны
            shadow_rect = text_rect.translated(0.0, 1.5)
            painter.setPen(QColor(0, 0, 0, 130))
            painter.drawText(shadow_rect, Qt.AlignCenter, text)

            painter.setPen(QColor("#ffffff"))
            painter.drawText(text_rect, Qt.AlignCenter, text)

            if is_full_charged:
                self._draw_checkmark(
                    painter,
                    QPointF(cx, cy + side * 0.16),
                    side * 0.085,
                    QColor(82, 247, 172),
                )
            elif self._charging:
                bolt_scale = (side / 124.0) * (0.64 + 0.13 * charge_pulse)
                bolt_color = QColor(150, 242, 255, int(215 + 40 * charge_pulse))
                draw_lightning_bolt(
                    painter,
                    QPointF(cx, cy + side * 0.165),
                    bolt_scale,
                    bolt_color,
                    glow_alpha=int(115 + 70 * charge_pulse),
                )

        # 6. Значок предупреждения при низком заряде
        if low_alert:
            badge_center = QPointF(
                cx + radius * 0.72,
                cy - radius * 0.72,
            )
            draw_warning_badge(
                painter,
                badge_center,
                max(9.0, side * 0.080),
                low_pulse,
            )

    @staticmethod
    def _draw_checkmark(
        painter: QPainter,
        center: QPointF,
        size: float,
        color: QColor,
    ) -> None:
        painter.save()
        glow = QRadialGradient(center, size * 1.9)
        glow.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), 130))
        glow.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(center, size * 1.9, size * 1.9)

        path = QPainterPath()
        path.moveTo(center.x() - size * 0.65, center.y() + size * 0.02)
        path.lineTo(center.x() - size * 0.14, center.y() + size * 0.52)
        path.lineTo(center.x() + size * 0.72, center.y() - size * 0.45)
        painter.setPen(
            QPen(color, max(2.2, size * 0.30), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        )
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
        painter.restore()
