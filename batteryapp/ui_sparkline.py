"""Мини-график заряда на карточке (sparkline) и оценка времени до полной зарядки (ETA)."""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from .ui_theme import (
    CHARGE_DEFAULT_RATE_PCT_PER_MIN,
    CHARGE_MIN_RATE_PCT_PER_MIN,
    OK_COLOR,
    OK_END_COLOR,
    SPARKLINE_HEIGHT,
    SPARKLINE_WINDOW_SEC,
)


def estimate_full_charge_minutes(
    level: int | None,
    charging: bool,
    samples: list[dict] | None,
) -> int | None:
    """Оценивает время до 100% заряда в минутах по истории или типичной скорости."""
    if not charging or level is None:
        return None
    if level >= 100:
        return 0

    remaining = max(1, 100 - int(level))
    rate_pct_per_min = CHARGE_DEFAULT_RATE_PCT_PER_MIN

    if samples:
        now = time.time()
        recent = [
            (float(s["t"]), int(s["l"]))
            for s in samples[-90:]
            if isinstance(s, dict)
            and isinstance(s.get("l"), int)
            and 1 <= s["l"] <= 100
            and isinstance(s.get("t"), (int, float))
            and now - float(s["t"]) <= 5400
        ]
        if len(recent) >= 2:
            # Ищем минимальную точку перед текущим подъёмом
            min_idx = len(recent) - 1
            for i in range(len(recent) - 1, 0, -1):
                if recent[i - 1][1] <= recent[i][1]:
                    min_idx = i - 1
                else:
                    break
            t0, l0 = recent[min_idx]
            t1, l1 = recent[-1]
            dt_min = (t1 - t0) / 60.0
            dl = l1 - l0
            if dt_min >= 1.0 and dl >= 1:
                observed = dl / dt_min
                rate_pct_per_min = max(
                    CHARGE_MIN_RATE_PCT_PER_MIN,
                    min(3.5, observed),
                )

    minutes = int(round(remaining / max(CHARGE_MIN_RATE_PCT_PER_MIN, rate_pct_per_min)))
    return max(1, minutes)


def format_charge_eta(
    level: int | None,
    charging: bool,
    samples: list[dict] | None,
) -> str:
    """Форматирует человекочитаемую строку времени до полной зарядки."""
    if not charging:
        return ""
    if level is None:
        return "⚡ Идёт зарядка…"
    if level >= 100:
        return "✓ Полностью заряжено (100%)"
    mins = estimate_full_charge_minutes(level, charging, samples)
    if not mins:
        return "⚡ Зарядка…"
    if mins < 60:
        return f"⚡ До 100%: ~{mins} мин"
    hours = mins // 60
    rem = mins % 60
    if rem == 0:
        return f"⚡ До 100%: ~{hours} ч"
    return f"⚡ До 100%: ~{hours} ч {rem} мин"


class MiniSparkline(QWidget):
    """Компактный градиентный мини-график заряда за последние часы прямо на карточке."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(SPARKLINE_HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._samples: list[dict] = []
        self._c_start: QColor = OK_COLOR
        self._c_end: QColor = OK_END_COLOR
        self._fallback_level: int | None = None

    def set_series(
        self,
        samples: list[dict] | None,
        c_start: QColor,
        c_end: QColor,
        fallback_level: int | None = None,
    ) -> None:
        self._samples = list(samples) if samples else []
        self._c_start = c_start
        self._c_end = c_end
        self._fallback_level = fallback_level
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        if w < 24.0 or h < 14.0:
            return

        # Лёгкая стеклянная капсула под мини-графиком
        box = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        painter.setPen(QPen(QColor(255, 255, 255, 20), 1.0))
        painter.setBrush(QColor(10, 14, 24, 92))
        painter.drawRoundedRect(box, 10.0, 10.0)

        now = time.time()
        cutoff = now - SPARKLINE_WINDOW_SEC
        pts = [
            (float(s["t"]), int(s["l"]))
            for s in self._samples
            if isinstance(s, dict)
            and isinstance(s.get("l"), int)
            and 0 <= s["l"] <= 100
            and isinstance(s.get("t"), (int, float))
            and float(s["t"]) >= cutoff
        ]
        if len(pts) < 2 and self._fallback_level is not None:
            pts = [
                (now - 1800.0, int(self._fallback_level)),
                (now, int(self._fallback_level)),
            ]

        if len(pts) < 2:
            font = QFont(self.font())
            font.setPointSize(8)
            painter.setFont(font)
            painter.setPen(QColor(150, 165, 200, 110))
            painter.drawText(box, Qt.AlignCenter, "история накапливается…")
            return

        pad_l, pad_r, pad_t, pad_b = 8.0, 10.0, 7.0, 7.0
        plot_w = max(1.0, w - pad_l - pad_r)
        plot_h = max(1.0, h - pad_t - pad_b)

        levels = [lvl for _, lvl in pts]
        lo = max(0, min(levels) - 6)
        hi = min(100, max(levels) + 6)
        if hi - lo < 12:
            lo = max(0, lo - 6)
            hi = min(100, hi + 6)
        span_l = max(1.0, float(hi - lo))

        t_min = pts[0][0]
        t_max = max(t_min + 1.0, pts[-1][0])
        span_t = t_max - t_min

        def to_xy(t: float, lvl: int) -> QPointF:
            nx = (t - t_min) / span_t
            ny = (lvl - lo) / span_l
            return QPointF(
                pad_l + nx * plot_w,
                pad_t + (1.0 - max(0.0, min(1.0, ny))) * plot_h,
            )

        path = QPainterPath()
        first_pt = to_xy(*pts[0])
        path.moveTo(first_pt)
        last_pt = first_pt
        for t, lvl in pts[1:]:
            last_pt = to_xy(t, lvl)
            path.lineTo(last_pt)

        fill = QPainterPath(path)
        fill.lineTo(last_pt.x(), pad_t + plot_h)
        fill.lineTo(first_pt.x(), pad_t + plot_h)
        fill.closeSubpath()

        fill_grad = QLinearGradient(0.0, pad_t, 0.0, pad_t + plot_h)
        fill_grad.setColorAt(
            0.0,
            QColor(self._c_end.red(), self._c_end.green(), self._c_end.blue(), 76),
        )
        fill_grad.setColorAt(
            1.0,
            QColor(self._c_start.red(), self._c_start.green(), self._c_start.blue(), 6),
        )
        painter.fillPath(fill, fill_grad)

        line_grad = QLinearGradient(pad_l, 0.0, pad_l + plot_w, 0.0)
        line_grad.setColorAt(0.0, self._c_start)
        line_grad.setColorAt(1.0, self._c_end)
        painter.setPen(QPen(line_grad, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)

        # Светящаяся точка текущего заряда на правом краю мини-графика
        painter.setPen(Qt.NoPen)
        painter.setBrush(
            QColor(self._c_end.red(), self._c_end.green(), self._c_end.blue(), 110)
        )
        painter.drawEllipse(last_pt, 5.2, 5.2)
        painter.setBrush(QColor(255, 255, 255, 235))
        painter.drawEllipse(last_pt, 2.4, 2.4)
