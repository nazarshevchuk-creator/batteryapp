"""Источники заряда для устройств, которые не требуют vendor-протокола.

Здесь собираются стандартные способы, которыми Linux уже умеет отдавать
батарею периферии:

* ``/sys/class/power_supply`` — то, что ядро само зарегистрировало
  (например, ``hidpp_battery_0`` для Logitech);
* BlueZ ``org.bluez.Battery1`` — почти все Bluetooth-мыши и клавиатуры;
* UPower — общий агрегатор, используется как запасной вариант.

Модуль намеренно не трогает аудиоустройства: наушники и гарнитуры
отфильтровываются до того, как попадут в интерфейс.
"""

from __future__ import annotations

import glob
import os
import re
import subprocess
import time

# ---------------------------------------------------------------------------
# Классификация устройств
# ---------------------------------------------------------------------------

KIND_LABELS = {
    "mouse": "Мышь",
    "keyboard": "Клавиатура",
    "headset": "Наушники",
    "gamepad": "Геймпад",
    "device": "Устройство",
}

AUDIO_WORDS = (
    "headset",
    "headphone",
    "earbud",
    "earphone",
    "airpods",
    "g435",
    "наушник",
    "гарнитур",
    "audio",
    "speaker",
    "звук",
)

MOUSE_WORDS = ("mouse", "мышь", "мышк", "mice", "trackball", "trackpad")
KEYBOARD_WORDS = ("keyboard", "клавиатур", "keychron", "keypad")
GAMEPAD_WORDS = ("gamepad", "controller", "joystick", "геймпад", "джойстик")


def is_audio(*texts: str | None) -> bool:
    blob = " ".join(t for t in texts if t).lower()
    return any(word in blob for word in AUDIO_WORDS)


def classify_kind(*texts: str | None) -> str:
    """Определяет тип устройства по имени, модели и иконке."""
    blob = " ".join(t for t in texts if t).lower()
    if any(word in blob for word in AUDIO_WORDS):
        return "headset"
    if any(word in blob for word in MOUSE_WORDS):
        return "mouse"
    if any(word in blob for word in KEYBOARD_WORDS):
        return "keyboard"
    if any(word in blob for word in GAMEPAD_WORDS):
        return "gamepad"
    return "device"


def kind_from_bluetooth_icon(icon: str | None) -> str | None:
    icon = (icon or "").lower()
    if icon.startswith("audio-") or "headset" in icon or "headphone" in icon:
        return "headset"
    if icon == "input-mouse":
        return "mouse"
    if icon == "input-keyboard":
        return "keyboard"
    if icon == "input-gaming":
        return "gamepad"
    return None


def kind_from_bluetooth_class(cod: int | None) -> str | None:
    """Bluetooth Class of Device для HID-периферии."""
    if not isinstance(cod, int):
        return None
    major = (cod >> 8) & 0x1F
    if major != 0x05:  # Peripheral
        return None
    minor = (cod >> 4) & 0x0F
    if minor == 0x04:  # Keyboard
        return "keyboard"
    if minor == 0x08:  # Pointing device
        return "mouse"
    if minor == 0x0C:  # Combo keyboard/pointing device
        return "keyboard"
    return None


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind, KIND_LABELS["device"])


def make_state(
    *,
    key: str,
    kind: str,
    model: str | None,
    level: int | None,
    charging: bool = False,
    online: bool = True,
    status: str = "",
    source: str,
    native: str = "",
) -> dict:
    return {
        "key": key,
        "name": kind_label(kind),
        "kind": kind,
        "level": level,
        "charging": charging,
        "online": online,
        "status": status,
        "model": model or None,
        "updated": time.time(),
        "source": source,
        "native": native,
    }


def _norm_model(model: str | None) -> str:
    return re.sub(r"[^a-z0-9а-я]+", "", (model or "").lower())


