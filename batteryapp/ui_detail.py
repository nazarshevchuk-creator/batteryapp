"""Панель и диалог истории заряда Volt (график, статистика, последние изменения)."""

from __future__ import annotations

import time

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .ui_card import _repolish, chip_state
from .ui_gauge import RingGauge, gauge_color, gauge_gradient_colors
from .ui_theme import (
    OK_COLOR,
    PANEL_ANIM_MS,
    PERIOD_LABELS,
    PERIODS,
    RING_SIZE_DETAIL,
    STALE_AFTER,
)


def _fmt_ago(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} мин"
    hours = minutes / 60
    if hours < 24:
        return f"{hours:.1f} ч".replace(".0 ч", " ч")
    return f"{minutes // 1440} д"


def _fmt_period(minutes: int) -> str:
    if minutes >= 60 and minutes % 60 == 0:
        return f"{minutes // 60} ч"
    if minutes > 60:
        return f"{minutes / 60:.1f} ч".replace(".0 ч", " ч")
    return f"{minutes} мин"


def last_change_info(samples: list[dict]) -> tuple[float, int, int] | None:
    prev = None
    last = None
    for sample in samples:
        level = sample.get("l")
        if not isinstance(level, int):
            continue
        if prev is not None and level != prev:
            last = (sample["t"], level, level - prev)
        prev = level
    return last


def compute_stats(samples: list[dict], period: int) -> dict | None:
    now = time.time()
    start = now - period
    points = [
        (s["t"], s["l"])
        for s in samples
        if s.get("o") and isinstance(s.get("l"), int) and s["t"] >= start
    ]
    if not points:
        return None
    levels = [level for _, level in points]
    return {
        "count": len(points),
        "first_t": points[0][0],
        "first": points[0][1],
        "last": points[-1][1],
        "min": min(levels),
        "max": max(levels),
        "avg": sum(levels) / len(levels),
    }


