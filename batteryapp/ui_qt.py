"""Кроссплатформенный интерфейс Volt на Qt 6 (PySide6)."""

from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import (
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStyle,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__, autostart, paths
from .core import Notifier, create_monitor, get_notify_threshold, set_notify_threshold
from .logging_util import log
from .resources import icon_path

APP_ID = "ru.mazik23.volt"
APP_NAME = "Volt"

PERIODS = (1800, 3600, 10800)
PERIOD_LABELS = ("30 минут", "1 час", "3 часа")
STALE_AFTER = 6 * 3600

OK_COLOR = QColor("#2fc27d")
WARN_COLOR = QColor("#f5a623")
LOW_COLOR = QColor("#e01c24")
OFF_COLOR = QColor("#8a8a8a")
ACCENT_COLOR = QColor("#6b6fff")
TRACK_COLOR = QColor(255, 255, 255, 30)

KIND_ORDER = {"mouse": 0, "keyboard": 1, "gamepad": 2, "headset": 3, "device": 4}
KIND_SYMBOLS = {
    "mouse": "🖱",
    "keyboard": "⌨",
    "headset": "🎧",
    "gamepad": "🎮",
    "device": "🔋",
}
PLACEHOLDER_STATUSES = {
    "mouse": "донгл мыши не найден",
    "keyboard": "клавиатура не найдена",
}

CSS = """
QWidget {
    font-family: "Inter", "Segoe UI", "Cantarell", sans-serif;
    font-size: 13px;
    color: #f4f6fb;
}
QMainWindow, QDialog, QWidget#content, QScrollArea {
    background-color: #0f111a;
}
QFrame#headerBar {
    background-color: #161926;
    border: 1px solid #24293d;
    border-radius: 18px;
}
QFrame#thresholdPanel {
    background-color: #1c2133;
    border: 1px solid #2d3450;
    border-radius: 14px;
}
QLabel#thresholdCaption {
    color: #9ba5c4;
    font-size: 11px;
    font-weight: 700;
}
QSpinBox#thresholdSpin {
    background-color: #121521;
    border: 1px solid #323a57;
    border-radius: 8px;
    padding: 3px 8px;
    color: #b4c2ff;
    font-size: 13px;
    font-weight: 700;
}
QSpinBox#thresholdSpin:focus {
    border-color: #6b6fff;
}
QSlider#thresholdSlider::groove:horizontal {
    height: 6px;
    background: #272d43;
    border-radius: 3px;
}
QSlider#thresholdSlider::sub-page:horizontal {
    background: #6b6fff;
    border-radius: 3px;
}
QSlider#thresholdSlider::handle:horizontal {
    background: #eef1ff;
    border: 2px solid #6b6fff;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}
QSlider#thresholdSlider::handle:horizontal:hover {
    background: #ffffff;
}
QFrame#card {
    background-color: #171a26;
    border: 1px solid #252b3f;
    border-radius: 20px;
}
QFrame#card:hover {
    background-color: #1c2030;
    border-color: #3b4466;
}
QFrame#card[charging="true"] {
    background-color: #1d203a;
    border: 2px solid #6b6fff;
}
QFrame#card[low="true"] {
    background-color: #261822;
    border: 2px solid #e01c24;
}
QLabel#heroTitle {
    font-size: 26px;
    font-weight: 800;
    color: #ffffff;
}
QLabel#heroSub {
    color: #9ba5c4;
    font-size: 13px;
}
QLabel#kind {
    color: #8f9bb8;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.6px;
}
QLabel#model {
    font-size: 18px;
    font-weight: 800;
    color: #ffffff;
}
QLabel#detailText {
    color: #919bb5;
    font-size: 12px;
}
QLabel#chip {
    font-size: 12px;
    font-weight: 700;
    border-radius: 10px;
    padding: 4px 10px;
}
QLabel#chip[state="online"] {
    background-color: rgba(47, 194, 125, 0.14);
    color: #2fc27d;
}
QLabel#chip[state="offline"] {
    background-color: rgba(245, 166, 35, 0.14);
    color: #f5a623;
}
QLabel#chip[state="charging"] {
    background-color: rgba(107, 111, 255, 0.20);
    color: #9fa2ff;
    font-size: 13px;
    font-weight: 800;
}
QLabel#chip[state="charged"] {
    background-color: rgba(47, 194, 125, 0.20);
    color: #2fc27d;
    font-size: 13px;
    font-weight: 800;
}
QLabel#chip[state="muted"] {
    background-color: rgba(138, 138, 138, 0.12);
    color: #8a8a8a;
}
QLabel#chevron {
    color: #6f7a99;
    font-size: 26px;
}
QToolButton#iconButton {
    background-color: #1c2133;
    border: 1px solid #2a314a;
    border-radius: 10px;
    padding: 6px 10px;
    font-size: 18px;
}
QToolButton#iconButton:hover {
    background-color: #262d47;
    border-color: #3f4a73;
}
QFrame#tile {
    background-color: #171a26;
    border: 1px solid #252b3f;
    border-radius: 14px;
}
QLabel#tileValue {
    font-size: 18px;
    font-weight: 800;
}
QLabel#tileCaption {
    color: #919bb5;
    font-size: 11px;
}
QLabel#staleNote {
    background-color: #1ee0a72a;
    color: #e0a72a;
    border-radius: 12px;
    padding: 9px 12px;
    font-size: 12px;
}
QLabel#hint {
    color: #7d87a3;
    font-size: 12px;
}
QLabel#footerChip {
    background-color: #1e2540;
    border: 1px solid #2f3b69;
    color: #a9bcff;
    border-radius: 10px;
    padding: 4px 12px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#footerText {
    color: #7d87a3;
    font-size: 11px;
}
QComboBox {
    background-color: #171a26;
    border: 1px solid #252b3f;
    border-radius: 8px;
    padding: 4px 10px;
    min-width: 110px;
}
QComboBox QAbstractItemView {
    background-color: #171a26;
    selection-background-color: #2f2f4a;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #2d3450;
    border-radius: 5px;
    min-height: 30px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QMenu {
    background-color: #171a26;
    border: 1px solid #252b3f;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item {
    padding: 7px 22px 7px 14px;
    border-radius: 6px;
}
QMenu::item:selected {
    background-color: #2b3252;
}
QMenu::separator {
    height: 1px;
    background: #252b3f;
    margin: 4px 8px;
}
"""


# ---------------------------------------------------------------------------
# Чистые функции (те же, что были в GTK-версии)
# ---------------------------------------------------------------------------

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


def gauge_color(level: int | None, charging: bool, online: bool) -> QColor:
    if charging:
        return ACCENT_COLOR
    if not online:
        return OFF_COLOR
    threshold = Notifier.THRESHOLD
    if level is not None and level <= threshold:
        return LOW_COLOR
    if level is not None and level <= max(30, threshold + 15):
        return WARN_COLOR
    return OK_COLOR


def chip_state(state: dict) -> tuple[str, str]:
    level = state.get("level")
    charging = bool(state.get("charging"))
    online = bool(state.get("online"))
    status = str(state.get("status") or "").lower()
    if charging:
        return "⚡  На зарядке", "charging"
    if status in ("заряжено", "заряжена", "полностью заряжено", "полностью заряжена"):
        return "✓  Заряжено", "charged"
    if online:
        return "●  в сети", "online"
    if level is not None:
        return "●  не в сети", "offline"
    return "●  нет данных", "muted"


def _visible_states(snapshot: dict) -> list[dict]:
    non_placeholders = [
        state
        for key, state in snapshot.items()
        if key not in PLACEHOLDER_STATUSES
    ]
    represented_kinds = {
        state.get("kind")
        for state in non_placeholders
        if state.get("kind") in PLACEHOLDER_STATUSES
    }
    if any(state.get("kind") == "device" for state in non_placeholders):
        for kind in PLACEHOLDER_STATUSES:
            placeholder = snapshot.get(kind)
            if (
                placeholder
                and not placeholder.get("online")
                and placeholder.get("model") is None
            ):
                represented_kinds.add(kind)
    return [
        state
        for key, state in snapshot.items()
        if not (
            key in PLACEHOLDER_STATUSES
            and state.get("status") == PLACEHOLDER_STATUSES[key]
            and key in represented_kinds
        )
    ]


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


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class ElidedLabel(QLabel):
    """QLabel, который обрезает длинный текст с многоточием."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._full_text = text
        super().setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 — API Qt
        self._full_text = text
        self._update_elided()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        width = self.width()
        if width <= 0:
            return
        text = self.fontMetrics().elidedText(
            self._full_text, Qt.ElideRight, max(0, width - 2)
        )
        super().setText(text)


# ---------------------------------------------------------------------------
# Кольцевой индикатор
# ---------------------------------------------------------------------------

class RingGauge(QWidget):
    def __init__(self, size: int = 104, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._level: int | None = None
        self._charging = False
        self._online = False

    def set_value(self, level: int | None, charging: bool, online: bool) -> None:
        self._level = level
        self._charging = charging
        self._online = online
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height())
        margin = 8.0
        rect = QRectF(
            (self.width() - side) / 2 + margin,
            (self.height() - side) / 2 + margin,
            side - margin * 2,
            side - margin * 2,
        )
        width = max(6.0, side * 0.075)
        painter.setPen(QPen(TRACK_COLOR, width, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(rect, 0, 360 * 16)

        color = gauge_color(self._level, self._charging, self._online)
        if self._charging and self._level is None:
            painter.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 120), width, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(rect, 0, 360 * 16)
            text = "⚡"
        elif self._level is None:
            text = "—"
        else:
            span = -int(360 * 16 * max(0, min(100, self._level)) / 100)
            painter.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(rect, 90 * 16, span)
            text = f"{self._level}%"

        font = QFont(self.font())
        font.setBold(True)
        font.setPointSize(16 if len(text) > 4 else 18)
        painter.setFont(font)
        painter.setPen(QColor("#f2f2f2"))
        painter.drawText(self.rect(), Qt.AlignCenter, text)


# ---------------------------------------------------------------------------
# График истории
# ---------------------------------------------------------------------------

class HistoryChart(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._samples: list[dict] = []
        self._period = 1800
        self._color = OK_COLOR

    def set_data(self, samples: list[dict], period: int, color: QColor) -> None:
        self._samples = samples
        self._period = period
        self._color = color
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(QFont(self.font().family(), 9))
        metrics = QFontMetrics(painter.font())
        left, right, top, bottom = 36.0, 10.0, 12.0, 26.0
        plot_w = max(1.0, self.width() - left - right)
        plot_h = max(1.0, self.height() - top - bottom)
        grid = QColor(255, 255, 255, 26)
        label = QColor(255, 255, 255, 100)

        for pct in (0, 25, 50, 75, 100):
            y = top + plot_h * (1.0 - pct / 100.0)
            painter.setPen(QPen(grid, 1))
            painter.drawLine(int(left), int(y), int(left + plot_w), int(y))
            text = str(pct)
            painter.setPen(label)
            painter.drawText(
                QRectF(0, y - 8, left - 8, 16),
                Qt.AlignRight | Qt.AlignVCenter,
                text,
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
                rect = QRectF(left, top + plot_h + 4, 110, 18)
            elif frac >= 1.0:
                rect = QRectF(left + plot_w - 110, top + plot_h + 4, 110, 18)
            else:
                rect = QRectF(x - 55, top + plot_h + 4, 110, 18)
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
            painter.setPen(QColor(255, 255, 255, 120))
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
        x_last, _ = xy(*points[-1])
        fill.lineTo(x_last, top + plot_h)
        fill.lineTo(x0, top + plot_h)
        fill.closeSubpath()
        painter.fillPath(
            fill,
            QColor(self._color.red(), self._color.green(), self._color.blue(), 45),
        )
        painter.setPen(QPen(self._color, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)


# ---------------------------------------------------------------------------
# Поток карточек
# ---------------------------------------------------------------------------

class FlowLayout(QLayout):
    def __init__(self, parent: QWidget | None = None, spacing: int = 18):
        super().__init__(parent)
        self._items: list = []
        self._v_spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations()

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(
            margins.left() + margins.right(), margins.top() + margins.bottom()
        )
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        x, y = effective.x(), effective.y()
        line_height = 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self.spacing()
            if next_x - self.spacing() > effective.right() and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_spacing
                next_x = x + hint.width() + self.spacing()
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()


# ---------------------------------------------------------------------------
# Карточка устройства
# ---------------------------------------------------------------------------

class DeviceCard(QFrame):
    clicked = Signal(str)

    def __init__(self, key: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("card")
        self.setFixedSize(390, 132)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("charging", "false")
        self.setProperty("low", "false")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(16)

        self.gauge = RingGauge(104)
        layout.addWidget(self.gauge, 0, Qt.AlignVCenter)

        info = QVBoxLayout()
        info.setSpacing(3)
        info.setContentsMargins(0, 0, 0, 0)

        self.kind = QLabel("")
        self.kind.setObjectName("kind")
        info.addWidget(self.kind)

        self.model = ElidedLabel("")
        self.model.setObjectName("model")
        info.addWidget(self.model)

        self.detail = ElidedLabel(" ")
        self.detail.setObjectName("detailText")
        info.addWidget(self.detail)

        self.chip = QLabel("")
        self.chip.setObjectName("chip")
        self.chip.setProperty("state", "muted")
        self.chip.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        info.addWidget(self.chip, 0, Qt.AlignLeft)

        layout.addLayout(info, 1)

        chevron = QLabel("›")
        chevron.setObjectName("chevron")
        chevron.setAlignment(Qt.AlignVCenter | Qt.AlignRight)
        layout.addWidget(chevron, 0, Qt.AlignVCenter)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(event)

    def update_state(self, state: dict) -> None:
        level = state.get("level")
        charging = bool(state.get("charging"))
        online = bool(state.get("online"))
        status = state.get("status") or ""
        model = state.get("model")
        kind = state.get("name") or "Устройство"

        self.kind.setText(kind.upper())
        title = model or kind
        self.model.setText(title)
        self.model.setToolTip(title)
        self.gauge.set_value(level, charging, online)

        text, chip_class = chip_state(state)
        self.chip.setText(text)
        self.chip.setProperty("state", chip_class)
        _repolish(self.chip)

        details: list[str] = []
        if status and status not in ("в сети", "заряжается"):
            details.append(status)
        if level is not None and not online and not charging:
            details.append("последний известный заряд")
        detail_text = " · ".join(details) or " "
        self.detail.setText(detail_text)
        self.detail.setToolTip(detail_text.strip())

        self.setProperty("charging", "true" if charging else "false")
        self.setProperty(
            "low",
            "true"
            if level is not None and level <= Notifier.THRESHOLD and not charging
            else "false",
        )
        _repolish(self)

        self.setToolTip(
            f"{kind}: {title}\n"
            f"{level if level is not None else '—'}% · {text.replace('●  ', '')}"
        )


# ---------------------------------------------------------------------------
# Деталка устройства
# ---------------------------------------------------------------------------

class DetailDialog(QDialog):
    def __init__(self, key: str, history, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self.history = history
        self._period = PERIODS[0]
        self._last_state: dict = {}
        self.setWindowTitle("Volt")
        self.setMinimumSize(560, 700)
        self.resize(620, 760)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 20)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(10)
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
        hero.setSpacing(18)
        self.gauge = RingGauge(120)
        hero.addWidget(self.gauge, 0, Qt.AlignTop)

        stats = QVBoxLayout()
        stats.setSpacing(8)
        grid = QHBoxLayout()
        grid.setSpacing(8)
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
        grid2.setSpacing(8)
        grid2.addWidget(tile3)
        grid2.addWidget(tile4)
        stats.addLayout(grid2)
        hero.addLayout(stats, 1)
        root.addLayout(hero)

        self.updated = QLabel("")
        self.updated.setObjectName("detailText")
        root.addWidget(self.updated)

        period_row = QHBoxLayout()
        period_label = QLabel("Период")
        period_label.setObjectName("detailText")
        period_row.addWidget(period_label)
        self.period_combo = QComboBox()
        self.period_combo.addItems(PERIOD_LABELS)
        self.period_combo.currentIndexChanged.connect(self._on_period_changed)
        period_row.addWidget(self.period_combo)
        period_row.addStretch(1)
        root.addLayout(period_row)

        self.chart = HistoryChart()
        root.addWidget(self.chart)

        self.stale_note = QLabel("")
        self.stale_note.setObjectName("staleNote")
        self.stale_note.setWordWrap(True)
        self.stale_note.setVisible(False)
        root.addWidget(self.stale_note)

        changes_title = QLabel("Последние изменения")
        changes_title.setObjectName("kind")
        root.addWidget(changes_title)

        self.changes_scroll = QScrollArea()
        self.changes_scroll.setWidgetResizable(True)
        self.changes_scroll.setFrameShape(QFrame.NoFrame)
        self.changes_scroll.setFixedHeight(150)
        self.changes_body = QWidget()
        self.changes_body.setObjectName("content")
        self.changes_layout = QVBoxLayout(self.changes_body)
        self.changes_layout.setContentsMargins(0, 0, 0, 0)
        self.changes_layout.setSpacing(4)
        self.changes_scroll.setWidget(self.changes_body)
        root.addWidget(self.changes_scroll)

    @staticmethod
    def _tile(value: str, caption: str):
        frame = QFrame()
        frame.setObjectName("tile")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(1)
        value_label = QLabel(value)
        value_label.setObjectName("tileValue")
        caption_label = QLabel(caption)
        caption_label.setObjectName("tileCaption")
        layout.addWidget(value_label)
        layout.addWidget(caption_label)
        return frame, value_label, caption_label

    def update_state(self, state: dict, history) -> None:
        self._last_state = state
        self.history = history

        level = state.get("level")
        charging = bool(state.get("charging"))
        online = bool(state.get("online"))
        kind = state.get("name") or "Устройство"
        model = state.get("model") or kind
        status = state.get("status") or ""

        self.setWindowTitle(f"Volt — {kind}")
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

        color = gauge_color(
            self._last_state.get("level"),
            bool(self._last_state.get("charging")),
            bool(self._last_state.get("online")),
        )
        self.chart.set_data(samples, self._period, color)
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
                self.stat_delta_value.setStyleSheet("color: #2fc27d;")
            elif delta < 0:
                self.stat_delta_value.setStyleSheet("color: #e01c24;")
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
            row_layout.setSpacing(10)
            time_label = QLabel(time.strftime("%H:%M", time.localtime(t)))
            time_label.setObjectName("detailText")
            time_label.setFixedWidth(48)
            row_layout.addWidget(time_label)
            level_label = QLabel(f"{level}%")
            row_layout.addWidget(level_label, 1)
            delta_label = QLabel(f"{delta:+d}%")
            if delta > 0:
                delta_label.setStyleSheet("color: #2fc27d;")
            elif delta < 0:
                delta_label.setStyleSheet("color: #e01c24;")
            row_layout.addWidget(delta_label)
            self.changes_layout.addWidget(row)
        self.changes_layout.addStretch(1)


# ---------------------------------------------------------------------------
# Главное окно
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self._detail: DetailDialog | None = None
        self._quitting = False
        self._tray_message_shown = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(icon_path()))
        self.resize(900, 600)
        self.setMinimumSize(760, 520)

        central = QWidget()
        central.setObjectName("content")
        root = QVBoxLayout(central)
        root.setContentsMargins(20, 18, 20, 14)
        root.setSpacing(14)

        header_bar = QFrame()
        header_bar.setObjectName("headerBar")
        top = QHBoxLayout(header_bar)
        top.setContentsMargins(18, 14, 18, 14)
        top.setSpacing(16)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        hero_title = QLabel(APP_NAME)
        hero_title.setObjectName("heroTitle")
        current_threshold = (
            getattr(getattr(self.monitor, "notifier", None), "threshold", None)
            or get_notify_threshold()
        )
        self.hero_sub = QLabel(
            f"Мониторинг беспроводных устройств · уведомление при {current_threshold}%"
        )
        self.hero_sub.setObjectName("heroSub")
        title_box.addWidget(hero_title)
        title_box.addWidget(self.hero_sub)
        top.addLayout(title_box, 1)

        threshold_panel = QFrame()
        threshold_panel.setObjectName("thresholdPanel")
        threshold_layout = QHBoxLayout(threshold_panel)
        threshold_layout.setContentsMargins(12, 8, 12, 8)
        threshold_layout.setSpacing(10)
        threshold_caption = QLabel("УВЕДОМЛЕНИЕ ПРИ")
        threshold_caption.setObjectName("thresholdCaption")
        threshold_layout.addWidget(threshold_caption)

        self.threshold_slider = QSlider(Qt.Horizontal)
        self.threshold_slider.setObjectName("thresholdSlider")
        self.threshold_slider.setRange(5, 80)
        self.threshold_slider.setSingleStep(5)
        self.threshold_slider.setPageStep(5)
        self.threshold_slider.setFixedWidth(120)
        self.threshold_slider.setValue(current_threshold)
        self.threshold_slider.setToolTip("Порог заряда для отправки уведомления")
        threshold_layout.addWidget(self.threshold_slider)

        self.threshold_spin = QSpinBox()
        self.threshold_spin.setObjectName("thresholdSpin")
        self.threshold_spin.setRange(5, 80)
        self.threshold_spin.setSingleStep(5)
        self.threshold_spin.setSuffix("%")
        self.threshold_spin.setValue(current_threshold)
        self.threshold_spin.setToolTip("Порог заряда для отправки уведомления")
        threshold_layout.addWidget(self.threshold_spin)

        self.threshold_slider.valueChanged.connect(self._on_threshold_changed)
        self.threshold_spin.valueChanged.connect(self._on_threshold_changed)
        top.addWidget(threshold_panel, 0, Qt.AlignVCenter)

        refresh_button = QToolButton()
        refresh_button.setObjectName("iconButton")
        refresh_button.setToolTip("Обновить сейчас")
        refresh_button.setIcon(
            self.style().standardIcon(QStyle.SP_BrowserReload)
        )
        refresh_button.clicked.connect(self.refresh_now)
        top.addWidget(refresh_button, 0, Qt.AlignVCenter)

        self.menu = QMenu(self)
        self.autostart_action = QAction("Запускать при входе", self)
        self.autostart_action.setCheckable(True)
        self.autostart_action.setChecked(autostart.is_enabled())
        self.autostart_action.toggled.connect(self._toggle_autostart)
        self.menu.addAction("Обновить", self.refresh_now)
        self.menu.addAction(self.autostart_action)
        self.menu.addAction("Диагностика", self.show_diagnostics)
        self.menu.addSeparator()
        self.menu.addAction("Выход", self.quit_app)

        menu_button = QToolButton()
        menu_button.setObjectName("iconButton")
        menu_button.setText("⋮")
        menu_button.setPopupMode(QToolButton.InstantPopup)
        menu_button.setMenu(self.menu)
        menu_button.setToolTip("Меню")
        top.addWidget(menu_button, 0, Qt.AlignVCenter)
        root.addWidget(header_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 8, 0, 8)
        content_layout.setSpacing(18)
        content_layout.addStretch(1)

        self.cards_container = QWidget()
        self.cards_container.setObjectName("content")
        self.cards_container.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Minimum
        )
        self.cards_layout = FlowLayout(self.cards_container, spacing=18)
        self.cards_container.setLayout(self.cards_layout)
        content_layout.addWidget(self.cards_container)

        self.empty = QLabel("Устройства с батареей не найдены")
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setVisible(False)
        content_layout.addWidget(self.empty)

        hint = QLabel(
            "Нажми на карточку — покажу историю заряда, статистику и последние изменения"
        )
        hint.setObjectName("hint")
        hint.setAlignment(Qt.AlignCenter)
        hint.setWordWrap(True)
        content_layout.addWidget(hint)
        content_layout.addStretch(1)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        self.threshold_chip = QLabel(f"Порог {current_threshold}%")
        self.threshold_chip.setObjectName("footerChip")
        footer.addWidget(self.threshold_chip, 0, Qt.AlignLeft)
        version = QLabel(f"v{__version__}")
        version.setObjectName("footerText")
        footer.addWidget(version, 0, Qt.AlignLeft)
        footer.addStretch(1)
        self.updated = QLabel("")
        self.updated.setObjectName("footerText")
        footer.addWidget(self.updated, 0, Qt.AlignRight)
        root.addLayout(footer)

        self.setCentralWidget(central)

        self.cards: dict[str, DeviceCard] = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)

        # Каждые 5 секунд проверяем порог уведомлений и записываем изменения.
        self.heartbeat = QTimer(self)
        self.heartbeat.timeout.connect(self._heartbeat)
        self.heartbeat.start(5_000)
        self._tick()

    def _heartbeat(self) -> None:
        try:
            self.monitor.tick()
        except Exception:  # noqa: BLE001 — фоновый сбой не должен ронять окно
            pass

    # -- окно -------------------------------------------------------------

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._quitting:
            event.accept()
            return
        self.hide()
        tray = getattr(self, "tray", None)
        if not self._tray_message_shown and tray is not None:
            self._tray_message_shown = True
            tray.showMessage(
                APP_NAME,
                "Приложение продолжает работать в фоне",
                QSystemTrayIcon.Information,
                3000,
            )
        event.ignore()

    def quit_app(self) -> None:
        self._quitting = True
        QApplication.quit()

    # -- меню и настройки -------------------------------------------------

    def _on_threshold_changed(self, value: int) -> None:
        value = max(5, min(80, int(value)))
        for widget in (self.threshold_slider, self.threshold_spin):
            if widget.value() != value:
                blocked = widget.blockSignals(True)
                widget.setValue(value)
                widget.blockSignals(blocked)
        setter = getattr(self.monitor, "set_threshold", None)
        if callable(setter):
            value = setter(value)
        else:
            value = set_notify_threshold(value)
        self.hero_sub.setText(
            f"Мониторинг беспроводных устройств · уведомление при {value}%"
        )
        self.threshold_chip.setText(f"Порог {value}%")
        self._tick()

    def _toggle_autostart(self, checked: bool) -> None:
        if not autostart.set_enabled(checked):
            blocked = self.autostart_action.blockSignals(True)
            self.autostart_action.setChecked(not checked)
            self.autostart_action.blockSignals(blocked)
            QMessageBox.warning(
                self, APP_NAME, "Не удалось изменить настройку автозапуска."
            )

    # -- обновление -------------------------------------------------------

    def refresh_now(self) -> None:
        threading.Thread(
            target=self.monitor.scan_sources, daemon=True
        ).start()
        self._tick()

    def show_diagnostics(self) -> None:
        from .diagnostics import collect

        text = collect(self.monitor)
        QMessageBox.information(
            self,
            "Диагностика",
            f"Файл сохранён:\n{paths.DIAGNOSE_PATH}\n\n{text[:1200]}",
        )

    def _tick(self) -> None:
        snap = self.monitor.snapshot()
        self._sync_cards(snap)
        self.updated.setText("обновлено " + time.strftime("%H:%M:%S"))
        if self._detail is not None and self._detail.isVisible():
            key = self._detail.key
            self._detail.update_state(snap.get(key, {}), self.monitor.history)

    def _sync_cards(self, snap: dict) -> None:
        states = sorted(
            _visible_states(snap),
            key=lambda st: (
                KIND_ORDER.get(st.get("kind") or "device", 9),
                (st.get("model") or "").lower(),
                st.get("key") or "",
            ),
        )
        keys = []
        for state in states:
            key = state.get("key")
            if not key:
                continue
            keys.append(key)
            card = self.cards.get(key)
            if card is None:
                card = DeviceCard(key, self.cards_container)
                card.clicked.connect(self._open_detail)
                self.cards[key] = card
                self.cards_layout.addWidget(card)
            card.update_state(state)

        for key in list(self.cards):
            if key not in keys:
                card = self.cards.pop(key)
                self.cards_layout.removeWidget(card)
                card.deleteLater()

        self.empty.setVisible(not keys)
        self.cards_container.updateGeometry()

    def _open_detail(self, key: str) -> None:
        snap = self.monitor.snapshot()
        if self._detail is not None and self._detail.isVisible():
            if self._detail.key == key:
                self._detail.update_state(
                    snap.get(key, {}), self.monitor.history
                )
                self._detail.raise_()
                self._detail.activateWindow()
                return
            self._detail.close()
        dialog = DetailDialog(key, self.monitor.history, self)
        dialog.finished.connect(self._on_detail_closed)
        self._detail = dialog
        dialog.update_state(snap.get(key, {}), self.monitor.history)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _on_detail_closed(self, _result: int) -> None:
        self._detail = None


# ---------------------------------------------------------------------------
# Один экземпляр приложения
# ---------------------------------------------------------------------------

class SingleInstance:
    def __init__(self, key: str = APP_ID):
        self.key = key
        self.server: QLocalServer | None = None
        self._on_show = None

    def notify_existing(self) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.key)
        if socket.waitForConnected(300):
            socket.write(b"show")
            socket.waitForBytesWritten(300)
            socket.disconnectFromServer()
            return True
        return False

    def listen(self, on_show) -> None:
        self._on_show = on_show
        if sys.platform != "win32":
            QLocalServer.removeServer(self.key)
        self.server = QLocalServer()
        self.server.newConnection.connect(self._on_new_connection)
        self.server.listen(self.key)

    def _on_new_connection(self) -> None:
        if self.server is None:
            return
        connection = self.server.nextPendingConnection()
        if connection is None:
            return
        connection.readyRead.connect(lambda: self._read(connection))
        connection.disconnected.connect(connection.deleteLater)

    def _read(self, connection: QLocalSocket) -> None:
        data = bytes(connection.readAll())
        if b"show" in data and self._on_show is not None:
            self._on_show()


# ---------------------------------------------------------------------------
# Запуск
# ---------------------------------------------------------------------------

def _palette() -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#141414"))
    palette.setColor(QPalette.WindowText, QColor("#f2f2f2"))
    palette.setColor(QPalette.Base, QColor("#1e1e1e"))
    palette.setColor(QPalette.AlternateBase, QColor("#232323"))
    palette.setColor(QPalette.Text, QColor("#f2f2f2"))
    palette.setColor(QPalette.Button, QColor("#1e1e1e"))
    palette.setColor(QPalette.ButtonText, QColor("#f2f2f2"))
    palette.setColor(QPalette.Highlight, QColor("#6b6fff"))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ToolTipBase, QColor("#1e1e1e"))
    palette.setColor(QPalette.ToolTipText, QColor("#f2f2f2"))
    palette.setColor(QPalette.PlaceholderText, QColor("#8a8a8a"))
    return palette


def run(notify: bool = True, debug: bool = False, startup_hidden: bool = False) -> int:
    # Мы всё равно включаем Fusion, а чужой QT_STYLE_OVERRIDE вызывает
    # предупреждение Qt при старте.
    os.environ.pop("QT_STYLE_OVERRIDE", None)
    log(
        f"ui: старт platform={sys.platform} "
        f"frozen={getattr(sys, 'frozen', False)} version={__version__}"
    )

    def _log_exception(exc_type, exc, tb):
        log(f"ui: необработанная ошибка: {exc_type.__name__}: {exc}")
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = _log_exception
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon(icon_path()))
    app.setStyle("Fusion")
    app.setPalette(_palette())
    app.setStyleSheet(CSS)
    app.setQuitOnLastWindowClosed(False)

    instance = SingleInstance()
    if not autostart.ensure_default_enabled():
        log("ui: не удалось включить автозапуск по умолчанию")
    if instance.notify_existing():
        return 0

    monitor = create_monitor(debug=debug, notify=notify)
    monitor.start()
    window = MainWindow(monitor)
    instance.listen(window.show_window)

    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(QIcon(icon_path()), app)
        tray.setToolTip(APP_NAME)
        tray_menu = QMenu()
        tray_menu.addAction("Открыть", window.show_window)
        tray_menu.addAction("Обновить", window.refresh_now)
        tray_menu.addSeparator()
        tray_menu.addAction("Выход", window.quit_app)
        tray.setContextMenu(tray_menu)
        tray.activated.connect(
            lambda reason: window.show_window()
            if reason == QSystemTrayIcon.DoubleClick
            else None
        )
        tray.show()
        window.tray = tray
    else:
        window.tray = None

    app.aboutToQuit.connect(monitor.stop)

    if not startup_hidden:
        window.show()
    return app.exec()
