"""Чтение заряда беспроводных устройств.

Vendor-драйверы:

* мышь Xenta/Attack Shark (1d57:fa60) сама присылает кадр заряда примерно
  раз в 2 секунды на vendor-коллекцию с usage page 0x000A. Ничего записывать
  в неё не нужно: только читаем.
* клавиатура ROYUAN (3151:*) умеет отдавать заряд через 2.4G-ресивер
  командой 0xF7 (feature report 64 байта). Ресивер заполняет уровень не
  сразу после включения (~10–15 с), поэтому первый опрос может вернуть 0 —
  тогда приложение опрашивает чаще.

Остальные мыши и клавиатуры приходят из стандартных источников Linux
(sysfs/BlueZ/UPower) — см. ``batteryapp/sources.py``.

Наушники (046d:0acb) здесь не поддерживаются вообще и не открываются:
у G435 чтение заряда переводит донгл в bootloader и на 0.6 с пропадает звук.
"""

from __future__ import annotations

import glob
import json
import os
import re
import select
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

from . import notify_sound, paths, resources
from .sources import (
    BluezSource,
    SysfsSource,
    UPowerSource,
    merge_states,
)
from .vendor_hid import VendorHidSource


# ---------------------------------------------------------------------------
# ioctl для HID feature reports
# ---------------------------------------------------------------------------

def _ioc(direction: int, type_: str, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord(type_) << 8) | nr


HIDIOCSFEATURE = lambda n: _ioc(3, "H", 0x06, n)  # noqa: E731
HIDIOCGFEATURE = lambda n: _ioc(3, "H", 0x07, n)  # noqa: E731


# ---------------------------------------------------------------------------
# Поиск hidraw-устройств
# ---------------------------------------------------------------------------

MOUSE_VID = 0x1D57
MOUSE_PID = 0xFA60
KEYBOARD_VID = 0x3151
# Проводные интерфейсы K86 (YC3121 / YC3123). Их появление значит, что
# клавиатура подключена кабелем и заряжается; заряд по проводу не читается.
WIRED_KEYBOARD_PIDS = {0x4015, 0x5002}


@dataclass(frozen=True)
class HidrawInfo:
    path: str
    vid: int
    pid: int
    name: str
    descriptor: bytes


def enumerate_hidraw() -> list[HidrawInfo]:
    """Все hidraw-узлы системы с VID/PID и report descriptor."""
    result: list[HidrawInfo] = []
    for syspath in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(os.path.join(syspath, "device", "uevent"), encoding="utf-8") as f:
                uevent = f.read()
            with open(os.path.join(syspath, "device", "report_descriptor"), "rb") as f:
                descriptor = f.read()
        except OSError:
            continue
        m = re.search(r"HID_ID=0003:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})", uevent)
        if not m:
            continue
        name_m = re.search(r"HID_NAME=(.*)", uevent)
        result.append(
            HidrawInfo(
                path="/dev/" + os.path.basename(syspath),
                vid=int(m.group(1), 16),
                pid=int(m.group(2), 16),
                name=name_m.group(1).strip() if name_m else "",
                descriptor=descriptor,
            )
        )
    return result


def find_mouse_nodes() -> list[HidrawInfo]:
    """Узлы мыши; первым идёт status-коллекция (usage page 0x000A)."""
    nodes = [n for n in enumerate_hidraw() if n.vid == MOUSE_VID and n.pid == MOUSE_PID]
    status = [n for n in nodes if b"\x05\x0a" in n.descriptor and b"\x85\x03" in n.descriptor]
    return status + [n for n in nodes if n not in status]


def find_keyboard_nodes() -> list[HidrawInfo]:
    """Vendor-коллекции всех клавиатур Rongyuan: usage page 0xFFFF, usage 2."""
    result = []
    for n in enumerate_hidraw():
        if n.vid != KEYBOARD_VID:
            continue
        # PID не проверяем — у ресиверов и проводных моделей он разный.
        if b"\x06\xff\xff\x09\x02" in n.descriptor:
            result.append(n)
    return result


