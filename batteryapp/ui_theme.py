"""Константы темы, цветов, размеров и таймингов анимации интерфейса Volt."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

APP_ID = "ru.mazik23.volt"
APP_NAME = "Volt"

# Периоды графика истории (в секундах)
PERIODS = (1800, 3600, 10800)
PERIOD_LABELS = ("30 минут", "1 час", "3 часа")
STALE_AFTER = 6 * 3600

# ---------------------------------------------------------------------------
# Тайминги и параметры 60 FPS анимации
# ---------------------------------------------------------------------------
ANIM_FPS = 60
ANIM_INTERVAL_MS = 16  # ~60 FPS
POLL_INTERVAL_MS = 1000
HEARTBEAT_INTERVAL_MS = 5000

RING_LERP_SPEED = 8.0          # скорость плавного догоняния дуги и count-up %
HOVER_LERP_SPEED = 11.0        # скорость подъёма карточки и усиления glow при hover
TILT_LERP_SPEED = 14.0         # скорость 3D-наклона карточки за курсором
MOOD_LERP_SPEED = 3.2          # скорость смены оттенка фона (норма / зарядка / тревога)
PANEL_ANIM_MS = 280            # длительность анимации появления панели истории
FULL_FLASH_DURATION = 1.6      # длительность вспышки при достижении 100%

# Stagger-появление карточек при запуске
STAGGER_DELAY_SEC = 0.11       # задержка между карточками при появлении
STAGGER_DURATION_SEC = 0.52    # длительность появления одной карточки
STAGGER_SLIDE_PX = 26.0        # смещение снизу вверх при появлении

# Волна жидкости внутри кольца
LIQUID_WAVE_SPEED_1 = 2.6      # рад/с первой волны в обычном режиме
LIQUID_WAVE_SPEED_2 = -1.9     # рад/с второй волны (противофаза)
LIQUID_CHARGE_SPEED_MULT = 2.35  # ускорение волн при зарядке
LIQUID_WAVE_AMP_BASE = 4.2     # базовая амплитуда волны в пикселях
LIQUID_WAVE_AMP_CHARGE = 6.8   # амплитуда волны при зарядке
LIQUID_WAVE_FREQ_1 = 1.15      # частота первой синусоиды по ширине кольца
LIQUID_WAVE_FREQ_2 = 1.85      # частота второй синусоиды по ширине кольца

# Искры по дуге и круговые волны от карточки при зарядке
ARC_SPARK_COUNT = 12           # количество искр, бегущих по дуге кольца
ARC_SPARK_SPEED_MIN = 95.0     # мин. угловая скорость искры (град/с)
ARC_SPARK_SPEED_MAX = 185.0    # макс. угловая скорость искры (град/с)
CARD_RIPPLE_COUNT = 3          # число концентрических волн вокруг заряжающейся карточки
CARD_RIPPLE_PERIOD = 2.4       # период расхождения круговой волны (сек)
CARD_RIPPLE_MAX_SPREAD = 22.0  # насколько далеко волна выходит за края карточки (px)

# Глобальная вспышка и волна света по всему окну при подключении зарядки
SHOCKWAVE_DURATION_SEC = 1.15  # длительность световой волны по окну
SHOCKWAVE_FLASH_ALPHA = 110    # пиковая яркость вспышки при подключении кабеля/зарядки
SHOCKWAVE_RING_WIDTH = 95.0    # ширина бегущего светового фронта (px)

# 3D-наклон (tilt) и блик за курсором
TILT_MAX_DEG = 8.5             # максимальный угол 3D-наклона карточки (градусы)
TILT_SHIFT_PX = 7.5            # перспективное смещение углов карточки (px)
GLARE_RADIUS_FACTOR = 0.85     # радиус светового блика относительно ширины карточки
GLARE_MAX_ALPHA = 72           # яркость блика под курсором

# Мини-график (sparkline) и оценка времени до полной зарядки
SPARKLINE_WINDOW_SEC = 3 * 3600  # окно мини-графика на карточке (последние 3 часа)
SPARKLINE_HEIGHT = 44            # высота мини-графика на карточке
CHARGE_MIN_RATE_PCT_PER_MIN = 0.25  # мин. скорость зарядки (%/мин) для расчёта ETA
CHARGE_DEFAULT_RATE_PCT_PER_MIN = 0.85  # средняя скорость зарядки по умолчанию (%/мин)

# Фоновые градиентные пятна (blobs)
BLOB_SPEED_1 = 0.35
BLOB_SPEED_2 = 0.24
BLOB_SPEED_3 = 0.19

CHARGE_BREATHE_SPEED = 2.6     # частота дыхания glow карточки при зарядке
CHARGE_SHIMMER_SPEED = 135.0   # град/сек — скорость бегущего блика по дуге
LOW_PULSE_SPEED = 4.8          # частота тревожного красного пульса при низком заряде
PARTICLE_COUNT = 16            # число светящихся частиц на заряжающейся карточке

# ---------------------------------------------------------------------------
# Размеры карточек и сетки (в 1.5–2 раза крупнее, большое кольцо)
# ---------------------------------------------------------------------------
CARD_MIN_WIDTH = 520
CARD_MAX_WIDTH = 680
CARD_HEIGHT = 278
CARD_RADIUS = 28.0
CARD_GRID_SPACING = 28
CARD_HOVER_LIFT = 7.0          # на сколько пикселей карточка приподнимается при hover
RING_SIZE_CARD = 176           # большое кольцо в карточке
RING_SIZE_DETAIL = 164         # кольцо в панели детальной истории

# ---------------------------------------------------------------------------
# Цвета
# ---------------------------------------------------------------------------
OK_COLOR = QColor("#2fc27d")
OK_END_COLOR = QColor("#00e5ff")      # градиент дуги >50%: зелёный -> бирюзовый
WARN_COLOR = QColor("#f5a623")
WARN_END_COLOR = QColor("#ffd54f")    # градиент дуги 20-50%: янтарный -> тёпло-жёлтый
LOW_COLOR = QColor("#e01c24")
LOW_END_COLOR = QColor("#ff5252")     # градиент дуги <20%: алый -> коралловый
OFF_COLOR = QColor("#8a8a8a")
ACCENT_COLOR = QColor("#6b6fff")
ACCENT_END_COLOR = QColor("#00e5ff")  # градиент зарядки: индиго -> электрик-циан
TRACK_COLOR = QColor(255, 255, 255, 28)

# Цвета фона и пятен (blobs): норма = фиолетовый, зарядка = голубой, низкий = красный
BG_BASE_NORMAL = QColor("#0b0916")
BG_BASE_CHARGING = QColor("#06131f")
BG_BASE_ALERT = QColor("#16080e")

BLOB_NORMAL_1 = QColor(124, 68, 255, 64)
BLOB_NORMAL_2 = QColor(92, 82, 255, 50)
BLOB_NORMAL_3 = QColor(175, 58, 245, 52)

BLOB_CHARGING_1 = QColor(0, 215, 255, 72)
BLOB_CHARGING_2 = QColor(36, 145, 255, 62)
BLOB_CHARGING_3 = QColor(0, 245, 212, 54)

BLOB_ALERT_1 = QColor(238, 32, 58, 74)
BLOB_ALERT_2 = QColor(255, 86, 44, 54)
BLOB_ALERT_3 = QColor(168, 20, 64, 58)

# Glassmorphism поверхности карточки
GLASS_BG_TOP = QColor(28, 34, 56, 174)
GLASS_BG_BOTTOM = QColor(16, 20, 36, 198)
GLASS_BORDER = QColor(255, 255, 255, 36)
GLASS_HIGHLIGHT = QColor(255, 255, 255, 62)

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


def lerp_color(a: QColor, b: QColor, t: float) -> QColor:
    """Линейная интерполяция двух QColor."""
    k = max(0.0, min(1.0, t))
    return QColor(
        int(a.red() + (b.red() - a.red()) * k),
        int(a.green() + (b.green() - a.green()) * k),
        int(a.blue() + (b.blue() - a.blue()) * k),
        int(a.alpha() + (b.alpha() - a.alpha()) * k),
    )


def build_palette() -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#0a0c14"))
    palette.setColor(QPalette.WindowText, QColor("#f4f6fb"))
    palette.setColor(QPalette.Base, QColor("#141826"))
    palette.setColor(QPalette.AlternateBase, QColor("#1b2033"))
    palette.setColor(QPalette.Text, QColor("#f4f6fb"))
    palette.setColor(QPalette.Button, QColor("#181c2c"))
    palette.setColor(QPalette.ButtonText, QColor("#f4f6fb"))
    palette.setColor(QPalette.Highlight, ACCENT_COLOR)
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ToolTipBase, QColor("#161a29"))
    palette.setColor(QPalette.ToolTipText, QColor("#f4f6fb"))
    palette.setColor(QPalette.PlaceholderText, QColor("#8a94b0"))
    return palette


CSS = """
QWidget {
    font-family: "Inter", "Segoe UI", "Cantarell", sans-serif;
    font-size: 13px;
    color: #f4f6fb;
}
QMainWindow, QDialog {
    background-color: #090b12;
}
QWidget#content, QScrollArea, QWidget#scrollViewport {
    background: transparent;
}
QFrame#headerBar {
    background-color: rgba(22, 26, 44, 178);
    border: 1px solid rgba(255, 255, 255, 30);
    border-radius: 22px;
}
QFrame#thresholdPanel {
    background-color: rgba(14, 17, 30, 168);
    border: 1px solid rgba(120, 138, 210, 48);
    border-radius: 14px;
}
QLabel#thresholdCaption {
    color: #9ba7c9;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.5px;
}
QSpinBox#thresholdSpin {
    background-color: rgba(10, 12, 22, 200);
    border: 1px solid rgba(110, 125, 195, 70);
    border-radius: 9px;
    padding: 4px 8px;
    color: #c2ceff;
    font-size: 13px;
    font-weight: 800;
}
QSpinBox#thresholdSpin:focus {
    border-color: #6b6fff;
}
QSlider#thresholdSlider::groove:horizontal {
    height: 6px;
    background: rgba(255, 255, 255, 28);
    border-radius: 3px;
}
QSlider#thresholdSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6b6fff, stop:1 #00e5ff);
    border-radius: 3px;
}
QSlider#thresholdSlider::handle:horizontal {
    background: #f4f7ff;
    border: 2px solid #6b6fff;
    width: 15px;
    height: 15px;
    margin: -5px 0;
    border-radius: 8px;
}
QSlider#thresholdSlider::handle:horizontal:hover {
    background: #ffffff;
    border-color: #00e5ff;
}
QFrame#card {
    background: transparent;
    border: none;
}
QLabel#heroTitle {
    font-size: 27px;
    font-weight: 800;
    color: #ffffff;
    background: transparent;
}
QLabel#heroSub {
    color: #a0accb;
    font-size: 13px;
    background: transparent;
}
QLabel#kind {
    color: #97a6cc;
    font-size: 12px;
    font-weight: 800;
    letter-spacing: 1.0px;
    background: transparent;
}
QLabel#model {
    font-size: 23px;
    font-weight: 800;
    color: #ffffff;
    background: transparent;
}
QLabel#detailText {
    color: #9aa6c6;
    font-size: 13px;
    background: transparent;
}
QLabel#etaLabel {
    color: #7eeeff;
    font-size: 12px;
    font-weight: 700;
    background: transparent;
}
QLabel#chip {
    font-size: 13px;
    font-weight: 800;
    border-radius: 12px;
    padding: 6px 14px;
}
QLabel#chip[state="online"] {
    background-color: rgba(47, 194, 125, 38);
    border: 1px solid rgba(47, 194, 125, 95);
    color: #46e89a;
}
QLabel#chip[state="offline"] {
    background-color: rgba(245, 166, 35, 36);
    border: 1px solid rgba(245, 166, 35, 90);
    color: #ffbe4d;
}
QLabel#chip[state="charging"] {
    background-color: rgba(0, 200, 255, 46);
    border: 1px solid rgba(0, 229, 255, 135);
    color: #b8f2ff;
    font-size: 13px;
}
QLabel#chip[state="charged"] {
    background-color: rgba(47, 194, 125, 48);
    border: 1px solid rgba(0, 229, 255, 110);
    color: #52f2a8;
    font-size: 13px;
}
QLabel#chip[state="low"] {
    background-color: rgba(224, 28, 36, 52);
    border: 1px solid rgba(255, 82, 82, 130);
    color: #ff8086;
    font-size: 13px;
}
QLabel#chip[state="muted"] {
    background-color: rgba(138, 138, 138, 32);
    border: 1px solid rgba(255, 255, 255, 24);
    color: #98a0b5;
}
QLabel#chevron {
    color: #8494be;
    font-size: 32px;
    background: transparent;
}
QToolButton#iconButton, QPushButton#backButton {
    background-color: rgba(26, 31, 50, 185);
    border: 1px solid rgba(255, 255, 255, 32);
    border-radius: 12px;
    padding: 7px 12px;
    font-size: 15px;
    font-weight: 700;
    color: #eef2ff;
}
QToolButton#iconButton:hover, QPushButton#backButton:hover {
    background-color: rgba(42, 50, 82, 220);
    border-color: rgba(107, 111, 255, 150);
}
QFrame#glassPanel {
    background-color: rgba(20, 24, 39, 178);
    border: 1px solid rgba(255, 255, 255, 30);
    border-radius: 24px;
}
QFrame#tile {
    background-color: rgba(25, 30, 48, 175);
    border: 1px solid rgba(255, 255, 255, 26);
    border-radius: 16px;
}
QLabel#tileValue {
    font-size: 20px;
    font-weight: 800;
    background: transparent;
}
QLabel#tileCaption {
    color: #96a3c4;
    font-size: 11px;
    background: transparent;
}
QLabel#staleNote {
    background-color: rgba(245, 166, 35, 34);
    border: 1px solid rgba(245, 166, 35, 90);
    color: #ffc457;
    border-radius: 14px;
    padding: 10px 14px;
    font-size: 12px;
}
QLabel#hint {
    color: #8895b8;
    font-size: 13px;
    background: transparent;
}
QLabel#footerChip {
    background-color: rgba(30, 38, 68, 185);
    border: 1px solid rgba(107, 111, 255, 95);
    color: #b8c7ff;
    border-radius: 10px;
    padding: 4px 12px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#footerText {
    color: #8491b4;
    font-size: 11px;
    background: transparent;
}
QComboBox {
    background-color: rgba(24, 29, 46, 200);
    border: 1px solid rgba(255, 255, 255, 34);
    border-radius: 10px;
    padding: 5px 12px;
    min-width: 120px;
    font-weight: 600;
}
QComboBox:hover {
    border-color: rgba(107, 111, 255, 140);
}
QComboBox QAbstractItemView {
    background-color: #161a2a;
    border: 1px solid #2e3654;
    selection-background-color: #2c3559;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: rgba(130, 145, 195, 75);
    border-radius: 4px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(130, 145, 195, 130);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QMenu {
    background-color: #161a29;
    border: 1px solid #2b3350;
    border-radius: 12px;
    padding: 6px;
}
QMenu::item {
    padding: 8px 24px 8px 14px;
    border-radius: 7px;
}
QMenu::item:selected {
    background-color: #2b3354;
}
QMenu::separator {
    height: 1px;
    background: #262d47;
    margin: 4px 8px;
}
"""