class HistoryChart(QWidget):
    """Градиентный график истории заряда с подсветкой точек."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._samples: list[dict] = []
        self._period = 1800
        self._color = OK_COLOR
        self._end_color = QColor("#00e5ff")

    def set_data(
        self,
        samples: list[dict],
        period: int,
        color: QColor,
        end_color: QColor | None = None,
    ) -> None:
        self._samples = samples
        self._period = period
        self._color = color
        self._end_color = end_color or color
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # Полупрозрачная стеклянная подложка области графика
        panel_rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        painter.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
        painter.setBrush(QColor(14, 18, 30, 120))
        painter.drawRoundedRect(panel_rect, 16.0, 16.0)

        painter.setFont(QFont(self.font().family(), 9))
        left, right, top, bottom = 42.0, 16.0, 16.0, 30.0
        plot_w = max(1.0, self.width() - left - right)
        plot_h = max(1.0, self.height() - top - bottom)
        grid = QColor(255, 255, 255, 22)
        label = QColor(200, 212, 242, 130)

        for pct in (0, 25, 50, 75, 100):
            y = top + plot_h * (1.0 - pct / 100.0)
            painter.setPen(QPen(grid, 1, Qt.DashLine))
            painter.drawLine(int(left), int(y), int(left + plot_w), int(y))
            painter.setPen(label)
            painter.drawText(
                QRectF(2, y - 8, left - 10, 16),
                Qt.AlignRight | Qt.AlignVCenter,
                str(pct),
            )

        minutes = max(1, self._period // 60)
        x_labels = (
            (0.0, f"-{_fmt_period(minutes)}", Qt.AlignLeft),
            (0.5, f"-{_fmt_period(minutes // 2)}", Qt.AlignHCenter),
            (1.0, "сейчас", Qt.AlignRight),
        )
        for frac, text, align in x_labels:
            x = left + plot_w * frac
            if frac <= 0.0:
                rect = QRectF(left, top + plot_h + 6, 110, 18)
            elif frac >= 1.0:
                rect = QRectF(left + plot_w - 110, top + plot_h + 6, 110, 18)
            else:
                rect = QRectF(x - 55, top + plot_h + 6, 110, 18)
            painter.setPen(label)
            painter.drawText(rect, align | Qt.AlignVCenter, text)

        now = time.time()
        start = now - self._period
        points = [
            (s["t"], s["l"])
            for s in self._samples
            if s.get("o") and isinstance(s.get("l"), int) and s["t"] >= start
        ]
        if len(points) < 2:
            painter.setPen(QColor(210, 220, 248, 135))
            painter.drawText(self.rect(), Qt.AlignCenter, "данных пока мало")
            return

        def xy(t: float, level: int) -> tuple[float, float]:
            x = left + plot_w * max(0.0, min(1.0, (t - start) / self._period))
            y = top + plot_h * (1.0 - max(0, min(100, level)) / 100.0)
            return x, y

        path = QPainterPath()
        x0, y0 = xy(*points[0])
        path.moveTo(x0, y0)
        for t, level in points[1:]:
            x, y = xy(t, level)
            path.lineTo(x, y)

        fill = QPainterPath(path)
        x_last, y_last = xy(*points[-1])
        fill.lineTo(x_last, top + plot_h)
        fill.lineTo(x0, top + plot_h)
        fill.closeSubpath()

        fill_grad = QLinearGradient(0.0, top, 0.0, top + plot_h)
        fill_grad.setColorAt(
            0.0,
            QColor(self._end_color.red(), self._end_color.green(), self._end_color.blue(), 85),
        )
        fill_grad.setColorAt(
            1.0,
            QColor(self._color.red(), self._color.green(), self._color.blue(), 6),
        )
        painter.fillPath(fill, fill_grad)

        line_grad = QLinearGradient(left, 0.0, left + plot_w, 0.0)
        line_grad.setColorAt(0.0, self._color)
        line_grad.setColorAt(1.0, self._end_color)

        # Мягкое свечение линии графика
        glow_pen = QPen(
            QColor(self._end_color.red(), self._end_color.green(), self._end_color.blue(), 75),
            6.0,
            Qt.SolidLine,
            Qt.RoundCap,
            Qt.RoundJoin,
        )
        painter.setPen(glow_pen)
        painter.drawPath(path)

        painter.setPen(QPen(line_grad, 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)

        # Светящаяся точка последнего значения
        painter.setPen(Qt.NoPen)
        painter.setBrush(
            QColor(self._end_color.red(), self._end_color.green(), self._end_color.blue(), 95)
        )
        painter.drawEllipse(QPointF(x_last, y_last), 7.5, 7.5)
        painter.setBrush(QColor(255, 255, 255, 245))
        painter.drawEllipse(QPointF(x_last, y_last), 3.6, 3.6)


class DetailPanel(QFrame):
    """Встроенная стеклянная панель истории заряда с плавным появлением."""

    closed = Signal()

    def __init__(
        self,
        key: str = "",
        history=None,
        parent: QWidget | None = None,
        show_back_button: bool = True,
    ):
        super().__init__(parent)
        self.key = key
        self.history = history
        self._period = PERIODS[0]
        self._last_state: dict = {}
        self.setObjectName("glassPanel")

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity_effect)
        self._fade_anim = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_anim.setDuration(PANEL_ANIM_MS)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(12)
        if show_back_button:
            self.back_button = QPushButton("←  К устройствам")
            self.back_button.setObjectName("backButton")
            self.back_button.setCursor(Qt.PointingHandCursor)
            self.back_button.clicked.connect(self.closed.emit)
            header.addWidget(self.back_button, 0, Qt.AlignVCenter)
        else:
            self.back_button = None

        self.kind = QLabel("Устройство")
        self.kind.setObjectName("kind")
        self.model = QLabel("")
        self.model.setObjectName("model")
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_box.addWidget(self.kind)
        title_box.addWidget(self.model)
        header.addLayout(title_box, 1)

        self.chip = QLabel("")
        self.chip.setObjectName("chip")
        self.chip.setProperty("state", "muted")
        header.addWidget(self.chip, 0, Qt.AlignVCenter)
        root.addLayout(header)

        hero = QHBoxLayout()
        hero.setSpacing(20)
        self.gauge = RingGauge(RING_SIZE_DETAIL, self)
        hero.addWidget(self.gauge, 0, Qt.AlignVCenter)

        stats = QVBoxLayout()
        stats.setSpacing(10)
        grid = QHBoxLayout()
        grid.setSpacing(10)
        tile1, self.stat_since_value, self.stat_since_label = self._tile(
            "—", "начало периода"
        )
        tile2, self.stat_delta_value, _ = self._tile("—", "изменение")
        tile3, self.stat_range_value, _ = self._tile("—", "минимум–максимум")
        tile4, self.stat_avg_value, _ = self._tile("—", "среднее")
        grid.addWidget(tile1)
        grid.addWidget(tile2)
        stats.addLayout(grid)
        grid2 = QHBoxLayout()
        grid2.setSpacing(10)
        grid2.addWidget(tile3)
        grid2.addWidget(tile4)
        stats.addLayout(grid2)
        hero.addLayout(stats, 1)
        root.addLayout(hero)

        period_row = QHBoxLayout()
        self.updated = QLabel("")
        self.updated.setObjectName("detailText")
        period_row.addWidget(self.updated, 1)

        period_label = QLabel("Период")
        period_label.setObjectName("detailText")
        period_row.addWidget(period_label)
        self.period_combo = QComboBox()
        self.period_combo.addItems(PERIOD_LABELS)
        self.period_combo.currentIndexChanged.connect(self._on_period_changed)
        period_row.addWidget(self.period_combo)
        root.addLayout(period_row)

        self.chart = HistoryChart(self)
        root.addWidget(self.chart)

        self.stale_note = QLabel("")
        self.stale_note.setObjectName("staleNote")
        self.stale_note.setWordWrap(True)
        self.stale_note.setVisible(False)
        root.addWidget(self.stale_note)

        changes_title = QLabel("ПОСЛЕДНИЕ ИЗМЕНЕНИЯ")
        changes_title.setObjectName("kind")
        root.addWidget(changes_title)

        self.changes_scroll = QScrollArea()
        self.changes_scroll.setWidgetResizable(True)
        self.changes_scroll.setFrameShape(QFrame.NoFrame)
        self.changes_scroll.setMinimumHeight(110)
        self.changes_scroll.setMaximumHeight(160)
        self.changes_body = QWidget()
        self.changes_body.setObjectName("content")
        self.changes_layout = QVBoxLayout(self.changes_body)
        self.changes_layout.setContentsMargins(0, 0, 0, 0)
        self.changes_layout.setSpacing(5)
        self.changes_scroll.setWidget(self.changes_body)
        root.addWidget(self.changes_scroll)

    @staticmethod
    def _tile(value: str, caption: str):
        frame = QFrame()
        frame.setObjectName("tile")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(2)
        value_label = QLabel(value)
        value_label.setObjectName("tileValue")
        caption_label = QLabel(caption)
        caption_label.setObjectName("tileCaption")
        layout.addWidget(value_label)
        layout.addWidget(caption_label)
        return frame, value_label, caption_label

    def animate_in(self) -> None:
        self._fade_anim.stop()
        self._opacity_effect.setOpacity(0.0)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()

    def step_animation(self, dt: float) -> bool:
        return self.gauge.step_animation(dt)

    def needs_animation(self) -> bool:
        return self.gauge.needs_animation()

    def set_device_key(self, key: str) -> None:
        self.key = key

    def update_state(self, state: dict, history) -> None:
        self._last_state = state
        self.history = history

        level = state.get("level")
        charging = bool(state.get("charging"))
        online = bool(state.get("online"))
        kind = state.get("name") or "Устройство"
        model = state.get("model") or kind
        status = state.get("status") or ""

        self.kind.setText(kind.upper())
        self.model.setText(model)
        self.gauge.set_value(level, charging, online)

        text, chip_class = chip_state(state)
        self.chip.setText(text)
        self.chip.setProperty("state", chip_class)
        _repolish(self.chip)

        updated_at = state.get("updated") or time.time()
        text = "обновлено " + time.strftime(
            "%H:%M:%S", time.localtime(updated_at)
        )
        if status:
            text += " · " + status
        self.updated.setText(text)
        self._refresh()

    def _on_period_changed(self, index: int) -> None:
        if 0 <= index < len(PERIODS):
            self._period = PERIODS[index]
            self._refresh()

    def _refresh(self) -> None:
        if not self.history:
            return
        samples = self.history.samples(self.key)
        stats = compute_stats(samples, self._period)
        now = time.time()

        lvl = self._last_state.get("level")
        chg = bool(self._last_state.get("charging"))
        onl = bool(self._last_state.get("online"))
        c_start, c_end = gauge_gradient_colors(lvl, chg, onl)
        self.chart.set_data(samples, self._period, c_start, c_end)
        self._refresh_staleness(samples, now)

        if stats is None:
            self.stat_since_value.setText("—")
            self.stat_since_label.setText("начало периода")
            self.stat_delta_value.setText("—")
            self.stat_range_value.setText("—")
            self.stat_avg_value.setText("—")
            self.stat_delta_value.setStyleSheet("")
        else:
            delta = stats["last"] - stats["first"]
            ago = max(0, int(round((now - stats["first_t"]) / 60.0)))
            self.stat_since_value.setText(f"{stats['first']}%")
            self.stat_since_label.setText(
                "начало периода" if ago < 1 else f"{_fmt_ago(ago)} назад"
            )
            self.stat_delta_value.setText(f"{delta:+d}%" if delta else "0%")
            if delta > 0:
                self.stat_delta_value.setStyleSheet("color: #46e89a;")
            elif delta < 0:
                self.stat_delta_value.setStyleSheet("color: #ff6b72;")
            else:
                self.stat_delta_value.setStyleSheet("")
            self.stat_range_value.setText(f"{stats['min']}–{stats['max']}%")
            self.stat_avg_value.setText(f"{stats['avg']:.0f}%")

        self._refresh_changes(samples)

    def _refresh_staleness(self, samples: list[dict], now: float) -> None:
        last = last_change_info(samples)
        stale_age = 0.0
        if last is None:
            first_t = next(
                (s["t"] for s in samples if isinstance(s.get("l"), int)), None
            )
            if first_t is None:
                self.updated.setToolTip("изменений заряда пока не было")
                self.stale_note.setVisible(False)
                return
            stale_age = max(0.0, now - first_t)
            self.updated.setToolTip(
                "заряд не менялся с начала наблюдения"
                if stale_age < 120
                else f"заряд не менялся {_fmt_ago(int(stale_age / 60))}"
            )
        else:
            changed_at, _level, delta = last
            ago = max(0, int(round((now - changed_at) / 60.0)))
            self.updated.setToolTip(
                "последнее изменение: "
                + time.strftime("%H:%M", time.localtime(changed_at))
                + (" · только что" if ago < 1 else f" · {_fmt_ago(ago)} назад")
                + f" ({delta:+d}%)"
            )
            stale_age = max(0.0, now - changed_at)

        state = self._last_state
        stale = (
            stale_age >= STALE_AFTER
            and state.get("level") is not None
            and bool(state.get("online"))
            and not bool(state.get("charging"))
        )
        if stale:
            self.stale_note.setText(
                f"Заряд не менялся {_fmt_ago(int(stale_age / 60))}. "
                "Устройство может отдавать устаревшее значение — "
                "выключи и включи его, чтобы обновить."
            )
        self.stale_note.setVisible(stale)

    def _refresh_changes(self, samples: list[dict]) -> None:
        while self.changes_layout.count():
            item = self.changes_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        changes: list[tuple[int, int]] = []
        prev = None
        for sample in samples:
            level = sample.get("l")
            if not isinstance(level, int):
                continue
            if prev is None or level != prev:
                changes.append((sample["t"], level))
                prev = level

        if len(changes) <= 1:
            empty = QLabel("Изменений пока не было")
            empty.setObjectName("detailText")
            self.changes_layout.addWidget(empty)
            self.changes_layout.addStretch(1)
            return

        rows = []
        for i in range(1, len(changes)):
            t, level = changes[i]
            rows.append((t, level, level - changes[i - 1][1]))

        for t, level, delta in rows[-6:][::-1]:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 2, 0, 2)
            row_layout.setSpacing(12)
            time_label = QLabel(time.strftime("%H:%M", time.localtime(t)))
            time_label.setObjectName("detailText")
            time_label.setFixedWidth(52)
            row_layout.addWidget(time_label)
            level_label = QLabel(f"{level}%")
            level_label.setStyleSheet("font-weight: 700;")
            row_layout.addWidget(level_label, 1)
            delta_label = QLabel(f"{delta:+d}%")
            if delta > 0:
                delta_label.setStyleSheet("color: #46e89a; font-weight: 700;")
            elif delta < 0:
                delta_label.setStyleSheet("color: #ff6b72; font-weight: 700;")
            row_layout.addWidget(delta_label)
            self.changes_layout.addWidget(row)
        self.changes_layout.addStretch(1)


class DetailDialog(QDialog):
    """Отдельное диалоговое окно истории (для обратной совместимости с тестами)."""

    def __init__(self, key: str, history, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self.history = history
        self.setWindowTitle("Volt")
        self.setMinimumSize(580, 720)
        self.resize(640, 780)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        self.panel = DetailPanel(
            key=key,
            history=history,
            parent=self,
            show_back_button=False,
        )
        root.addWidget(self.panel)

    def update_state(self, state: dict, history) -> None:
        self.history = history
        kind = state.get("name") or "Устройство"
        self.setWindowTitle(f"Volt — {kind}")
        self.panel.set_device_key(self.key)
        self.panel.update_state(state, history)