def find_wired_keyboard() -> HidrawInfo | None:
    """Проводной интерфейс K86, если клавиатура подключена кабелем."""
    nodes = enumerate_hidraw()
    for n in nodes:
        if n.vid == KEYBOARD_VID and n.pid in WIRED_KEYBOARD_PIDS:
            return n
    receiver_pids = {
        n.pid
        for n in nodes
        if n.vid == KEYBOARD_VID
        and any(w in n.name.lower() for w in ("2.4g", "wireless", "receiver", "dongle"))
    }
    if receiver_pids:
        for n in nodes:
            if (
                n.vid == KEYBOARD_VID
                and n.pid not in receiver_pids
                and not any(w in n.name.lower() for w in ("mouse", "мышь", "мышк"))
            ):
                return n
    return None


# ---------------------------------------------------------------------------
# Последний известный заряд (переживает перезапуск и проводной режим)
# ---------------------------------------------------------------------------

LAST_KNOWN_PATH = str(paths.LAST_KNOWN_PATH)
_last_known_lock = threading.Lock()


def load_last_known() -> dict:
    try:
        with open(LAST_KNOWN_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_last_known(key: str, level: int) -> None:
    with _last_known_lock:
        data = load_last_known()
        if data.get(key) == level:
            return
        data[key] = level
        try:
            os.makedirs(os.path.dirname(LAST_KNOWN_PATH), exist_ok=True)
            tmp = LAST_KNOWN_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, LAST_KNOWN_PATH)
        except OSError:
            pass


def _short_kb_name(name: str) -> str | None:
    """«ROYUAN 2.4G Wireless Keyboard» -> «2.4G Wireless Keyboard»."""
    for prefix in ("ROYUAN ", "Rongyuan ", "ROYUAN", "Rongyuan"):
        if name.startswith(prefix):
            rest = name[len(prefix):].strip()
            return rest or None
    return name or None


# ---------------------------------------------------------------------------
# Состояние устройства
# ---------------------------------------------------------------------------

@dataclass
class DeviceState:
    key: str
    name: str
    kind: str
    level: int | None = None
    charging: bool = False
    online: bool = False
    status: str = "ожидание"
    model: str | None = None
    updated: float = 0.0

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "kind": self.kind,
            "level": self.level,
            "charging": self.charging,
            "online": self.online,
            "status": self.status,
            "model": self.model,
            "updated": self.updated,
        }


# ---------------------------------------------------------------------------
# Мышь
# ---------------------------------------------------------------------------

BATTERY_FRAMES = {0x40, 0x41, 0x43}
# Модели, у которых уровень в кадре идёт десятками, а не процентами.
TENS_CODES = {0x10, 0x85}

MOUSE_MODELS = {
    0x55: "Attack Shark X11",
    0x4E: "Attack Shark X3 Max",
    0xE5: "Attack Shark V3 Pro",
    0x10: "Attack Shark X6 / R1",
    0x07: "Attack Shark X11 SE",
    0x08: "Attack Shark X8 Pro",
    0x24: "Attack Shark V6",
    0x20: "Delux M600 Pro",
    0x30: "Delux M900 Pro",
    0x50: "Delux M900 Pro",
    0x73: "Inphic IN10R MAX",
    0x74: "Inphic IN10 MAX",
    0x66: "FURYCUBE G3",
    0x05: "FURYCUBE F1 Pro / F3",
    0x95: "Inphic In9 Pro",
    0xC2: "FURYCUBE F1",
    0xC3: "FURYCUBE G9",
    0xC9: "FURYCUBE G9 PRO",
    0x77: "FURYCUBE G11",
    0x9F: "FURYCUBE G13S",
    0x01: "Attack Shark X3 Pro",
    0x4D: "Attack Shark X3",
    0x85: "Attack Shark X6",
    0xB1: "Attack Shark X1",
    0xBE: "Attack Shark X11 Pro",
    0x02: "Attack Shark X8 SE",
    0x06: "Attack Shark X8 Plus",
    0xEA: "Attack Shark V3",
    0x0E: "Attack Shark G3 Pro",
    0x3D: "Delux M900 Mini",
    0x41: "Inphic IN6",
    0x92: "Inphic IN6 SE",
    0x42: "Inphic IN9",
    0x90: "Inphic IN9 Ultra",
    0x93: "Inphic IN10",
    0x99: "Inphic INX",
    0xBC: "MAMBASNAKE M3",
}