def merge_states(states: list[dict]) -> dict[str, dict]:
    """Убирает дубли из разных источников, сохраняя порядок источников.

    Один и тот же Bluetooth-девайс может быть виден и через BlueZ, и через
    sysfs/UPower. Дубли определяем по типу, нормализованному имени модели
    и близкому уровню. Два одинаковых устройства из одного источника
    (например, две одинаковые мыши) остаются отдельными карточками.
    """
    merged: dict[str, dict] = {}
    seen: dict[tuple[str, str], dict] = {}
    for state in states:
        key = state.get("key")
        if not key:
            continue
        if key in merged:
            # UPower часто знает тип точнее, чем sysfs: у HID-батареи
            # может быть только «MX Master 3» без слова «mouse».
            old = merged[key]
            if old.get("kind") == "device" and state.get("kind") in (
                "mouse",
                "keyboard",
            ):
                merged[key] = state
            continue
        model = _norm_model(state.get("model"))
        signature = (state.get("kind") or "", model)
        if model:
            other = seen.get(signature)
            if other is not None:
                same_source = other.get("source") == state.get("source")
                a, b = other.get("level"), state.get("level")
                close = (
                    isinstance(a, int)
                    and isinstance(b, int)
                    and abs(a - b) <= 3
                )
                if not same_source and close:
                    continue
            seen[signature] = state
        merged[key] = state
    return merged


# ---------------------------------------------------------------------------
# /sys/class/power_supply
# ---------------------------------------------------------------------------

POWER_SUPPLY = "/sys/class/power_supply"


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _read_int(path: str) -> int | None:
    raw = _read(path)
    try:
        return int(raw)
    except ValueError:
        return None


class SysfsSource:
    """Батареи, которые ядро уже показывает в /sys/class/power_supply."""

    name = "sysfs"

    def poll(self) -> list[dict]:
        result: list[dict] = []
        for directory in sorted(glob.glob(os.path.join(POWER_SUPPLY, "*"))):
            if _read(os.path.join(directory, "type")).lower() != "battery":
                continue
            scope = _read(os.path.join(directory, "scope")).lower()
            if scope and scope != "device":
                # Системная батарея ноутбука — не наша периферия.
                continue
            present = _read(os.path.join(directory, "present"))
            if present in ("0", "no", "false"):
                continue
            level = _read_int(os.path.join(directory, "capacity"))
            if level is None or not 0 <= level <= 100:
                continue

            base = os.path.basename(directory)
            model = _read(os.path.join(directory, "model_name"))
            vendor = _read(os.path.join(directory, "manufacturer"))
            kind = classify_kind(model, vendor, base)
            if is_audio(model, vendor, base) or kind == "headset":
                continue
            if kind not in ("mouse", "keyboard"):
                # У HID-батарей имя модели может быть просто «MX Master 3».
                # Такие устройства всё равно показываем, но только если это
                # похоже на HID-периферию, а не на телефон или ИБП.
                if not base.lower().startswith(("hidpp", "hid-")):
                    continue
                kind = "device"

            status_raw = _read(os.path.join(directory, "status")).lower()
            charging = status_raw == "charging"
            status = "заряжено" if status_raw == "full" else ""
            result.append(
                make_state(
                    key=f"power:{base}",
                    kind=kind,
                    model=model or vendor or base,
                    level=level,
                    charging=charging,
                    online=True,
                    status=status,
                    source=self.name,
                    native=directory,
                )
            )
        return result


# ---------------------------------------------------------------------------
# BlueZ (org.bluez.Battery1)
# ---------------------------------------------------------------------------

BLUEZ = "org.bluez"


