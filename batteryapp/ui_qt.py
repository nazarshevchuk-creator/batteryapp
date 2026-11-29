"""Кроссплатформенный интерфейс Volt на Qt 6 (PySide6)."""

from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import (
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QAction,
    QIcon,
    QPainter,
    QPalette,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMainWindow,
    QMenu,
    QMessageBox,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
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
from .ui_card import DeviceCard, ElidedLabel, _repolish, chip_state
from .ui_detail import (
    DetailDialog,
    DetailPanel,
    HistoryChart,
    _fmt_ago,
    _fmt_period,
    compute_stats,
    last_change_info,
)
from .ui_effects import AmbientBackground
from .ui_gauge import RingGauge, gauge_color, gauge_gradient_colors
from .ui_liquid import LiquidWaveEffect
from .ui_sparkline import MiniSparkline, estimate_full_charge_minutes, format_charge_eta
from .ui_sparks import ArcSparksEffect, CardRippleEffect, ChargingShockwaveEffect
from .ui_stagger import CardStaggerEffect
from .ui_theme import (
    ACCENT_COLOR,
    ANIM_INTERVAL_MS,
    APP_ID,
    APP_NAME,
    CARD_GRID_SPACING,
    CARD_HEIGHT,
    CARD_MAX_WIDTH,
    CARD_MIN_WIDTH,
    CSS,
    HEARTBEAT_INTERVAL_MS,
    KIND_ORDER,
    KIND_SYMBOLS,
    LOW_COLOR,
    MOOD_LERP_SPEED,
    OFF_COLOR,
    OK_COLOR,
    PERIOD_LABELS,
    PERIODS,
    PLACEHOLDER_STATUSES,
    POLL_INTERVAL_MS,
    STALE_AFTER,
    TRACK_COLOR,
    WARN_COLOR,
    build_palette,
)
from .ui_tilt import CardTiltEffect

__all__ = [
    "APP_ID",
    "APP_NAME",
    "ACCENT_COLOR",
    "ArcSparksEffect",
    "CSS",
    "CardRippleEffect",
    "CardStaggerEffect",
    "CardTiltEffect",
    "ChargingShockwaveEffect",
    "DetailDialog",
    "DetailPanel",
    "DeviceCard",
    "ElidedLabel",
    "FlowLayout",
    "HistoryChart",
    "KIND_ORDER",
    "KIND_SYMBOLS",
    "LOW_COLOR",
    "LiquidWaveEffect",
    "MainWindow",
    "MiniSparkline",
    "OFF_COLOR",
    "OK_COLOR",
    "PERIOD_LABELS",
    "PERIODS",
    "PLACEHOLDER_STATUSES",
    "RingGauge",
    "STALE_AFTER",
    "SingleInstance",
    "TRACK_COLOR",
    "WARN_COLOR",
    "_fmt_ago",
    "_fmt_period",
    "_repolish",
    "_visible_states",
    "chip_state",
    "compute_stats",
    "estimate_full_charge_minutes",
    "format_charge_eta",
    "gauge_color",
    "gauge_gradient_colors",
    "last_change_info",
    "run",
]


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


# ---------------------------------------------------------------------------
# Центрированная адаптивная сетка крупных карточек
# ---------------------------------------------------------------------------

class FlowLayout(QLayout):
    """Адаптивная центрированная сетка крупных карточек (по горизонтали и вертикали)."""

    def __init__(self, parent: QWidget | None = None, spacing: int = CARD_GRID_SPACING):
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
        return Qt.Horizontal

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
        if not self._items:
            return QSize(0, 0)
        w = max((item.minimumSize().width() for item in self._items), default=CARD_MIN_WIDTH)
        h = self._do_layout(QRect(0, 0, max(w, 1080), 0), True)
        return QSize(w, h)

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        if not self._items:
            return margins.top() + margins.bottom()

        avail_w = max(1, effective.width())
        spacing = self.spacing()
        n = len(self._items)

        # Сколько колонок помещается по ширине
        max_cols = max(1, (avail_w + spacing) // (CARD_MIN_WIDTH + spacing))
        cols = min(n, max_cols)

        # Растягиваем карточки пропорционально доступной ширине, заполняя окно
        raw_card_w = (avail_w - (cols - 1) * spacing) // cols if cols > 0 else CARD_MIN_WIDTH
        card_w = max(CARD_MIN_WIDTH, min(CARD_MAX_WIDTH, raw_card_w))
        if avail_w < CARD_MIN_WIDTH:
            card_w = max(340, avail_w)

        rows: list[list] = [
            self._items[i : i + cols] for i in range(0, n, cols)
        ]
        total_h = len(rows) * CARD_HEIGHT + max(0, len(rows) - 1) * self._v_spacing

        if not test_only:
            extra_y = max(0, (effective.height() - total_h) // 2)
            y = effective.y() + extra_y
            for row in rows:
                row_count = len(row)
                row_w = row_count * card_w + max(0, row_count - 1) * spacing
                start_x = effective.x() + max(0, (avail_w - row_w) // 2)
                x = start_x
                for item in row:
                    item.setGeometry(QRect(QPoint(x, y), QSize(card_w, CARD_HEIGHT)))
                    x += card_w + spacing
                y += CARD_HEIGHT + self._v_spacing

        return total_h + margins.top() + margins.bottom()


# ---------------------------------------------------------------------------
# Центральный холст с анимированными градиентными пятнами и волной света
# ---------------------------------------------------------------------------

class AmbientCanvas(QWidget):
    """Корневой виджет окна, рисующий плывущие градиентные пятна фона и волну света зарядки."""

    def __init__(
        self,
        ambient: AmbientBackground,
        shockwave: ChargingShockwaveEffect,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.ambient = ambient
        self.shockwave = shockwave
        self.setObjectName("content")

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        self.ambient.paint(painter, self.width(), self.height())
        if self.shockwave.active:
            self.shockwave.paint(painter, self.width(), self.height())


# ---------------------------------------------------------------------------
# Главное окно
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self._detail: DetailDialog | None = None
        self._active_detail_key: str | None = None
        self._quitting = False
        self._tray_message_shown = False
        self._ambient = AmbientBackground()
        self._shockwave = ChargingShockwaveEffect()
        self._last_anim_ts = time.monotonic()

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(icon_path()))
        self.resize(1180, 740)
        self.setMinimumSize(860, 580)

        central = AmbientCanvas(self._ambient, self._shockwave, self)
        root = QVBoxLayout(central)
        root.setContentsMargins(26, 22, 26, 18)
        root.setSpacing(18)

        # -- Шапка (glassmorphism) -------------------------------------------
        header_bar = QFrame()
        header_bar.setObjectName("headerBar")
        top = QHBoxLayout(header_bar)
        top.setContentsMargins(22, 16, 22, 16)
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
        threshold_layout.setContentsMargins(14, 8, 14, 8)
        threshold_layout.setSpacing(10)
        threshold_caption = QLabel("УВЕДОМЛЕНИЕ ПРИ")
        threshold_caption.setObjectName("thresholdCaption")
        threshold_layout.addWidget(threshold_caption)

        self.threshold_slider = QSlider(Qt.Horizontal)
        self.threshold_slider.setObjectName("thresholdSlider")
        self.threshold_slider.setRange(5, 80)
        self.threshold_slider.setSingleStep(5)
        self.threshold_slider.setPageStep(5)
        self.threshold_slider.setFixedWidth(130)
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
        refresh_button.setCursor(Qt.PointingHandCursor)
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
        menu_button.setCursor(Qt.PointingHandCursor)
        menu_button.setPopupMode(QToolButton.InstantPopup)
        menu_button.setMenu(self.menu)
        menu_button.setToolTip("Меню")
        top.addWidget(menu_button, 0, Qt.AlignVCenter)
        root.addWidget(header_bar)

        # -- Стек страниц: сетка карточек <-> встроенная панель истории ------
        self.stack = QStackedWidget()
        self.stack.setObjectName("content")

        grid_page = QWidget()
        grid_page.setObjectName("content")
        grid_page_layout = QVBoxLayout(grid_page)
        grid_page_layout.setContentsMargins(0, 0, 0, 0)
        grid_page_layout.setSpacing(10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("scrollViewport")

        content = QWidget()
        content.setObjectName("content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(4, 8, 4, 8)
        content_layout.setSpacing(16)

        self.cards_container = QWidget()
        self.cards_container.setObjectName("content")
        self.cards_container.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Expanding
        )
        self.cards_layout = FlowLayout(self.cards_container, spacing=CARD_GRID_SPACING)
        self.cards_container.setLayout(self.cards_layout)
        content_layout.addWidget(self.cards_container, 1)

        self.empty = QLabel("Устройства с батареей не найдены")
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setVisible(False)
        content_layout.addWidget(self.empty)

        hint = QLabel(
            "Нажми на карточку — откроется панель истории заряда, статистики и последних изменений"
        )
        hint.setObjectName("hint")
        hint.setAlignment(Qt.AlignCenter)
        hint.setWordWrap(True)
        content_layout.addWidget(hint, 0, Qt.AlignBottom)

        scroll.setWidget(content)
        grid_page_layout.addWidget(scroll, 1)
        self.stack.addWidget(grid_page)

        self.detail_panel = DetailPanel(
            key="",
            history=self.monitor.history,
            parent=self.stack,
            show_back_button=True,
        )
        self.detail_panel.closed.connect(self._close_detail_panel)
        self.stack.addWidget(self.detail_panel)

        root.addWidget(self.stack, 1)

        # -- Подвал ----------------------------------------------------------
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

        # Таймер опроса состояний (1 раз в секунду)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(POLL_INTERVAL_MS)

        # Таймер плавных 60 FPS анимаций (останавливается, когда окно свёрнуто или скрыто)
        self.anim_timer = QTimer(self)
        self.anim_timer.setTimerType(Qt.PreciseTimer)
        self.anim_timer.timeout.connect(self._on_anim_frame)
        self.anim_timer.start(ANIM_INTERVAL_MS)

        # Каждые 5 секунд проверяем порог уведомлений и записываем историю.
        self.heartbeat = QTimer(self)
        self.heartbeat.timeout.connect(self._heartbeat)
        self.heartbeat.start(HEARTBEAT_INTERVAL_MS)
        self._tick()

    def _heartbeat(self) -> None:
        try:
            self.monitor.tick()
        except Exception:  # noqa: BLE001 — фоновый сбой не должен ронять окно
            pass

    # -- 60 FPS цикл анимации и экономия CPU когда окно свёрнуто/скрыто -------

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._last_anim_ts = time.monotonic()
        if not self.anim_timer.isActive():
            self.anim_timer.start(ANIM_INTERVAL_MS)

    def hideEvent(self, event) -> None:  # noqa: N802
        if self.anim_timer.isActive():
            self.anim_timer.stop()
        super().hideEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        timer = getattr(self, "anim_timer", None)
        if timer is None:
            return
        if self.isMinimized() or not self.isVisible():
            if timer.isActive():
                timer.stop()
        elif not timer.isActive():
            self._last_anim_ts = time.monotonic()
            timer.start(ANIM_INTERVAL_MS)

    def _on_anim_frame(self) -> None:
        if not self.isVisible() or self.isMinimized():
            self.anim_timer.stop()
            return
        now = time.monotonic()
        dt = max(0.001, min(0.08, now - self._last_anim_ts))
        self._last_anim_ts = now

        # Двигаем градиентные пятна фона и световую волну подключения зарядки
        self._ambient.step(dt, MOOD_LERP_SPEED)
        self._shockwave.step(dt)
        central = self.centralWidget()
        if central is not None:
            central.update()

        if self.stack.currentIndex() == 0:
            for card in self.cards.values():
                if card.needs_animation():
                    card.step_animation(dt)
        else:
            if self.detail_panel.needs_animation():
                self.detail_panel.step_animation(dt)

    def trigger_charging_shockwave(self, key: str = "") -> None:
        """Запускает вспышку и круговую волну света от карточки по всему окну."""
        central = self.centralWidget()
        if central is None:
            return
        card = self.cards.get(key)
        if card is not None and card.isVisible():
            gauge_center = card.gauge.rect().center()
            mapped = card.gauge.mapTo(central, gauge_center)
            origin = QPointF(float(mapped.x()), float(mapped.y()))
        else:
            origin = QPointF(central.width() / 2.0, central.height() / 2.0)
        self._shockwave.trigger(origin)
        central.update()

    # -- окно ----------------------------------------------------------------

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._last_anim_ts = time.monotonic()
        if not self.anim_timer.isActive():
            self.anim_timer.start(ANIM_INTERVAL_MS)

    def test_notification(self) -> None:
        """Показывает тестовое уведомление, чтобы проверить звук и тост."""
        notifier = getattr(self.monitor, "notifier", None)
        if notifier is not None:
            notifier.send_test()
            return
        tray = getattr(self, "tray", None)
        if tray is not None:
            tray.showMessage(
                APP_NAME,
                "Всё работает — сюда будут приходить предупреждения о низком заряде.",
                QSystemTrayIcon.Information,
                7000,
            )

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

    # -- меню и настройки ----------------------------------------------------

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

    # -- обновление ----------------------------------------------------------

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
        if self._active_detail_key and self.stack.currentIndex() == 1:
            self.detail_panel.update_state(
                snap.get(self._active_detail_key, {}),
                self.monitor.history,
            )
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
        any_low = False
        any_charging = False
        threshold = Notifier.THRESHOLD
        history_obj = getattr(self.monitor, "history", None)

        for idx, state in enumerate(states):
            key = state.get("key")
            if not key:
                continue
            keys.append(key)
            lvl = state.get("level")
            chg = bool(state.get("charging"))
            onl = bool(state.get("online"))
            if chg:
                any_charging = True
            if (
                isinstance(lvl, int)
                and onl
                and not chg
                and (lvl <= threshold or lvl < 20)
            ):
                any_low = True

            card = self.cards.get(key)
            if card is None:
                card = DeviceCard(key, self.cards_container, stagger_index=idx)
                card.clicked.connect(self._open_detail)
                card.chargingStarted.connect(self.trigger_charging_shockwave)
                self.cards[key] = card
                self.cards_layout.addWidget(card)

            samples = history_obj.samples(key) if history_obj is not None else None
            card.update_state(state, samples=samples)

        # Меняем цвет фоновых пятен: зарядка = голубой, норма = фиолетовый, низкий = красный
        self._ambient.set_state_targets(any_charging=any_charging, any_low=any_low)

        for key in list(self.cards):
            if key not in keys:
                card = self.cards.pop(key)
                self.cards_layout.removeWidget(card)
                card.deleteLater()

        self.empty.setVisible(not keys)
        self.cards_layout.invalidate()
        self.cards_container.updateGeometry()

    def _open_detail(self, key: str) -> None:
        snap = self.monitor.snapshot()
        self._active_detail_key = key
        self.detail_panel.set_device_key(key)
        self.detail_panel.update_state(
            snap.get(key, {}),
            self.monitor.history,
        )
        self.stack.setCurrentIndex(1)
        self.detail_panel.animate_in()

    def _close_detail_panel(self) -> None:
        self._active_detail_key = None
        self.stack.setCurrentIndex(0)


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
    return build_palette()


def run(notify: bool = True, debug: bool = False, startup_hidden: bool = False) -> int:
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
        tray_menu.addAction("Проверить уведомление", window.test_notification)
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

    if monitor.notifier is not None:
        def _tray_notify(title: str, body: str) -> bool:
            tray = getattr(window, "tray", None)
            if tray is None or not tray.isVisible():
                return False
            tray.showMessage(title, body, QSystemTrayIcon.Information, 7000)
            return True

        monitor.notifier.set_sender(_tray_notify)

    app.aboutToQuit.connect(monitor.stop)

    if not startup_hidden:
        window.show()
    return app.exec()
