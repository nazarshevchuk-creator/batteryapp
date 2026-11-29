"""3D-наклон карточки за курсором (perspective tilt) и световой блик, следующий за мышью."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPolygonF,
    QRadialGradient,
    QTransform,
)

from .ui_theme import (
    GLARE_MAX_ALPHA,
    GLARE_RADIUS_FACTOR,
    TILT_LERP_SPEED,
    TILT_MAX_DEG,
    TILT_SHIFT_PX,
)


class CardTiltEffect:
    """Управляет 3D-наклоном карточки за курсором и бликом (glare), следующим за мышью."""

    def __init__(self) -> None:
        self.norm_x: float = 0.0        # текущий сглаженный наклон X (-1..1)
        self.norm_y: float = 0.0        # текущий сглаженный наклон Y (-1..1)
        self.target_x: float = 0.0      # целевой наклон X (-1..1)
        self.target_y: float = 0.0      # целевой наклон Y (-1..1)
        self.cursor_pos: QPointF = QPointF(0.0, 0.0)
        self.active: bool = False

    def set_cursor(self, pos: QPointF, width: int, height: int) -> None:
        w = max(1.0, float(width))
        h = max(1.0, float(height))
        self.cursor_pos = QPointF(pos)
        self.target_x = max(-1.0, min(1.0, (pos.x() / w - 0.5) * 2.0))
        self.target_y = max(-1.0, min(1.0, (pos.y() / h - 0.5) * 2.0))
        self.active = True

    def reset(self) -> None:
        self.target_x = 0.0
        self.target_y = 0.0
        self.active = False

    def needs_animation(self) -> bool:
        return (
            abs(self.target_x - self.norm_x) > 0.005
            or abs(self.target_y - self.norm_y) > 0.005
        )

    def step(self, dt: float) -> bool:
        dt = max(0.0, min(0.1, dt))
        k = min(1.0, dt * TILT_LERP_SPEED)
        dirty = False
        if abs(self.target_x - self.norm_x) > 0.003:
            self.norm_x += (self.target_x - self.norm_x) * k
            dirty = True
        elif self.norm_x != self.target_x:
            self.norm_x = self.target_x
            dirty = True

        if abs(self.target_y - self.norm_y) > 0.003:
            self.norm_y += (self.target_y - self.norm_y) * k
            dirty = True
        elif self.norm_y != self.target_y:
            self.norm_y = self.target_y
            dirty = True
        return dirty

    @property
    def pitch_deg(self) -> float:
        return -self.norm_y * TILT_MAX_DEG

    @property
    def yaw_deg(self) -> float:
        return self.norm_x * TILT_MAX_DEG

    def build_transform(self, rect: QRectF) -> QTransform:
        """Создаёт 3D-перспективную матрицу QTransform для карточки."""
        if abs(self.norm_x) < 0.004 and abs(self.norm_y) < 0.004:
            return QTransform()

        l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
        src = QPolygonF([
            QPointF(l, t),
            QPointF(r, t),
            QPointF(r, b),
            QPointF(l, b),
        ])

        sx = self.norm_x * TILT_SHIFT_PX
        sy = self.norm_y * TILT_SHIFT_PX

        # Перспективная трапеция: сторона под курсором слегка приближается/приподнимается
        dst = QPolygonF([
            QPointF(l - sy * 0.65 + sx * 0.35, t - sx * 0.55 + sy * 0.35),
            QPointF(r + sy * 0.65 + sx * 0.35, t + sx * 0.55 + sy * 0.35),
            QPointF(r - sy * 0.65 + sx * 0.35, b - sx * 0.55 + sy * 0.35),
            QPointF(l + sy * 0.65 + sx * 0.35, b + sx * 0.55 + sy * 0.35),
        ])
        transform = QTransform()
        if QTransform.quadToQuad(src, dst, transform):
            return transform
        return QTransform()

    def paint_glare(
        self,
        painter: QPainter,
        card_rect: QRectF,
        hover_progress: float,
    ) -> None:
        """Рисует мягкий световой блик (specular glare), следующий за курсором мыши."""
        if hover_progress <= 0.01:
            return

        cx = card_rect.center().x() + self.norm_x * (card_rect.width() * 0.42)
        cy = card_rect.center().y() + self.norm_y * (card_rect.height() * 0.42)
        radius = max(card_rect.width(), card_rect.height()) * GLARE_RADIUS_FACTOR

        alpha = int(GLARE_MAX_ALPHA * max(0.0, min(1.0, hover_progress)))
        if alpha <= 1:
            return

        painter.save()
        painter.setPen(Qt.NoPen)
        grad = QRadialGradient(QPointF(cx, cy), radius)
        grad.setColorAt(0.0, QColor(255, 255, 255, alpha))
        grad.setColorAt(0.35, QColor(185, 225, 255, int(alpha * 0.45)))
        grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(grad)
        painter.drawRect(card_rect)
        painter.restore()