class BluezSource:
    """Bluetooth-устройства, у которых BlueZ отдаёт Battery1.Percentage."""

    name = "bluez"

    def poll(self) -> list[dict]:
        try:
            from gi.repository import Gio, GLib
        except (ImportError, ValueError):
            return []

        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            reply = bus.call_sync(
                BLUEZ,
                "/",
                "org.freedesktop.DBus.ObjectManager",
                "GetManagedObjects",
                None,
                GLib.VariantType.new("(a{oa{sa{sv}}})"),
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            )
            objects = reply.unpack()[0]
        except Exception:  # noqa: BLE001 — BlueZ может быть не запущен
            return []

        result: list[dict] = []
        for path, interfaces in objects.items():
            if not isinstance(interfaces, dict):
                continue
            battery = interfaces.get("org.bluez.Battery1")
            device = interfaces.get("org.bluez.Device1")
            if not isinstance(battery, dict) or not isinstance(device, dict):
                continue

            percentage = battery.get("Percentage")
            if not isinstance(percentage, int) or not 0 <= percentage <= 100:
                continue

            name = device.get("Alias") or device.get("Name") or ""
            icon = device.get("Icon") or ""
            cod = device.get("Class")
            kind = (
                kind_from_bluetooth_icon(icon)
                or kind_from_bluetooth_class(cod)
                or classify_kind(name)
            )
            if kind not in ("mouse", "keyboard"):
                # Наушники, телефоны, часы и геймпады — не наша задача.
                continue

            address = device.get("Address") or os.path.basename(path)
            connected = device.get("Connected", True)
            result.append(
                make_state(
                    key=f"bluez:{address}",
                    kind=kind,
                    model=name or address,
                    level=percentage,
                    charging=False,
                    online=bool(connected),
                    status="" if connected else "не в сети",
                    source=self.name,
                    native=path,
                )
            )
        return result


# ---------------------------------------------------------------------------
# UPower (запасной вариант)
# ---------------------------------------------------------------------------

_UPOWER_DEVICE = re.compile(r"^Device:\s+(\S+)\s*$")
_UPOWER_TYPE = re.compile(r"^  ([a-z][a-z0-9_-]*)\s*$")


def parse_upower_dump(text: str) -> list[dict]:
    """Разбирает вывод ``upower -d`` в список состояний устройств."""
    result: list[dict] = []
    block: dict[str, str] = {}
    device_type = ""

    def flush() -> None:
        nonlocal block, device_type
        if not block:
            device_type = ""
            return
        path = block.get("Device", "")
        if not path or path.endswith("/DisplayDevice"):
            block, device_type = {}, ""
            return
        if block.get("power supply", "").lower() not in ("yes", "true", "1"):
            block, device_type = {}, ""
            return

        raw = block.get("percentage", "").rstrip("%").strip()
        try:
            level = int(float(raw))
        except ValueError:
            block, device_type = {}, ""
            return
        if not 0 <= level <= 100:
            block, device_type = {}, ""
            return

        native = block.get("native-path", "")
        model = block.get("model") or block.get("vendor") or ""
        kind = classify_kind(device_type, model, path)
        if is_audio(device_type, model, path) or kind == "headset":
            block, device_type = {}, ""
            return
        if kind not in ("mouse", "keyboard"):
            if not any(mark in native.lower() for mark in ("hidpp", "hid-")):
                block, device_type = {}, ""
                return
            kind = "device"

        state = block.get("state", "").lower()
        charging = state == "charging"
        status = "заряжено" if state in ("fully-charged", "full") else ""

        if native and os.path.basename(os.path.dirname(native)) == "power_supply":
            key = f"power:{os.path.basename(native)}"
        else:
            key = f"upower:{os.path.basename(path)}"

        result.append(
            make_state(
                key=key,
                kind=kind,
                model=model or os.path.basename(path),
                level=level,
                charging=charging,
                online=True,
                status=status,
                source="upower",
                native=native or path,
            )
        )
        block, device_type = {}, ""

    for line in text.splitlines():
        match = _UPOWER_DEVICE.match(line)
        if match:
            flush()
            block = {"Device": match.group(1)}
            device_type = ""
            continue
        if not block:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        type_match = _UPOWER_TYPE.match(line)
        if type_match and ":" not in stripped:
            device_type = type_match.group(1)
            continue
        if ":" in stripped:
            key, _, value = stripped.partition(":")
            block[key.strip()] = value.strip()
    flush()
    return result


class UPowerSource:
    """Устройства, которые UPower уже собрал из ядра и BlueZ."""

    name = "upower"

    def poll(self) -> list[dict]:
        try:
            completed = subprocess.run(
                ["upower", "-d"],
                capture_output=True,
                text=True,
                timeout=3,
                env={**os.environ, "LC_ALL": "C"},
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        if completed.returncode != 0:
            return []
        return parse_upower_dump(completed.stdout)