def parse_mouse_frame(report: bytes) -> tuple[int, int | None, bool, str] | None:
    """Разбирает кадр ``03 MM 40/41/43 ST LL``.

    Возвращает (код модели, процент, заряжается, статус) или None.
    """
    if len(report) < 5 or report[0] != 0x03 or report[2] not in BATTERY_FRAMES:
        return None
    code, state, raw = report[1], report[3], report[4]
    if state == 0x01:  # на батарее
        if raw == 0:
            return code, None, False, "уровень ещё не измерен"
        if code in TENS_CODES:
            level = raw * 10 if raw <= 10 else None
        else:
            level = raw if 1 <= raw <= 100 else None
        if level is None:
            return code, None, False, "неизвестный уровень"
        return code, level, False, ""
    if state in (0x02, 0x03):  # на кабеле/док-станции
        return code, None, True, "заряжается"
    return code, None, False, "неизвестное состояние"


class MouseReader:
    """Слушает status-коллекцию мыши и хранит подтверждённый уровень."""

    SILENT_AFTER = 6.0

    def __init__(self, debug: bool = False):
        self.debug = debug
        self._lock = threading.Lock()
        self._state = DeviceState(
            key="mouse",
            name="Мышь",
            kind="mouse",
            status="поиск донгла…",
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_frame = 0.0
        self._last_candidate: int | None = None
        self._candidate_count = 0
        last = load_last_known().get("mouse")
        self._last_level: int | None = last if isinstance(last, int) and 1 <= last <= 100 else None
        self._stable: int | None = self._last_level
        self._code: int | None = None

    # -- публичное ---------------------------------------------------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="mouse-battery", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def snapshot(self) -> dict:
        with self._lock:
            return self._state.as_dict()

    # -- внутреннее --------------------------------------------------------

    def _set(self, **kwargs) -> None:
        with self._lock:
            for k, v in kwargs.items():
                setattr(self._state, k, v)
            self._state.updated = time.time()

    def _run(self) -> None:
        while not self._stop.is_set():
            nodes = find_mouse_nodes()
            if not nodes:
                # Держим устройство в списке с последним известным зарядом.
                self._set(
                    online=False,
                    level=self._last_level,
                    charging=False,
                    status="донгл мыши не найден",
                )
                self._stop.wait(5)
                continue

            node = nodes[0]
            try:
                fd = os.open(node.path, os.O_RDONLY | os.O_NONBLOCK)
            except PermissionError:
                self._set(
                    online=False,
                    status="нет доступа к /dev/hidraw — нужно udev-правило",
                )
                self._stop.wait(5)
                continue
            except OSError as exc:
                self._set(online=False, status=f"не открыть {node.path}: {exc}")
                self._stop.wait(5)
                continue

            if self.debug:
                print(f"[mouse] слушаю {node.path}", flush=True)

            try:
                while not self._stop.is_set():
                    ready, _, _ = select.select([fd], [], [], 1.0)
                    if not ready:
                        if self._last_frame and time.monotonic() - self._last_frame > self.SILENT_AFTER:
                            self._set(online=False, status="не в сети (спит?)")
                        continue
                    try:
                        data = os.read(fd, 4096)
                    except BlockingIOError:
                        continue
                    except OSError:
                        break
                    self._handle(data)
            finally:
                os.close(fd)

            if not self._stop.is_set():
                self._stop.wait(1)

    def _handle(self, data: bytes) -> None:
        parsed = parse_mouse_frame(data)
        if parsed is None:
            return
        code, level, charging, status = parsed
        self._last_frame = time.monotonic()
        if self.debug:
            print(f"[mouse] кадр {data[:8].hex(' ')} -> код={code:#04x} level={level} charging={charging}", flush=True)

        if code != self._code:
            self._code = code
            model = MOUSE_MODELS.get(code)
            self._set(model=model)

        if charging:
            self._set(online=True, charging=True, level=self._stable, status="заряжается")
            return

        if level is None:
            self._set(online=True, charging=False, level=self._stable, status=status or "нет данных")
            return

        # Первый кадр после подключения часто врёт (100%), поэтому уровень
        # считается подтверждённым только после двух одинаковых кадров.
        if level == self._last_candidate:
            self._candidate_count += 1
        else:
            self._last_candidate = level
            self._candidate_count = 1

        if self._candidate_count >= 2:
            self._stable = level
            self._last_level = level
            save_last_known("mouse", level)
            self._set(online=True, charging=False, level=level, status="")
        else:
            self._set(online=True, charging=False, level=self._stable, status="подключение…")


# ---------------------------------------------------------------------------
# Клавиатура
# ---------------------------------------------------------------------------

@dataclass
class KbReading:
    node: HidrawInfo
    level: int | None
    online: bool
    status: str
    charging: bool = False


@dataclass
class KbDecision:
    online: bool
    level: int | None
    charging: bool
    status: str
    model: str | None
    wait: float


def decide_keyboard_state(
    readings: list[KbReading],
    wired: bool,
    last_level: int | None,
    error: str | None = None,
) -> KbDecision:
    """Собирает состояние клавиатуры из ответов ресивера и признака кабеля."""
    valid = [r for r in readings if r.level is not None]
    if valid:
        # Сначала онлайн-устройство, затем самое разряженное.
        best = min(valid, key=lambda r: (not r.online, r.level))
        is_charging = wired or best.charging or any(r.charging for r in valid)
        return KbDecision(
            online=True if is_charging else best.online,
            level=best.level,
            charging=is_charging,
            status="по кабелю" if wired else ("заряжается" if is_charging else ""),
            model=_short_kb_name(best.node.name),
            wait=2.0 if (best.online or is_charging) else 3.0,
        )

    if wired:
        # Проводной K86 заряд не отдаёт — показываем последний известный.
        return KbDecision(True, last_level, True, "по кабелю", "Attack Shark K86", 2.0)

    if readings:
        is_charging = any(r.charging for r in readings)
        online = is_charging or any(r.online for r in readings)
        # «Уровень ещё не получен» (ресивер заполняет его не сразу)
        # важнее, чем «нет данных».
        pending = [r for r in readings if r.status == "уровень ещё не получен"]
        status = (
            "заряжается"
            if is_charging
            else pending[0].status
            if pending
            else readings[0].status
        )
        return KbDecision(
            online=online,
            level=last_level,
            charging=is_charging,
            status=status,
            model=_short_kb_name(readings[0].node.name),
            wait=2.0,
        )

    if error:
        return KbDecision(False, last_level, False, error, None, 2.0)

    return KbDecision(False, last_level, False, "клавиатура не найдена", None, 3.0)


class KeyboardReader:
    """Опрашивает 2.4G-ресиверы Rongyuan командой 0xF7 (адаптивный интервал)."""

    def __init__(self, debug: bool = False):
        self.debug = debug
        self._lock = threading.Lock()
        self._state = DeviceState(
            key="keyboard",
            name="Клавиатура",
            kind="keyboard",
            status="поиск…",
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        last = load_last_known().get("keyboard")
        self._last_level: int | None = last if isinstance(last, int) and 1 <= last <= 100 else None
        self._prev_online_level: int | None = self._last_level
        self._trend_charging: bool = self._load_recent_trend_charging()
        self._last_rise_ts: float = time.monotonic() if self._trend_charging else 0.0

    def _load_recent_trend_charging(self) -> bool:
        """Восстанавливает признак зарядки по последнему скачку в истории."""
        try:
            with open(HISTORY_PATH, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        samples = data.get("keyboard")
        if not isinstance(samples, list) or len(samples) < 2:
            return False
        now = time.time()
        recent = [
            s
            for s in samples[-60:]
            if isinstance(s, dict)
            and isinstance(s.get("l"), int)
            and 1 <= s["l"] <= 100
            and isinstance(s.get("t"), (int, float))
            and now - s["t"] <= 3600
        ]
        if len(recent) < 2:
            return False
        prev_level = recent[0]["l"]
        rising = False
        for s in recent[1:]:
            lvl = s["l"]
            if lvl > prev_level:
                rising = True
            elif lvl < prev_level:
                rising = False
            prev_level = lvl
        return rising

    def _update_charging_trend(self, decision: KbDecision) -> KbDecision:
        """Определяет зарядку по росту % для прошивок ROYUAN, где байт зарядки всегда 0."""
        now = time.monotonic()
        level = decision.level
        if not decision.online:
            self._trend_charging = False
            return decision
        if isinstance(level, int) and 1 <= level <= 100:
            if self._prev_online_level is not None:
                if level > self._prev_online_level:
                    self._trend_charging = True
                    self._last_rise_ts = now
                elif level < self._prev_online_level:
                    self._trend_charging = False
            self._prev_online_level = level
        if self._trend_charging and self._last_rise_ts and now - self._last_rise_ts > 2700:
            self._trend_charging = False
        if self._trend_charging and not decision.charging:
            return KbDecision(
                online=True,
                level=decision.level,
                charging=True,
                status="заряжается",
                model=decision.model,
                wait=decision.wait,
            )
        return decision

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="keyboard-battery", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def snapshot(self) -> dict:
        with self._lock:
            return self._state.as_dict()

    def _set(self, **kwargs) -> None:
        with self._lock:
            for k, v in kwargs.items():
                setattr(self._state, k, v)
            self._state.updated = time.time()

    def _run(self) -> None:
        while not self._stop.is_set():
            nodes = find_keyboard_nodes()
            wired = find_wired_keyboard() is not None

            if not nodes and not wired:
                # Устройство не найдено, но карточку не обнуляем: показываем
                # последний известный заряд.
                self._set(
                    online=False,
                    level=self._last_level,
                    charging=False,
                    status="клавиатура не найдена",
                )
                self._stop.wait(10)
                continue

            readings: list[KbReading] = []
            error: str | None = None
            for node in nodes:
                try:
                    readings.append(self._query(node))
                except PermissionError:
                    error = "нет доступа к /dev/hidraw"
                except OSError as exc:
                    error = f"ошибка чтения: {exc}"
                except Exception as exc:  # noqa: BLE001
                    error = f"ошибка: {exc}"

            decision = self._update_charging_trend(
                decide_keyboard_state(readings, wired, self._last_level, error)
            )

            if decision.level is not None and decision.level != self._last_level:
                self._last_level = decision.level
                save_last_known("keyboard", decision.level)

            self._set(
                online=decision.online,
                level=decision.level,
                charging=decision.charging,
                status=decision.status,
            )
            if decision.model:
                self._set(model=decision.model)

            # Пока уровень не получен, опрашиваем чаще: ресивер заполняет
            # заряд клавиатуры не сразу после включения (~10–15 с).
            self._stop.wait(decision.wait)

    def _query(self, node: HidrawInfo) -> KbReading:
        fd = os.open(node.path, os.O_RDWR)
        try:
            cmd = bytearray(64)
            cmd[1] = 0xF7  # статус ресивера
            fcntl.ioctl(fd, HIDIOCSFEATURE(64), bytes(cmd), True)
            time.sleep(0.05)
            buf = bytearray(65)  # 1 байт report id + 64 байта данных
            fcntl.ioctl(fd, HIDIOCGFEATURE(65), buf, True)
        finally:
            os.close(fd)

        reply = bytes(buf)
        if self.debug:
            print(
                f"[keyboard] {node.path} ({node.name}): {reply[:10].hex(' ')}",
                flush=True,
            )

        # Проводная клавиатура отвечает закешированным identify (0x8F)
        # вместо статуса — заряда в этом ответе нет.
        if reply[1] == 0x8F:
            return KbReading(node, None, True, "нет данных (клавиатура не отдаёт заряд)")

        if reply[1] not in (0, 1):
            return KbReading(node, None, False, "неизвестный ответ клавиатуры")

        kb_battery = reply[2]
        kb_charging = len(reply) > 3 and reply[3] == 1
        kb_offline = reply[4]
        if 1 <= kb_battery <= 100:
            # Заряд есть. Если клавиатура сейчас не в сети (например,
            # работает по кабелю), показываем последний известный уровень,
            # но помечаем как offline.
            return KbReading(
                node,
                kb_battery,
                kb_offline == 0 or kb_charging,
                "заряжается" if kb_charging else "",
                charging=kb_charging,
            )
        if kb_offline == 0 or kb_charging:
            # Ресивер онлайн, но ещё не заполнил уровень (бывает сразу
            # после включения/пробуждения клавиатуры).
            return KbReading(
                node,
                None,
                True,
                "заряжается" if kb_charging else "уровень ещё не получен",
                charging=kb_charging,
            )

        return KbReading(node, None, False, "не в сети")


# ---------------------------------------------------------------------------
# История заряда (для графиков в детальном просмотре)
# ---------------------------------------------------------------------------

HISTORY_PATH = str(paths.HISTORY_PATH)
HISTORY_MAX_AGE = 6 * 3600  # храним последние 6 часов
HISTORY_MAX_POINTS = 4000
HISTORY_HEARTBEAT = 60.0  # точка раз в минуту, даже если заряд не менялся


class HistoryStore:
    """Кольцевая история замеров заряда по каждому устройству."""

    def __init__(self, path: str | None = None):
        self.path = path or HISTORY_PATH
        self._lock = threading.Lock()
        self._data: dict[str, list[dict]] = self._load()
        self._last_saved = 0.0

    def _load(self) -> dict[str, list[dict]]:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        now = time.time()
        result: dict[str, list[dict]] = {}
        for key, samples in data.items():
            if not isinstance(samples, list):
                continue
            clean = [
                s
                for s in samples
                if isinstance(s, dict)
                and isinstance(s.get("t"), (int, float))
                and s["t"] >= now - HISTORY_MAX_AGE
            ]
            if clean:
                result[key] = clean[-HISTORY_MAX_POINTS:]
        return result

    def record(self, state: dict) -> None:
        key = state.get("key")
        if not key:
            return
        now = time.time()
        sample = {
            "t": int(now),
            "l": state.get("level"),
            "o": 1 if state.get("online") else 0,
            "c": 1 if state.get("charging") else 0,
        }
        with self._lock:
            samples = self._data.setdefault(key, [])
            last = samples[-1] if samples else None
            changed = (
                last is None
                or last.get("l") != sample["l"]
                or last.get("o") != sample["o"]
                or last.get("c") != sample["c"]
            )
            if not changed and now - last["t"] < HISTORY_HEARTBEAT:
                return
            samples.append(sample)
            cutoff = now - HISTORY_MAX_AGE
            samples[:] = [s for s in samples if s["t"] >= cutoff][-HISTORY_MAX_POINTS:]
            if changed or now - self._last_saved >= 30:
                self._save_locked()
                self._last_saved = now

    def _save_locked(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def save(self) -> None:
        with self._lock:
            self._save_locked()
            self._last_saved = time.time()

    def samples(self, key: str, since: float | None = None) -> list[dict]:
        with self._lock:
            samples = list(self._data.get(key, []))
        if since is not None:
            samples = [s for s in samples if s["t"] >= since]
        return samples


# ---------------------------------------------------------------------------
# Оповещения
# ---------------------------------------------------------------------------

SETTINGS_PATH = str(paths.SETTINGS_PATH)
_settings_lock = threading.Lock()


def load_settings() -> dict:
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    with _settings_lock:
        try:
            os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
            tmp = SETTINGS_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, SETTINGS_PATH)
        except OSError:
            pass


def get_notify_threshold() -> int:
    value = load_settings().get("threshold")
    if isinstance(value, int) and 5 <= value <= 80:
        return value
    return Notifier.THRESHOLD


def set_notify_threshold(threshold: int) -> int:
    value = max(5, min(80, int(threshold)))
    Notifier.THRESHOLD = value
    Notifier.REARM = min(100, value + 5)
    settings = load_settings()
    settings["threshold"] = value
    save_settings(settings)
    return value


class Notifier:
    """Одно оповещение за цикл разряда; повторное после заряда выше порога + 5%."""

    THRESHOLD = 15
    REARM = 20

    def __init__(
        self,
        path: str | None = None,
        threshold: int | None = None,
        sender=None,
    ):
        self.path = path or str(paths.NOTIFIER_PATH)
        self._lock = threading.Lock()
        self._state = self._load()
        self._last_saved: dict = {}
        # Windows: показываем тост через иконку в трее (надёжнее winotify).
        self._sender = sender
        saved = get_notify_threshold() if threshold is None else max(5, min(80, int(threshold)))
        self.threshold = saved
        Notifier.THRESHOLD = saved
        Notifier.REARM = min(100, saved + 5)

    def set_sender(self, sender) -> None:
        """Задаёт UI-канал уведомлений (например, тост через трей)."""
        self._sender = sender

    def set_threshold(self, threshold: int) -> int:
        with self._lock:
            value = set_notify_threshold(threshold)
            self.threshold = value
            for rec in self._state.values():
                if not isinstance(rec, dict):
                    continue
                last = rec.get("last_level")
                if isinstance(last, int) and last > value:
                    rec["notified_low"] = False
            self._save()
            return value

    def _load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _send(self, title: str, body: str) -> None:
        icon = resources.icon_path()
        if sys.platform == "win32":
            if self._sender is not None:
                try:
                    if self._sender(title, body):
                        return
                except Exception:  # noqa: BLE001 — падение трея не должно ломать монитор
                    pass
            try:
                from winotify import Notification

                toast = Notification(
                    app_id="Volt",
                    title=title,
                    msg=body,
                    icon=icon,
                    duration="long",
                )
                toast.show()
            except Exception:  # noqa: BLE001 — уведомление не должно ронять монитор
                pass
            return
        try:
            subprocess.Popen(
                [
                    "notify-send",
                    "-a",
                    "Volt",
                    "-u",
                    "critical",
                    "-i",
                    icon,
                    title,
                    body,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass
        # На Linux у notify-send нет звука — добавляем свой мягкий сигнал.
        notify_sound.play()

    def send_test(self) -> None:
        """Показывает тестовое уведомление тем же путём, что и предупреждения."""
        self._send(
            "Volt: проверка уведомлений",
            "Всё работает — сюда будут приходить предупреждения о низком заряде.",
        )

    def check(self, state: dict) -> None:
        key = state.get("key")
        level = state.get("level")
        charging = bool(state.get("charging"))
        online = bool(state.get("online"))
        if not key:
            return

        with self._lock:
            threshold = getattr(self, "threshold", self.THRESHOLD)
            rearm = min(100, threshold + 5)
            rec = self._state.setdefault(key, {})
            changed = False

            if charging or (level is not None and level > rearm):
                if rec.get("notified_low"):
                    rec["notified_low"] = False
                    changed = True

            if (
                level is not None
                and online
                and level <= threshold
                and not charging
                and not rec.get("notified_low")
            ):
                name = state.get("name") or "Устройство"
                model = state.get("model")
                title = f"{name}: осталось {level}%"
                body = (
                    f"{model} · пора зарядить."
                    if model
                    else "Пора зарядить устройство."
                )
                self._send(title, body)
                rec["notified_low"] = True
                changed = True

            if rec.get("last_level") != level:
                rec["last_level"] = level
                changed = True

            if changed and self._state != self._last_saved:
                self._save()
                self._last_saved = json.loads(json.dumps(self._state))


# ---------------------------------------------------------------------------
# Общий монитор
# ---------------------------------------------------------------------------

EXTERNAL_OFFLINE_GRACE = 90.0


class Monitor:
    """Собирает состояния: vendor-драйверы + стандартные источники Linux."""

    EXTERNAL_SCAN_INTERVAL = 1.0
    EXTERNAL_OFFLINE_GRACE = EXTERNAL_OFFLINE_GRACE
    MOUSE_OFFLINE_GRACE = 2.0
    KEYBOARD_OFFLINE_GRACE = 8.0
    EXTERNAL_KEEP = 3600.0  # час показываем устройство, которое пропало

    def __init__(self, debug: bool = False, notify: bool = True, history: bool = True):
        self.mouse = MouseReader(debug=debug)
        self.keyboard = KeyboardReader(debug=debug)
        self.notifier = Notifier() if notify else None
        self.history = HistoryStore() if history else None
        self.sources = [
            SysfsSource(),
            BluezSource(),
            UPowerSource(),
            VendorHidSource(debug=debug),
        ]
        self._external: dict[str, dict] = {}
        self._external_seen: dict[str, float] = {}
        self._external_lock = threading.Lock()
        self._scan_stop = threading.Event()
        self._scan_thread: threading.Thread | None = None
        self._last_known = load_last_known()

    def start(self) -> None:
        self.mouse.start()
        self.keyboard.start()
        if self._scan_thread and self._scan_thread.is_alive():
            return
        self._scan_stop.clear()
        self._scan_thread = threading.Thread(
            target=self._scan_loop, name="battery-sources", daemon=True
        )
        self._scan_thread.start()

    def stop(self) -> None:
        self.mouse.stop()
        self.keyboard.stop()
        self._scan_stop.set()
        if self._scan_thread:
            self._scan_thread.join(timeout=3)
        if self.history is not None:
            self.history.save()

    # -- стандартные источники --------------------------------------------

    def _scan_loop(self) -> None:
        while not self._scan_stop.is_set():
            try:
                self.scan_sources()
            except Exception as exc:  # noqa: BLE001 — источник не должен ронять монитор
                if self.mouse.debug:
                    print(f"[sources] ошибка сканирования: {exc}", flush=True)
            self._scan_stop.wait(self.EXTERNAL_SCAN_INTERVAL)

    def scan_sources(self) -> None:
        """Один проход по sysfs/BlueZ/UPower."""
        states: list[dict] = []
        for source in self.sources:
            try:
                states.extend(source.poll())
            except Exception:  # noqa: BLE001
                continue

        found = merge_states(states)
        now = time.time()
        for key, state in found.items():
            level = state.get("level")
            if level is None:
                last = self._last_known.get(key)
                if isinstance(last, int) and 1 <= last <= 100:
                    state["level"] = last
            elif isinstance(level, int):
                self._last_known[key] = level
                save_last_known(key, level)

        with self._external_lock:
            for key, state in found.items():
                self._external[key] = state
                self._external_seen[key] = now
            for key in list(self._external):
                if key in found:
                    continue
                age = now - self._external_seen.get(key, now)
                if age > self.EXTERNAL_KEEP:
                    del self._external[key]
                    self._external_seen.pop(key, None)
                    continue
                state = self._external[key]
                kind = state.get("kind")
                if state.get("source") == VendorHidSource.name:
                    grace = (
                        self.MOUSE_OFFLINE_GRACE
                        if kind == "mouse"
                        else self.KEYBOARD_OFFLINE_GRACE
                        if kind == "keyboard"
                        else EXTERNAL_OFFLINE_GRACE
                    )
                else:
                    grace = EXTERNAL_OFFLINE_GRACE
                if age < grace:
                    continue
                stale = dict(state)
                stale["online"] = False
                stale["charging"] = False
                stale["status"] = "не найдено"
                stale["updated"] = now
                self._external[key] = stale

    def snapshot(self) -> dict:
        snap = {"mouse": self.mouse.snapshot(), "keyboard": self.keyboard.snapshot()}
        with self._external_lock:
            for key, state in self._external.items():
                snap[key] = dict(state)
        return snap

    def set_threshold(self, threshold: int) -> int:
        if self.notifier is not None:
            value = self.notifier.set_threshold(threshold)
        else:
            value = set_notify_threshold(threshold)
        self.tick()
        return value

    def tick(self) -> None:
        """Записывает историю и проверяет порог уведомлений."""
        for state in self.snapshot().values():
            if self.history is not None:
                self.history.record(state)
            if self.notifier:
                self.notifier.check(state)

    def tick_notifications(self) -> None:
        self.tick()


def create_monitor(
    debug: bool = False, notify: bool = True, history: bool = True
) -> "Monitor":
    """Возвращает монитор для текущей ОС."""
    if sys.platform == "win32":
        from .windows import WindowsMonitor

        return WindowsMonitor(debug=debug, notify=notify, history=history)  # type: ignore[return-value]
    return Monitor(debug=debug, notify=notify, history=history)
