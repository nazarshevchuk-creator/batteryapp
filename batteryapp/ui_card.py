"""Крупная карточка устройства Volt (3D-tilt, круговые волны, частицы, мини-график, ETA, stagger)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .core import Notifier
from .ui_effects import ParticleField, draw_warning_badge
from .ui_gauge import RingGauge, gauge_gradient_colors
from .ui_sparkline import MiniSparkline, format_charge_eta
from .ui_sparks import CardRippleEffect
from .ui_stagger import CardStaggerEffect
from .ui_theme import (
    ACCENT_COLOR,
    ACCENT_END_COLOR,
    CARD_HEIGHT,
    CARD_HOVER_LIFT,
    CARD_MAX_WIDTH,
    CARD_MIN_WIDTH,
    CARD_RADIUS,
    CHARGE_BREATHE_SPEED,
    GLASS_BG_BOTTOM,
    GLASS_BG_TOP,
    GLASS_BORDER,
    GLASS_HIGHLIGHT,
    HOVER_LERP_SPEED,
    KIND_SYMBOLS,
    LOW_COLOR,
    LOW_END_COLOR,
    LOW_PULSE_SPEED,
    RING_SIZE_CARD,
    lerp_color,
)
from .ui_tilt import CardTiltEffect


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def chip_state(state: dict) -> tuple[str, str]:
    level = state.get("level")
    charging = bool(state.get("charging"))
    online = bool(state.get("online"))
    status = str(state.get("status") or "").lower()
    if charging:
        if level == 100:
            return "✓  Заряжено", "charged"
        return "⚡  На зарядке", "charging"
    if status in ("заряжено", "заряжена", "полностью заряжено", "полностью заряжена"):
        return "✓  Заряжено", "charged"
    if online:
        return "●  в сети", "online"
    if level is not None:
        return "●  не в сети", "offline"
    return "●  нет данных", "muted"


class ElidedLabel(QLabel):
    """QLabel, который аккуратно обрезает длинный текст с многоточием."""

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


class DeviceCard(QFrame):
    """Крупная стеклянная карточка с 3D-наклоном, бликом за мышью, круговыми волнами, мини-графиком и ETA."""

    clicked = Signal(str)
    chargingStarted = Signal(str)

    def __init__(
        self,
        key: str,
        parent: QWidget | None = None,
        stagger_index: int = 0,
    ):
        super().__init__(parent)
        self.key = key
        self.setObjectName("card")
        self.setMinimumSize(CARD_MIN_WIDTH, CARD_HEIGHT)
        self.setMaximumSize(CARD_MAX_WIDTH, CARD_HEIGHT)
        self.setFixedHeight(CARD_HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_Hover, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setProperty("charging", "false")
        self.setProperty("low", "false")

        self._charging = False
        self._initialized_state = False
        self._low = False
        self._online = False
        self._level: int | None = None

        self._hovered = False
        self._hover_progress = 0.0  # 0.0 -> 1.0
        self._phase = 0.0

        self._particles = ParticleField(seed=abs(hash(key)) % 10000 + 1)
        self.ripples = CardRippleEffect()
        self.tilt = CardTiltEffect()
        self.stagger = CardStaggerEffect(index=stagger_index)

        self._base_top_margin = 24
        self._base_bottom_margin = 24

        self._root_layout = QHBoxLayout(self)
        self._root_layout.setContentsMargins(
            32, self._base_top_margin, 32, self._base_bottom_margin
        )
        self._root_layout.setSpacing(24)

        self.gauge = RingGauge(RING_SIZE_CARD, self)
        self.gauge.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._root_layout.addWidget(self.gauge, 0, Qt.AlignVCenter)

        info = QVBoxLayout()
        info.setSpacing(6)
        info.setContentsMargins(0, 4, 0, 4)

        self.kind = QLabel("")
        self.kind.setObjectName("kind")
        self.kind.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        info.addWidget(self.kind)

        self.model = ElidedLabel("")
        self.model.setObjectName("model")
        self.model.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        info.addWidget(self.model)

        self.detail = ElidedLabel(" ")
        self.detail.setObjectName("detailText")
        self.detail.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        info.addWidget(self.detail)

        # Строка статуса + оценка времени до полной зарядки (ETA)
        chip_row = QHBoxLayout()
        chip_row.setContentsMargins(0, 2, 0, 2)
        chip_row.setSpacing(10)

        self.chip = QLabel("")
        self.chip.setObjectName("chip")
        self.chip.setProperty("state", "muted")
        self.chip.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.chip.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        chip_row.addWidget(self.chip, 0, Qt.AlignLeft)

        self.eta_label = QLabel("")
        self.eta_label.setObjectName("etaLabel")
        self.eta_label.setVisible(False)
        self.eta_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        chip_row.addWidget(self.eta_label, 0, Qt.AlignVCenter)
        chip_row.addStretch(1)
        info.addLayout(chip_row)

        # Мини-график истории заряда за последние часы прямо на карточке
        self.sparkline = MiniSparkline(self)
        info.addWidget(self.sparkline)

        self._root_layout.addLayout(info, 1)

        self.chevron = QLabel("›")
        self.chevron.setObjectName("chevron")
        self.chevron.setAlignment(Qt.AlignVCenter | Qt.AlignRight)
        self.chevron.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._root_layout.addWidget(self.chevron, 0, Qt.AlignVCenter)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        if hasattr(event, "position"):
            self.tilt.set_cursor(event.position(), self.width(), self.height())
        self.update()
        super().enterEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.tilt.set_cursor(event.position(), self.width(), self.height())
        self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.tilt.reset()
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(event)

    def needs_animation(self) -> bool:
        target = 1.0 if self._hovered else 0.0
        if abs(self._hover_progress - target) > 0.01:
            return True
        if self.tilt.needs_animation() or self.stagger.needs_animation():
            return True
        if self._charging or self._low:
            return True
        return self.gauge.needs_animation()

    def _apply_layout_offsets(self) -> None:
        lift = self._hover_progress * CARD_HOVER_LIFT
        slide = self.stagger.slide_offset_y
        tilt_x = int(round(self.tilt.norm_x * 4.0))
        tilt_y = int(round(self.tilt.norm_y * 3.0))
        top = int(round(self._base_top_margin - lift + slide + tilt_y))
        bottom = int(round(self._base_bottom_margin + lift - slide - tilt_y))
        self._root_layout.setContentsMargins(
            32 + tilt_x,
            max(6, top),
            max(12, 32 - tilt_x),
            max(6, bottom),
        )

    def step_animation(self, dt: float) -> bool:
        dt = max(0.0, min(0.1, dt))
        self._phase += dt
        dirty = False
        offset_changed = False

        target_hover = 1.0 if self._hovered else 0.0
        if abs(target_hover - self._hover_progress) > 0.005:
            self._hover_progress += (target_hover - self._hover_progress) * min(
                1.0, dt * HOVER_LERP_SPEED
            )
            dirty = True
            offset_changed = True
        elif self._hover_progress != target_hover:
            self._hover_progress = target_hover
            dirty = True
            offset_changed = True

        if self.tilt.step(dt):
            dirty = True
            offset_changed = True

        if self.stagger.step(dt):
            dirty = True
            offset_changed = True

        if offset_changed:
            self._apply_layout_offsets()

        if self._charging:
            self._particles.step(dt)
            self.ripples.step(dt)
            dirty = True

        if self._low:
            dirty = True

        if self.gauge.step_animation(dt):
            dirty = True

        if dirty:
            self.update()
        return dirty

    def update_state(self, state: dict, samples: list[dict] | None = None) -> None:
        level = state.get("level")
        charging = bool(state.get("charging"))
        online = bool(state.get("online"))
        status = state.get("status") or ""
        model = state.get("model")
        kind_code = state.get("kind") or "device"
        kind_name = state.get("name") or "Устройство"

        was_charging = self._charging
        was_initialized = self._initialized_state
        self._initialized_state = True

        symbol = KIND_SYMBOLS.get(kind_code, "🔋")
        self.kind.setText(f"{symbol}  {kind_name.upper()}")
        title = model or kind_name
        self.model.setText(title)
        self.model.setToolTip(title)
        self.gauge.set_value(level, charging, online)

        text, chip_class = chip_state(state)
        self.chip.setText(text)
        self.chip.setProperty("state", chip_class)
        _repolish(self.chip)

        # Оценка времени до полной зарядки (ETA)
        eta_text = format_charge_eta(level, charging, samples)
        self.eta_label.setText(eta_text)
        self.eta_label.setVisible(bool(eta_text))

        # Мини-график за последние часы
        c_start, c_end = gauge_gradient_colors(level, charging, online)
        self.sparkline.set_series(samples, c_start, c_end, fallback_level=level)

        is_low = (
            level is not None
            and online
            and not charging
            and (level <= Notifier.THRESHOLD or level < 20)
        )

        details: list[str] = []
        if is_low:
            details.append("⚠ низкий заряд")
        if status and status not in ("в сети", "заряжается"):
            details.append(status)
        if level is not None and not online and not charging:
            details.append("последний известный заряд")
        detail_text = " · ".join(details) or " "
        self.detail.setText(detail_text)
        self.detail.setToolTip(detail_text.strip())

        self._level = level
        self._charging = charging
        self._online = online
        self._low = is_low

        self.setProperty("charging", "true" if charging else "false")
        self.setProperty("low", "true" if is_low else "false")
        _repolish(self)

        self.setToolTip(
            f"{kind_name}: {title}\n"
            f"{level if level is not None else '—'}% · {text.replace('●  ', '')}"
            + (f"\n{eta_text}" if eta_text else "")
        )

        # Если устройство только что поставили на зарядку — пускаем волну света по окну
        if was_initialized and charging and not was_charging:
            self.chargingStarted.emit(self.key)

        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # Прозрачность и сдвиг при каскадном появлении (stagger)
        stagger_alpha = self.stagger.opacity
        if stagger_alpha < 0.999:
            painter.setOpacity(max(0.01, stagger_alpha))

        lift = self._hover_progress * CARD_HOVER_LIFT
        slide = self.stagger.slide_offset_y
        pad_x = 18.0
        pad_top = 18.0 - lift + slide
        pad_bottom = 20.0 + lift - slide
        card_rect = QRectF(
            pad_x,
            pad_top,
            self.width() - pad_x * 2.0,
            self.height() - pad_top - pad_bottom,
        )

        # Применяем 3D-наклон карточки за курсором (perspective tilt)
        tilt_transform = self.tilt.build_transform(card_rect)
        painter.setTransform(tilt_transform, False)

        breathe = (
            0.5 + 0.5 * math.sin(self._phase * CHARGE_BREATHE_SPEED)
            if self._charging
            else 0.0
        )
        low_pulse = (
            0.5 + 0.5 * math.sin(self._phase * LOW_PULSE_SPEED)
            if self._low
            else 0.0
        )

        # 1. Мягкие круговые волны от карточки во время зарядки
        if self._charging:
            self.ripples.paint(painter, card_rect)

        # 2. Мягкая тень и «дышащее» свечение (glow) вокруг карточки
        c_start, c_end = gauge_gradient_colors(self._level, self._charging, self._online)
        if self._charging:
            glow_base = lerp_color(ACCENT_COLOR, ACCENT_END_COLOR, breathe)
            glow_strength = 0.52 + 0.35 * breathe + 0.22 * self._hover_progress
        elif self._low:
            glow_base = lerp_color(LOW_COLOR, LOW_END_COLOR, low_pulse)
            glow_strength = 0.44 + 0.45 * low_pulse + 0.18 * self._hover_progress
        else:
            glow_base = lerp_color(c_start, c_end, 0.5)
            glow_strength = 0.14 + 0.36 * self._hover_progress

        painter.save()
        painter.setPen(Qt.NoPen)
        shadow_offset = 5.0 + 5.0 * self._hover_progress
        for i in range(3):
            spread = (i + 1) * 3.5
            s_rect = card_rect.adjusted(
                -spread,
                shadow_offset - spread * 0.4,
                spread,
                shadow_offset + spread,
            )
            painter.setBrush(QColor(0, 0, 0, int(40 - i * 10)))
            painter.drawRoundedRect(s_rect, CARD_RADIUS + spread, CARD_RADIUS + spread)

        if glow_strength > 0.05:
            for layer in range(4):
                expand = (layer + 1) * 3.0
                alpha = int(48 * glow_strength * (1.0 - layer * 0.22))
                if alpha <= 0:
                    continue
                g_rect = card_rect.adjusted(-expand, -expand, expand, expand)
                painter.setBrush(
                    QColor(glow_base.red(), glow_base.green(), glow_base.blue(), alpha)
                )
                painter.drawRoundedRect(
                    g_rect, CARD_RADIUS + expand, CARD_RADIUS + expand
                )
        painter.restore()

        # 3. Стеклянное тело карточки (glassmorphism)
        clip_path = QPainterPath()
        clip_path.addRoundedRect(card_rect, CARD_RADIUS, CARD_RADIUS)

        bg_grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomRight())
        top_col = QColor(GLASS_BG_TOP)
        bot_col = QColor(GLASS_BG_BOTTOM)
        if self._charging:
            top_col = lerp_color(top_col, QColor(24, 62, 104, 200), 0.38 + 0.2 * breathe)
            bot_col = lerp_color(bot_col, QColor(14, 38, 72, 212), 0.32 + 0.15 * breathe)
        elif self._low:
            top_col = lerp_color(top_col, QColor(74, 22, 34, 200), 0.35 + 0.3 * low_pulse)
            bot_col = lerp_color(bot_col, QColor(42, 14, 22, 212), 0.35 + 0.25 * low_pulse)
        elif self._hover_progress > 0.01:
            top_col = lerp_color(top_col, QColor(42, 50, 82, 198), self._hover_progress * 0.6)

        bg_grad.setColorAt(0.0, top_col)
        bg_grad.setColorAt(1.0, bot_col)
        painter.fillPath(clip_path, bg_grad)

        # 4. Внутренние эффекты внутри стекла: диагональный блик, блик за курсором и частицы
        painter.save()
        painter.setClipPath(clip_path)

        sheen = QLinearGradient(
            card_rect.left(),
            card_rect.top(),
            card_rect.left() + card_rect.width() * 0.55,
            card_rect.top() + card_rect.height() * 0.65,
        )
        sheen.setColorAt(0.0, QColor(255, 255, 255, int(22 + 14 * self._hover_progress)))
        sheen.setColorAt(0.5, QColor(255, 255, 255, 5))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(card_rect, sheen)

        # Световой блик (glare), следующий за мышью при 3D-наклоне
        self.tilt.paint_glare(painter, card_rect, self._hover_progress)

        # Поднимающиеся вверх светящиеся частицы при зарядке
        if self._charging:
            self._particles.paint(
                painter,
                card_rect,
                intensity=0.82 + 0.18 * breathe,
            )

        painter.restore()

        # 5. Рамка карточки (glass border + пульсация при зарядке / низком заряде)
        border_grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomRight())
        if self._charging:
            b1 = lerp_color(ACCENT_END_COLOR, QColor("#b8f5ff"), 0.4 + 0.45 * breathe)
            b2 = lerp_color(ACCENT_COLOR, ACCENT_END_COLOR, 0.3 + 0.4 * breathe)
            b1.setAlpha(int(165 + 80 * breathe))
            b2.setAlpha(int(125 + 80 * breathe))
            border_width = 2.0
        elif self._low:
            b1 = lerp_color(LOW_COLOR, QColor("#ff9ea2"), low_pulse * 0.75)
            b2 = lerp_color(LOW_END_COLOR, LOW_COLOR, low_pulse * 0.5)
            b1.setAlpha(int(145 + 105 * low_pulse))
            b2.setAlpha(int(110 + 105 * low_pulse))
            border_width = 2.0 + 0.4 * low_pulse
        else:
            b1 = lerp_color(
                GLASS_HIGHLIGHT,
                QColor(c_end.red(), c_end.green(), c_end.blue(), 165),
                self._hover_progress * 0.75,
            )
            b2 = lerp_color(
                GLASS_BORDER,
                QColor(c_start.red(), c_start.green(), c_start.blue(), 115),
                self._hover_progress * 0.65,
            )
            border_width = 1.3 + 0.4 * self._hover_progress

        border_grad.setColorAt(0.0, b1)
        border_grad.setColorAt(1.0, b2)
        painter.setPen(QPen(border_grad, border_width))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(card_rect, CARD_RADIUS, CARD_RADIUS)

        # 6. Значок предупреждения в правом верхнем углу карточки при низком заряде
        if self._low:
            warn_pt = QPointF(card_rect.right() - 24.0, card_rect.top() + 24.0)
            draw_warning_badge(painter, warn_pt, 9.5, low_pulse)
