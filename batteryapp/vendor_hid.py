"""Vendor HID: заряд 2.4G-мышей и клавиатур через их родной протокол.

Большинство беспроводных комплектов (MCHOSE, AJAZZ, Attack Shark и т.п.)
не отдают заряд через стандартные HID-коллекции. Их донгл понимает только
vendor-команды. Здесь собраны read-only запросы, снятые с официальных
драйверов и открытых проектов:

* MCHOSE: feature report ``0x11`` (XOR 0xFF), HUB ``0x13``/``0x06``,
  новый ``0x4D``/``0x0900``, ``gmouse`` и старый A5 ``0x83``;
* AJAZZ: status report ``0x05`` (после опроса ``0xF7``).

Модуль никогда не открывает аудиоустройства: G435 и подобные отсекаются
по VID/PID и по имени до вызова ``open_path``. Запросы только читают
состояние, настройки устройства не меняются.
"""

from __future__ import annotations

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

import glob
import hashlib
import os
import re
import select
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

try:  # hidapi: на Windows обязателен, на Linux используем прямое чтение /dev/hidraw
    import hid  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover — зависит от окружения
    hid = None  # type: ignore[assignment]

from .logging_util import log
from .sources import classify_kind, is_audio, make_state

# ---------------------------------------------------------------------------
# Идентификаторы
# ---------------------------------------------------------------------------

# Logitech G435: чтение батареи переводит донгл в bootloader и рвёт звук.
AUDIO_IDS = {(0x046D, 0x0ACB)}

# Xenta / Attack Shark читает отдельный драйвер в core.py, здесь не трогаем.
SKIP_VIDS = {0x1D57}

MCHOSE_VIDS = {0x3837, 0x5253, 0x2023, 0x41E4, 0xA8A4, 0xA8A5}
AJAZZ_VIDS = {0x248A, 0x249A, 0x3554, 0x25A7}
COMPX_KEYBOARD_ID = (0x3554, 0xFA09)
XCTECH_MOUSE_ID = (0x249A, 0x5C2F)

# Некоторые ревизии донглов идут с незнакомым VID, но имя производителя
# остаётся прежним. Это спасает, когда база VID/PID отстаёт от железа.
MCHOSE_WORDS = ("mchose", "maicong", "迈从")
AJAZZ_WORDS = ("ajazz", "黑爵")
WIRELESS_WORDS = ("2.4g", "2.4 g", "wireless", "receiver", "dongle", "беспровод")
# SONiX VID 0x3151 делят клавиатуры ROYUAN и мыши AJAZZ. Берём только
# известные PID мышей, чтобы не мешать драйверу клавиатуры.
AJAZZ_3151_PIDS = {0x4026, 0x4027, 0x4028, 0x5007, 0x5008}

MCHOSE_KEYBOARD_PIDS = {0x2001}  # G87 и родственные Compx-клавиатуры

MODEL_NAMES = {
    (0x3837, 0x1018): "MCHOSE A5 V3 Ultra+",
    (0x3837, 0x100B): "MCHOSE A7 V2 Ultra",
    (0x3837, 0x4019): "MCHOSE A7 V2 Ultra",
    (0x3837, 0x4011): "MCHOSE A7e",
    (0x3837, 0x4012): "MCHOSE A7e",
    (0x3837, 0x4013): "MCHOSE A7e",
    (0x3837, 0x4042): "MCHOSE G3 V2 Pro",
    (0x3837, 0x418C): "MCHOSE G3 V2",
    (0x3837, 0x4033): "MCHOSE A7 V3 Ultra+",
    (0x5253, 0x1020): "MCHOSE L7 Ultra",
    (0x5253, 0x00B1): "MCHOSE L7 Ultra",
    (0x5253, 0x1021): "MCHOSE A7",
    (0x41E4, 0x2001): "MCHOSE G87",
    (0xA8A5, 0x2255): "MCHOSE G3 A",
}


@dataclass
class Reading:
    """Декодированный ответ устройства или ресивера."""

    level: int | None
    charging: bool = False
    status: str = ""
    protocol: str = ""
    model: str | None = None
    online: bool = True


# ---------------------------------------------------------------------------
# Разбор кадров (чистые функции — их удобно проверять тестами)
# ---------------------------------------------------------------------------

def _xor_ff(data: bytes) -> bytes:
    return bytes(byte ^ 0xFF for byte in data)


def _plausible(level: int | None) -> bool:
    return isinstance(level, int) and 1 <= level <= 100


def parse_mchose_native11(frame: bytes) -> Reading | None:
    """Ответ на feature report ``0x11`` (XOR-обфускация).

    Раскладка у разных прошивок слегка гуляет, поэтому после команды
    ``0x06`` проверяем несколько позиций байта заряда. Значение обязано
    быть 1..100, а следующий байт — статусом зарядки 0/1/2.
    """
    if len(frame) < 13:
        return None
    data = frame[1:] if frame[0] == 0x11 else frame
    if len(data) < 12:
        return None
    payload = _xor_ff(data)
    if payload[0] != 0x06:
        return None

    vid = payload[1] | (payload[2] << 8)
    if vid in (0, 0xFFFF):
        return None

    flags = payload[9]
    if (flags & 0x07) in (6, 7):  # мышь спит или выключена
        return None

    for index in (10, 9, 11, 13):
        if index + 1 >= len(payload):
            continue
        level = payload[index]
        charge = payload[index + 1]
        if _plausible(level) and charge in (0, 1, 2):
            return Reading(
                level=level,
                charging=charge == 1,
                status="заряжается" if charge == 1 else "",
                protocol="mchose-0x11",
            )
    return None


def parse_mchose_hub(frame: bytes, report_id: int) -> Reading | None:
    """Ответ HUB-протокола MCHOSE (``0x13`` для 2.4G, ``0x06`` для провода)."""
    if len(frame) < 6:
        return None
    if frame[0] == report_id:
        data = frame[1:]
    elif frame[0] in (0x0A, 0x4A):
        data = frame
    else:
        return None

    # A5 V3 / G87: 13 4a 01 00 02 34 01 ... <sum>
    if len(data) >= 6 and data[0] == 0x4A and data[1] == 0x01 and data[3] == 0x02:
        level = data[4]
        charge = data[5]
        if charge in (0x10, 0x11):
            return Reading(
                level=None if level >= 100 or not _plausible(level) else level,
                charging=True,
                status="заряжается",
                protocol=f"mchose-hub{report_id:02x}",
            )
        if _plausible(level) and charge != 0xFF:
            return Reading(
                level=level,
                charging=charge == 1,
                status="заряжается" if charge == 1 else "",
                protocol=f"mchose-hub{report_id:02x}",
            )

    # Старый web-HUB: command=10, type=5, затем процент и упакованный статус.
    for space in (3, 0):
        for start in range(len(frame)):
            if frame[start] != 10:
                continue
            type_index = start + 1 + space
            if type_index + 2 >= len(frame) or frame[type_index] != 5:
                continue
            level = frame[type_index + 1]
            packed = frame[type_index + 2]
            if _plausible(level) and packed != 0xFF:
                return Reading(
                    level=level,
                    charging=(packed >> 4) == 1,
                    status="заряжается" if (packed >> 4) == 1 else "",
                    protocol=f"mchose-hub{report_id:02x}",
                )

    # Некоторые прошивки кладут значения по фиксированному смещению.
    bases = (0, 1, 6, 7) if report_id == 0x13 else (6, 7, 0, 1)
    for base in bases:
        if len(data) < base + 2:
            continue
        level = data[base]
        packed = data[base + 1]
        if _plausible(level) and packed != 0xFF and (packed & 0x0F) <= 2:
            return Reading(
                level=level,
                charging=(packed >> 4) == 1,
                status="заряжается" if (packed >> 4) == 1 else "",
                protocol=f"mchose-hub{report_id:02x}",
            )
    return None


def parse_mchose_newmouse(frame: bytes) -> Reading | None:
    """Ответ нового SDK ``0x4D`` / команда ``0x0900``."""
    if len(frame) < 22 or frame[0] != 0x4D:
        return None
    body = frame[1:]
    if body[3] != 0x00 or body[4] != 0x09:
        return None
    payload = body[7:]
    if len(payload) < 14:
        return None
    mouse_vid = payload[0] | (payload[1] << 8)
    mouse_pid = payload[2] | (payload[3] << 8)
    if mouse_vid in (0, 0xFFFF) or mouse_pid in (0, 0xFFFF):
        return None
    level = payload[12]
    charge = payload[11]
    if not _plausible(level):
        return None
    return Reading(
        level=level,
        charging=charge == 1,
        status="заряжается" if charge == 1 else "",
        protocol="mchose-0x4d",
    )


def parse_mchose_notification(frame: bytes) -> Reading | None:
    """Уведомление ``0x0600`` того же SDK (мышь сама присылает заряд)."""
    if len(frame) < 22 or frame[0] != 0x4D:
        return None
    body = frame[1:]
    if body[3] != 0x00 or body[4] != 0x06:
        return None
    payload = body[7:]
    if len(payload) < 13 or not (payload[0] & 0x02):
        return None
    level = payload[3]
    if not _plausible(level):
        return None
    return Reading(level=level, protocol="mchose-0x0600")


def parse_mchose_gmouse(frame: bytes) -> Reading | None:
    """Ответ ``gmouse``: ``aa 30 ...``, заряд на смещении +8."""
    if len(frame) >= 2 and frame[0] == 0xAA and frame[1] == 0x30:
        offset = 0
    elif len(frame) >= 3 and frame[1] == 0xAA and frame[2] == 0x30:
        offset = 1
    else:
        return None
    if len(frame) < offset + 10:
        return None
    level = frame[offset + 8]
    charge = frame[offset + 9]
    if not _plausible(level) or charge == 0xFF:
        return None
    return Reading(
        level=level,
        charging=charge == 1,
        status="заряжается" if charge == 1 else "",
        protocol="mchose-gmouse",
    )


def parse_mchose_a5(frame: bytes) -> Reading | None:
    """Старый A5/AX5: процент в байте 8, статус в байте 7."""
    if len(frame) < 9:
        return None
    charge = frame[7]
    level = frame[8]
    if not _plausible(level) or charge == 0xFF:
        return None
    return Reading(
        level=level,
        charging=charge == 1,
        status="заряжается" if charge == 1 else "",
        protocol="mchose-a5",
    )


def parse_ajazz_status(frame: bytes) -> Reading | None:
    """Статус AJAZZ: ``05 00 00 <percent> 01 01 01 02``.

    После переподключения донгл может отдать мусор вида
    ``05 ad 04 01 ...`` — байты 1 и 2 обязаны быть нулями.

    У парных донглов (клавиатура + мышь) встречается общий кадр
    ``05 01 00 <pct> .. 00 01 .. 02 .. 00``: его принимаем только когда
    все флаги говорят, что мышь на связи.
    """
    if len(frame) < 4:
        return None
    if (
        frame[0] == 0x05
        and len(frame) >= 10
        and frame[1] <= 1
        and frame[4] <= 1
        and frame[5] <= 1
        and frame[6] <= 1
        and frame[7] in (2, 3)
        and frame[9] <= 1
    ):
        if frame[1] != 1 or frame[5] != 0 or frame[6] != 1 or frame[9] != 0:
            return None
        level = frame[3]
        if _plausible(level):
            charging = frame[4] == 1
            return Reading(
                level=level,
                charging=charging,
                status="заряжается" if charging else "",
                protocol="ajazz-0x05-shared",
            )
        return None

    index = 3 if frame[0] == 0x05 else 2
    if len(frame) <= index:
        return None
    if any(frame[1:index]):
        return None
    level = frame[index]
    if not _plausible(level):
        return None
    charging = (
        len(frame) > index + 4
        and frame[index + 4] in (2, 3)
        and frame[index + 1] == 1
        and frame[index + 2] == 0
    )
    return Reading(
        level=level,
        charging=charging,
        status="заряжается" if charging else "",
        protocol="ajazz-0x05",
    )


def parse_ajazz_modern(frame: bytes) -> Reading | None:
    """AJ139 Pro ревизии 2: ответ на output-запрос ``00 10``.

    В ответе ``00 10 00 01 0B 'M129' ...`` заряд лежит в байте 14,
    флаг зарядки — в байте 13. Модель M129 обязательна: VID/PID у разных
    мышей общие, без неё легко принять чужой ответ за батарею.
    """
    if len(frame) < 14:
        return None
    if frame[0] == 0x00 and frame[1] == 0x10:
        body = frame[1:]
    elif frame[0] == 0x10:
        body = frame
    else:
        return None
    if len(body) < 14 or body[1] != 0x00 or body[2] != 0x01 or body[3] < 11:
        return None
    if body[4:8] != b"M129":
        return None
    charge = body[12]
    level = body[13]
    if level == 0xFF:  # зарядка без достоверного процента
        if charge != 0:
            return Reading(
                level=None,
                charging=True,
                status="заряжается",
                protocol="ajazz-0x10",
            )
        return None
    if not _plausible(level):
        return None
    return Reading(
        level=level,
        charging=charge != 0,
        status="заряжается" if charge else "",
        protocol="ajazz-0x10",
    )


def parse_ajazz_event(frame: bytes) -> Reading | None:
    """Событие ``00 C0 <link> <level> <flag>`` или ``C0 <link> <level> <flag>``."""
    if len(frame) >= 5 and frame[0] == 0x00 and frame[1] == 0xC0:
        body = frame[1:]
    elif len(frame) >= 4 and frame[0] == 0xC0:
        body = frame
    else:
        return None
    level = body[2]
    charge = body[3]
    if body[1] == 0x00:
        if charge == 0x01:
            return Reading(
                level=level if _plausible(level) else None,
                charging=True,
                online=True,
                status="заряжается",
                protocol="ajazz-0xc0",
            )
        return Reading(
            level=None,
            online=False,
            status="мышь отключена",
            protocol="ajazz-0xc0",
        )
    if body[1] != 0x01:
        return None
    if level == 0xFF:
        if charge != 0:
            return Reading(
                level=None,
                charging=True,
                status="заряжается",
                protocol="ajazz-0xc0",
            )
        return None
    if not _plausible(level):
        return None
    return Reading(
        level=level,
        charging=charge != 0,
        status="заряжается" if charge else "",
        protocol="ajazz-0xc0",
    )


def parse_ajazz_legacy(frame: bytes) -> Reading | None:
    """AJ139 Pro ревизии 1: 17-байтовый ответ на команду ``04``.

    Ответ ``09 04 00 00 00 02 <pct> <charge> ... <sum>``, сумма всех
    17 байт по модулю 256 равна ``0x55``.
    """
    if len(frame) < 17:
        return None
    if frame[0] != 0x09 or frame[1] != 0x04:
        return None
    if frame[2] != 0x00 or frame[3] != 0x00 or frame[4] != 0x00:
        return None
    if frame[5] != 0x02:
        return None
    if (sum(frame) & 0xFF) != 0x55:
        return None
    level = frame[6]
    charge = frame[7]
    if not _plausible(level) or charge > 1:
        return None
    return Reading(
        level=level,
        charging=charge == 1,
        status="заряжается" if charge else "",
        protocol="ajazz-aj139-legacy",
    )


def parse_compx_battery(frame: bytes) -> Reading | None:
    """Compx 20-byte battery reply from shared ``3554:FA09`` receivers."""
    if len(frame) < 20 or frame[0] != 0x13 or (frame[1] & 0x7F) != 0x4A:
        return None
    if (sum(frame[:19]) & 0xFF) != frame[19]:
        return None
    level, state = frame[5], frame[6]
    if state in (0x00, 0xFF) or (level == 0 and state not in (0x10, 0x11)):
        return Reading(
            level=None,
            charging=False,
            status="не в сети",
            protocol="compx-0x13",
            model="Compx 2.4G keyboard receiver",
            online=False,
        )
    if not 1 <= level <= 100 or state not in (0x01, 0x02, 0x10, 0x11):
        return None
    charging = state in (0x10, 0x11)
    status = "заряжается" if charging else ("заряжено" if state == 0x02 else "")
    return Reading(
        level=None if charging else level,
        charging=charging,
        status=status,
        protocol="compx-0x13",
        model="Compx 2.4G keyboard receiver",
    )


def parse_xctech_battery(frame: bytes) -> Reading | None:
    """Parse the 32-byte 0x10 reply, including the receiver's offline states."""
    if len(frame) == 33 and frame[0] == 0:
        frame = frame[1:]
    if len(frame) != 32 or frame[0] != 0x10:
        return None

    device_id = frame[4:8]
    if device_id == bytes(4):
        model = "2.4G mouse"
    elif (
        0x41 <= device_id[0] <= 0x5A
        and all(
            0x41 <= byte <= 0x5A or 0x30 <= byte <= 0x39
            for byte in device_id[1:]
        )
    ):
        model = f"2.4G mouse {device_id.decode('ascii')}"
    else:
        model = None

    if frame[1] == 2:
        if (
            frame[2:4] == b"\x01\x0b"
            and frame[12] in (1, 2)
            and (sum(frame[4:31]) & 0xFF) == frame[31]
        ):
            charging = frame[12] == 1
            level = frame[13]
            return Reading(
                level=level if 0 <= level <= 100 else None,
                charging=charging,
                status="заряжается" if charging else "заряжена",
                protocol="xctech-0x10",
                model=model or "2.4G mouse",
                online=True,
            )
        return Reading(
            level=None,
            status="мышь отключена",
            protocol="xctech-0x10",
            model=model or "2.4G mouse",
            online=False,
        )
    if (
        frame[:4] != b"\x10\x00\x01\x0b"
        or frame[12] not in (0, 1, 2)
        or (sum(frame[4:31]) & 0xFF) != frame[31]
    ):
        return None

    level = frame[13]
    charging = frame[12] == 1
    if frame[14] == 0:
        if frame[12] in (1, 2):
            return Reading(
                level=level if 0 <= level <= 100 else None,
                charging=charging,
                status="заряжается" if charging else "заряжена",
                protocol="xctech-0x10",
                model=model or "2.4G mouse",
                online=True,
            )
        return Reading(
            level=None,
            status="мышь отключена",
            protocol="xctech-0x10",
            model=model,
            online=False,
        )
    if frame[14] != 1:
        return None
    if model is None:
        return None

    if level == 0xFF and charging:
        return Reading(
            level=None,
            charging=True,
            status="заряжается",
            protocol="xctech-0x10",
            model=model,
        )
    if not 0 <= level <= 100:
        return None
    status = "заряжается" if charging else "заряжена" if frame[12] == 2 else ""
    return Reading(
        level=level,
        charging=charging,
        status=status,
        protocol="xctech-0x10",
        model=model,
    )


# ---------------------------------------------------------------------------
# Linux /dev/hidraw backend (не отвязывает драйвер ядра в отличие от libusb)
# ---------------------------------------------------------------------------

def _ioc(direction: int, type_: str, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord(type_) << 8) | nr


HIDIOCSFEATURE = lambda n: _ioc(3, "H", 0x06, n)  # noqa: E731
HIDIOCGFEATURE = lambda n: _ioc(3, "H", 0x07, n)  # noqa: E731


def _parse_top_level_usage(descriptor: bytes) -> tuple[int, int]:
    """Извлекает (usage_page, usage) первой top-level коллекции из HID descriptor."""
    usage_page = 0
    usage = 0
    i = 0
    n = len(descriptor)
    while i < n:
        b = descriptor[i]
        if b == 0xFE:  # long item
            if i + 1 >= n:
                break
            size = descriptor[i + 1]
            i += 3 + size
            continue
        size = b & 0x03
        if size == 3:
            size = 4
        tag = b & 0xFC
        val = int.from_bytes(descriptor[i + 1 : i + 1 + size], "little") if size else 0
        if tag == 0x04:  # Usage Page (Global)
            usage_page = val
        elif tag == 0x08 and usage == 0:  # Usage (Local)
            usage = val
        elif tag == 0xA0:  # Collection (Main)
            return usage_page, usage
        i += 1 + size
    return usage_page, usage


def _read_sysfs_line(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _enumerate_linux_hidraw() -> list[dict]:
    """Перечисляет /dev/hidraw* с usage_page, usage и interface_number из sysfs."""
    result: list[dict] = []
    for syspath in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        dev_dir = os.path.join(syspath, "device")
        try:
            with open(os.path.join(dev_dir, "uevent"), encoding="utf-8", errors="replace") as f:
                uevent = f.read()
            with open(os.path.join(dev_dir, "report_descriptor"), "rb") as f:
                descriptor = f.read()
        except OSError:
            continue

        m = re.search(r"HID_ID=[0-9A-Fa-f]{4}:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})", uevent)
        if not m:
            continue
        vid = int(m.group(1), 16)
        pid = int(m.group(2), 16)
        name_m = re.search(r"HID_NAME=(.*)", uevent)
        uniq_m = re.search(r"HID_UNIQ=(.*)", uevent)
        hid_name = name_m.group(1).strip() if name_m else ""
        serial = uniq_m.group(1).strip() if uniq_m else ""

        real_dev = os.path.realpath(dev_dir)
        iface_dir = os.path.dirname(real_dev)
        usb_dir = os.path.dirname(iface_dir)
        iface_num = -1
        iface_str = _read_sysfs_line(os.path.join(iface_dir, "bInterfaceNumber"))
        if iface_str:
            try:
                iface_num = int(iface_str, 16)
            except ValueError:
                pass
        else:
            phys_m = re.search(r"HID_PHYS=.*/input(\d+)", uevent)
            if phys_m:
                iface_num = int(phys_m.group(1))

        manufacturer = _read_sysfs_line(os.path.join(usb_dir, "manufacturer"))
        product = _read_sysfs_line(os.path.join(usb_dir, "product"))
        if not serial:
            serial = _read_sysfs_line(os.path.join(usb_dir, "serial"))
        if not product:
            if manufacturer and hid_name.lower().startswith(manufacturer.lower() + " "):
                product = hid_name[len(manufacturer) :].strip()
            else:
                product = hid_name

        usage_page, usage = _parse_top_level_usage(descriptor)
        dev_node = "/dev/" + os.path.basename(syspath)
        result.append(
            {
                "path": dev_node.encode("utf-8"),
                "vendor_id": vid,
                "product_id": pid,
                "serial_number": serial,
                "manufacturer_string": manufacturer,
                "product_string": product,
                "usage_page": usage_page,
                "usage": usage,
                "interface_number": iface_num,
            }
        )
    return result


class _LinuxHidrawDevice:
    """Обёртка над /dev/hidraw* с интерфейсом hid.device()."""

    def __init__(self) -> None:
        self._fd: int | None = None

    def open_path(self, path: bytes | str) -> None:
        if isinstance(path, bytes):
            path = path.decode("utf-8", "replace")
        self._fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def send_feature_report(self, data: bytes | bytearray) -> int:
        if self._fd is None or fcntl is None:
            return -1
        buf = bytearray(data)
        fcntl.ioctl(self._fd, HIDIOCSFEATURE(len(buf)), buf, True)
        return len(buf)

    def get_feature_report(self, report_id: int, length: int) -> bytes:
        if self._fd is None or fcntl is None:
            return b""
        buf = bytearray(length)
        buf[0] = report_id & 0xFF
        fcntl.ioctl(self._fd, HIDIOCGFEATURE(length), buf, True)
        return bytes(buf)

    def write(self, data: bytes | bytearray) -> int:
        if self._fd is None:
            return -1
        payload = bytes(data)
        try:
            return os.write(self._fd, payload)
        except OSError:
            # Если репорт без report ID, а буфер начинается с 0x00, пробуем без ведущего нуля.
            if len(payload) > 1 and payload[0] == 0:
                return os.write(self._fd, payload[1:])
            raise

    def read(self, length: int, timeout_ms: int = 250) -> bytes:
        if self._fd is None:
            return b""
        ready, _, _ = select.select([self._fd], [], [], max(0.0, timeout_ms / 1000.0))
        if not ready:
            return b""
        try:
            return os.read(self._fd, length)
        except BlockingIOError:
            return b""

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None


def _enumerate_hid_devices() -> list[dict]:
    real_hid = sys.modules.get("hid")
    if (
        sys.platform.startswith("linux")
        and (hid is None or hid is real_hid)
        and os.path.isdir("/sys/class/hidraw")
    ):
        nodes = _enumerate_linux_hidraw()
        if nodes or hid is None:
            return nodes
    if hid is None:
        return []
    return list(hid.enumerate())


def _open_hid_device(path: bytes | str):
    if isinstance(path, (bytes, str)):
        path_str = path.decode("utf-8", "replace") if isinstance(path, bytes) else path
        if sys.platform.startswith("linux") and path_str.startswith("/dev/hidraw"):
            dev = _LinuxHidrawDevice()
            dev.open_path(path_str)
            return dev
    if hid is None:
        raise RuntimeError("модуль hid недоступен")
    dev = hid.device()
    dev.open_path(path)
    return dev


# ---------------------------------------------------------------------------
# Запросы к устройству
# ---------------------------------------------------------------------------

def _send_feature(dev, data: bytes) -> bool:
    try:
        return int(dev.send_feature_report(bytes(data))) >= 0
    except Exception:  # noqa: BLE001 — устройство могло уйти в сон
        return False


def _get_feature(dev, report_id: int, length: int = 65) -> bytes:
    try:
        return bytes(dev.get_feature_report(report_id, length))
    except Exception:  # noqa: BLE001
        return b""


def _read(dev, length: int = 65, timeout_ms: int = 250) -> bytes:
    try:
        return bytes(dev.read(length, timeout_ms))
    except Exception:  # noqa: BLE001
        return b""


def _write(dev, data: bytes) -> bool:
    try:
        return int(dev.write(bytes(data))) > 0
    except Exception:  # noqa: BLE001
        return False


def read_mchose_native11(dev) -> Reading | None:
    # Размер обязан совпадать с тем, что принял send_feature_report: на
    # Windows GET_FEATURE с чужим размером часто просто возвращает ошибку.
    for size in (21, 65):
        query = bytearray([0xFF] * size)
        query[0] = 0x11
        query[1] = 0x06 ^ 0xFF

        if _send_feature(dev, query):
            time.sleep(0.25)
            reading = parse_mchose_native11(_get_feature(dev, 0x11, size))
            if reading is not None:
                return reading
            time.sleep(1.6)
            reading = parse_mchose_native11(_get_feature(dev, 0x11, size))
            if reading is not None:
                return reading

        # На части прошивок 0x11 — output report, ответ приходит input-ом.
        if _write(dev, query):
            deadline = time.monotonic() + 1.2
            while time.monotonic() < deadline:
                reading = parse_mchose_native11(_read(dev, 65, 250))
                if reading is not None:
                    return reading
    return None


def read_mchose_hub(dev, report_id: int) -> Reading | None:
    for size in (21, 65, 20, 64):
        query = bytearray(size)
        query[0] = report_id
        if report_id == 0x13:
            query[1] = 0x4A
            query[2] = 0x01
        else:
            query[1] = 0x87
            if size > 6:
                query[4] = 0x01
                query[6] = 0x02

        if _send_feature(dev, query):
            time.sleep(0.12)
            reading = parse_mchose_hub(_get_feature(dev, report_id, size), report_id)
            if reading is not None:
                return reading
            # Ответ иногда приходит отдельным input-отчётом.
            deadline = time.monotonic() + 0.6
            while time.monotonic() < deadline:
                reading = parse_mchose_hub(_read(dev, 65, 200), report_id)
                if reading is not None:
                    return reading

        # Часть ресиверов принимает команду как output report, а ответ
        # присылает обычным input report.
        if not _write(dev, query):
            continue
        deadline = time.monotonic() + 1.2
        while time.monotonic() < deadline:
            reading = parse_mchose_hub(_read(dev, 65, 250), report_id)
            if reading is not None:
                return reading
    return None


def read_mchose_newmouse(dev) -> Reading | None:
    for size in (65, 64):
        packet = bytearray(size)
        packet[0] = 0x4D
        packet[1] = 0x01
        packet[2] = 0x01
        packet[3] = 0x00
        packet[4] = 0x00  # 0x0900 little-endian
        packet[5] = 0x09
        packet[6] = 0x00
        packet[7] = 0x00
        checksum = 0
        for byte in packet[2:8]:
            checksum ^= byte
        packet[8] = checksum

        if not _write(dev, packet):
            continue
        deadline = time.monotonic() + 1.8
        while time.monotonic() < deadline:
            frame = _read(dev, 128, 300)
            if not frame:
                continue
            reading = parse_mchose_newmouse(frame) or parse_mchose_notification(frame)
            if reading is not None:
                return reading
    return None


def read_mchose_gmouse(dev) -> Reading | None:
    packet = bytearray(65)
    packet[1:9] = b"\x55\x30\xa5\x0b\x2e\x01\x01\x01"
    if not _write(dev, packet):
        return None
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        reading = parse_mchose_gmouse(_read(dev, 65, 300))
        if reading is not None:
            return reading
    return None


def read_mchose_a5(dev) -> Reading | None:
    query = bytearray(65)
    query[3] = 0x02
    query[4] = 0x02
    query[6] = 0x83
    if not _send_feature(dev, query):
        return None
    time.sleep(0.06)
    return parse_mchose_a5(_get_feature(dev, 0x00, 65))


def read_ajazz(dev) -> Reading | None:
    lengths = (65, 67, 64, 33)

    # Сначала пассивно: некоторые прошивки уже держат статус готовым.
    for length in lengths:
        for report_id in (0x05, 0x00):
            reading = parse_ajazz_status(_get_feature(dev, report_id, length))
            if reading is not None:
                return reading

    # Затем heartbeat 0xF7, как это делает официальный драйвер.
    for length in lengths:
        poll = bytearray(length)
        poll[0] = 0x00
        poll[1] = 0xF7
        if not _send_feature(dev, poll):
            continue
        time.sleep(0.05)
        for report_id in (0x05, 0x00):
            reading = parse_ajazz_status(_get_feature(dev, report_id, length))
            if reading is not None:
                return reading
    return None


def read_ajazz_modern(dev) -> Reading | None:
    """AJ139 Pro ревизии 2: output ``00 10`` и чтение input-отчётов."""
    for length in (65, 33):
        packet = bytearray(length)
        packet[1] = 0x10
        if not _write(dev, packet):
            continue
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            frame = _read(dev, length, 250)
            if not frame:
                continue
            reading = parse_ajazz_modern(frame) or parse_ajazz_event(frame)
            if reading is not None:
                return reading
    return None


def read_ajazz_legacy(feature_dev, input_dev) -> Reading | None:
    """AJ139 Pro ревизии 1: запрос в feature-интерфейс, ответ в input."""
    query = bytearray(17)
    query[0] = 0x08
    query[1] = 0x04
    checksum = (0x55 - sum(query[:16])) & 0xFF
    query[16] = checksum
    if not _send_feature(feature_dev, query):
        return None
    deadline = time.monotonic() + 0.8
    while time.monotonic() < deadline:
        reading = parse_ajazz_legacy(_read(input_dev, 17, 100))
        if reading is not None:
            return reading
    return None


def read_compx_battery(dev) -> Reading | None:
    """Read battery from the shared Compx keyboard receiver."""
    query = bytearray(20)
    query[0:2] = b"\x13\x4a"
    query[19] = sum(query[:19]) & 0xFF
    for attempt in range(2):
        if _write(dev, query):
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                reading = parse_compx_battery(_read(dev, 20, 200))
                if reading is not None:
                    return reading
        if attempt == 0:
            time.sleep(0.2)
    return None


def read_xctech_battery(dev, trace: list[str] | None = None) -> Reading | None:
    """Read battery from an XCTECH mouse receiver via its 33-byte endpoint."""
    query = bytearray(33)
    query[1] = 0x10
    offline_reading: Reading | None = None
    for attempt in range(2):
        try:
            written = int(dev.write(bytes(query)))
        except Exception as exc:  # noqa: BLE001 — surfaced in diagnose.txt
            written = 0
            if trace is not None:
                trace.append(f"tx#{attempt + 1} error={type(exc).__name__}: {exc}")
        if written >= len(query) - 1 and written > 0:
            if trace is not None:
                trace.append(f"tx#{attempt + 1}={written}/33")
            deadline = time.monotonic() + 0.6
            while time.monotonic() < deadline:
                frame = _read(dev, 33, 200)
                if frame and trace is not None and len(trace) < 6:
                    trace.append(f"rx({len(frame)})={frame[:16].hex()}")
                reading = parse_xctech_battery(frame) or parse_ajazz_event(frame)
                if reading is not None:
                    if trace is not None:
                        trace.append(
                            f"decoded={reading.model} level={reading.level} "
                            f"charging={reading.charging} online={reading.online}"
                        )
                    if reading.online:
                        return reading
                    offline_reading = reading
                    break
                if frame and trace is not None and len(trace) < 6:
                    trace.append("rx=unrecognized")
        elif trace is not None:
            trace.append(f"tx#{attempt + 1}={written}/33")
        if attempt == 0:
            time.sleep(0.2)
    return offline_reading


# ---------------------------------------------------------------------------
# Определение типа устройства
# ---------------------------------------------------------------------------

def _device_key(info: dict) -> str:
    # HID paths can change when a receiver re-enumerates after a channel switch.
    # Prefer the same stable identity used to group its interfaces.
    raw = (
        info.get("serial_number")
        or info.get("product_string")
        or info.get("path")
        or ""
    )
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    digest = hashlib.sha1(str(raw).encode("utf-8", "replace")).hexdigest()[:16]
    return f"vendor:{int(info.get('vendor_id') or 0):04x}:{int(info.get('product_id') or 0):04x}:{digest}"


def _decode(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value or "")


def _product(info: dict) -> str:
    return _decode(info.get("product_string")).strip()


def _text(info: dict) -> str:
    return (
        _product(info) + " " + _decode(info.get("manufacturer_string")).strip()
    ).strip()


def _brand(info: dict) -> str | None:
    """Определяет бренд по VID/PID, а если база отстала — по имени."""
    vid = int(info.get("vendor_id") or 0)
    pid = int(info.get("product_id") or 0)
    if (vid, pid) == COMPX_KEYBOARD_ID:
        return "compx"
    if (vid, pid) == XCTECH_MOUSE_ID:
        return "xctech"
    if vid in MCHOSE_VIDS:
        return "mchose"
    if vid in AJAZZ_VIDS:
        return "ajazz"
    if vid == 0x3151 and pid in AJAZZ_3151_PIDS:
        return "ajazz"

    text = _text(info).lower()
    if any(word in text for word in MCHOSE_WORDS):
        return "mchose"
    if any(word in text for word in AJAZZ_WORDS):
        return "ajazz"
    return None


def _is_known_vendor(info: dict) -> bool:
    vid = int(info.get("vendor_id") or 0)
    pid = int(info.get("product_id") or 0)
    if (vid, pid) in AUDIO_IDS or vid in SKIP_VIDS:
        return False
    return _brand(info) is not None


def _looks_generic_wireless(info: dict) -> bool:
    """Незнакомый 2.4G-донгл мыши: пробуем известные протоколы наугад.

    Клавиатуры сюда не попадают: у них чаще свой протокол, а лишние
    запросы к HID-интерфейсу клавиатуры ни к чему.
    """
    vid = int(info.get("vendor_id") or 0)
    pid = int(info.get("product_id") or 0)
    if (vid, pid) in AUDIO_IDS or vid in SKIP_VIDS or _brand(info):
        return False
    text = _text(info).lower()
    if any(word in text for word in ("keyboard", "клавиатур")):
        return False
    if not any(word in text for word in WIRELESS_WORDS):
        return False
    usage_page = int(info.get("usage_page") or 0)
    return usage_page == 0 or usage_page >= 0xFF00


def _is_candidate(info: dict) -> bool:
    return _is_known_vendor(info) or _looks_generic_wireless(info)


def is_vendor_handled(info: dict) -> bool:
    """Публичная проверка: этот HID-интерфейс обрабатывает vendor-модуль."""
    return _is_known_vendor(info)


def _group_key(info: dict) -> tuple[int, int, str]:
    serial = info.get("serial_number") or ""
    if isinstance(serial, bytes):
        serial = serial.decode("utf-8", "replace")
    product = info.get("product_string") or ""
    if isinstance(product, bytes):
        product = product.decode("utf-8", "replace")
    return (
        int(info.get("vendor_id") or 0),
        int(info.get("product_id") or 0),
        str(serial or product),
    )


def _kind_hint(infos: list[dict]) -> str:
    vid = int(infos[0].get("vendor_id") or 0)
    pid = int(infos[0].get("product_id") or 0)
    if (vid, pid) == COMPX_KEYBOARD_ID:
        return "keyboard"
    if (vid, pid) == XCTECH_MOUSE_ID:
        return "mouse"

    blob = " ".join(
        str(i.get("product_string") or "") + " " + str(i.get("manufacturer_string") or "")
        for i in infos
    )
    kind = classify_kind(blob)
    if kind in ("mouse", "keyboard"):
        return kind
    usages = {
        (int(i.get("usage_page") or 0), int(i.get("usage") or 0)) for i in infos
    }
    if (0x0001, 0x0006) in usages:
        return "keyboard"
    if (0x0001, 0x0002) in usages:
        return "mouse"
    if vid == 0x41E4 or pid in MCHOSE_KEYBOARD_PIDS:
        return "keyboard"
    return "mouse"


def _protocols_for(
    info: dict, kind: str, brand: str | None = None
) -> list[tuple[str, object]]:
    vid = int(info.get("vendor_id") or 0)
    pid = int(info.get("product_id") or 0)
    usage_page = int(info.get("usage_page") or 0)
    brand = brand if brand is not None else _brand(info)

    if brand == "compx":
        if usage_page == 0xFF02 and int(info.get("usage") or 0) == 0x0002:
            return [("compx-0x13", read_compx_battery)]
        return []
    if brand == "xctech":
        usage = int(info.get("usage") or 0)
        interface_number = int(info.get("interface_number") or -1)
        # On 249A:5C2F the 33-byte in/out report is MI_02, which hidapi
        # exposes as generic desktop usage 0/0 rather than FF01:0010.
        if (
            (usage_page, usage) == (0xFF01, 0x0010)
            or usage_page >= 0xFF00
            or interface_number == 2
            or (interface_number < 0 and (usage_page, usage) == (0x0001, 0x0000))
        ):
            return [("xctech-0x10", read_xctech_battery)]
        return []

    if brand == "ajazz":
        return [
            ("ajazz-0x05", read_ajazz),
            ("ajazz-0x10", read_ajazz_modern),
            ("xctech-0x10", read_xctech_battery),
        ]

    protocols: list[tuple[str, object]] = []
    if brand == "mchose":
        if vid == 0x2023:
            protocols.append(("mchose-a5", read_mchose_a5))
        if vid == 0x5253 and pid == 0x1021:
            protocols.append(("mchose-0x11", read_mchose_native11))
        if usage_page == 0xFF01:
            protocols.append(("mchose-gmouse", read_mchose_gmouse))

        if kind == "keyboard":
            protocols += [
                ("mchose-hub13", lambda dev: read_mchose_hub(dev, 0x13)),
                ("mchose-hub06", lambda dev: read_mchose_hub(dev, 0x06)),
                ("mchose-0x11", read_mchose_native11),
                ("mchose-0x4d", read_mchose_newmouse),
            ]
        else:
            protocols += [
                ("mchose-hub13", lambda dev: read_mchose_hub(dev, 0x13)),
                ("mchose-0x11", read_mchose_native11),
                ("mchose-0x4d", read_mchose_newmouse),
                ("mchose-hub06", lambda dev: read_mchose_hub(dev, 0x06)),
                ("mchose-gmouse", read_mchose_gmouse),
            ]
    else:
        # Незнакомый донгл: читаем те же статусы, что и у MCHOSE/AJAZZ.
        # Все команды только запрашивают состояние.
        protocols += [
            ("mchose-0x11", read_mchose_native11),
            ("mchose-hub13", lambda dev: read_mchose_hub(dev, 0x13)),
            ("mchose-hub06", lambda dev: read_mchose_hub(dev, 0x06)),
            ("ajazz-0x05", read_ajazz),
        ]

    unique: list[tuple[str, object]] = []
    seen: set[str] = set()
    for name, func in protocols:
        if name not in seen:
            seen.add(name)
            unique.append((name, func))
    return unique


# ---------------------------------------------------------------------------
# Источник состояний
# ---------------------------------------------------------------------------

class VendorHidSource:
    """Один проход по известным 2.4G-донглам.

    Сканирование недешёвое (несколько feature-запросов на устройство),
    поэтому результаты коротко кешируются между проходами монитора.
    """

    name = "vendor-hid"
    MIN_INTERVAL = 0.75
    OFFLINE_CONFIRMATION = 0.0

    def __init__(self, debug: bool = False):
        self.debug = debug
        self._cache: dict[str, dict] = {}
        self._last_scan = 0.0
        self._pending_offline: dict[str, tuple[float, dict, dict]] = {}
        self._protocol_cache: dict[tuple[int, int, str], tuple[object, str]] = {}
        self._last_summary: tuple[int, int] | None = None

    def poll(self) -> list[dict]:
        if hid is None and not (
            sys.platform.startswith("linux") and os.path.isdir("/sys/class/hidraw")
        ):
            return []
        now = time.monotonic()
        if self._cache and now - self._last_scan < self.MIN_INTERVAL:
            return [dict(state) for state in self._cache.values()]
        self._last_scan = now

        try:
            infos = _enumerate_hid_devices()
        except Exception as exc:  # noqa: BLE001
            log(f"vendor: enumerate не удался: {exc}")
            return [dict(state) for state in self._cache.values()]

        if self.debug:
            print(f"[vendor] hid.enumerate(): {len(infos)} устройств", flush=True)

        groups: dict[tuple[int, int, str], list[dict]] = {}
        for info in infos:
            if not _is_candidate(info):
                continue
            text = _text(info)
            if is_audio(text):
                continue
            if any(word in text.lower() for word in ("dock", "basetta", "charging base")):
                continue
            groups.setdefault(_group_key(info), []).append(info)

        summary = (len(infos), len(groups))
        if summary != self._last_summary:
            self._last_summary = summary
            log(f"vendor: HID {len(infos)} устройств, кандидатов {len(groups)}")

        found: dict[str, dict] = {}
        if groups:
            with ThreadPoolExecutor(
                max_workers=min(4, len(groups)),
                thread_name_prefix="vendor-hid",
            ) as executor:
                futures = {
                    executor.submit(self._read_group, key, group): (key, group)
                    for key, group in groups.items()
                }
                for future in as_completed(futures):
                    key, group = futures[future]
                    try:
                        reading = future.result()
                    except Exception as exc:  # noqa: BLE001
                        log(f"vendor: {key[0]:04x}:{key[1]:04x}: {exc}")
                        continue
                    if reading is None:
                        continue
                    state = self._make_state(key, group, reading)
                    found[state["key"]] = state
        self._promote_wired_charging(found, groups)
        self._confirm_offline(found, now)
        self._cache = found
        return [dict(state) for state in found.values()]

    def _promote_wired_charging(
        self,
        found: dict[str, dict],
        groups: dict[tuple[int, int, str], list[dict]],
    ) -> None:
        """Если 2.4G-ресивер мыши пишет «не в сети», но та же мышь подключена по кабелю к ПК."""
        offline_mice = [
            state
            for state in found.values()
            if state.get("kind") == "mouse" and not state.get("online", True)
        ]
        if not offline_mice:
            return
        wired_mouse_present = False
        for key, group in groups.items():
            if _kind_hint(group) != "mouse":
                continue
            state_key = _device_key(group[0])
            if state_key in found:
                continue
            text = " ".join(_text(info) for info in group).lower()
            if not any(word in text for word in WIRELESS_WORDS):
                wired_mouse_present = True
                break
        if not wired_mouse_present:
            return
        for state in offline_mice:
            state["online"] = True
            state["charging"] = True
            state["status"] = "по кабелю"

    def _confirm_offline(self, found: dict[str, dict], now: float) -> None:
        observed = set(found)
        for key, (since, online_state, offline_state) in list(
            self._pending_offline.items()
        ):
            if key in observed:
                continue
            if now - since >= self.OFFLINE_CONFIRMATION:
                offline = dict(offline_state)
                offline["updated"] = time.time()
                found[key] = offline
                self._pending_offline.pop(key, None)
            else:
                found[key] = dict(online_state)

        for key in observed:
            state = found[key]
            if state.get("online", True):
                self._pending_offline.pop(key, None)
                continue

            pending = self._pending_offline.get(key)
            if pending is not None:
                since, online_state, _ = pending
                if now - since < self.OFFLINE_CONFIRMATION:
                    found[key] = dict(online_state)
                else:
                    self._pending_offline.pop(key, None)
                continue

            previous = self._cache.get(key)
            if previous and previous.get("online", True) and self.OFFLINE_CONFIRMATION > 0:
                self._pending_offline[key] = (now, dict(previous), dict(state))
                found[key] = dict(previous)

    def _read_group(self, key: tuple[int, int, str], group: list[dict]) -> Reading | None:
        kind = _kind_hint(group)
        first = group[0]
        brand = _brand(first)
        if (
            int(first.get("vendor_id") or 0) == 0x25A7
            and int(first.get("product_id") or 0) in (0xFA7B, 0xFA7C)
        ):
            reading = self._read_ajazz_legacy(group)
            if reading is not None:
                return reading

        # Vendor-коллекции идут первыми, затем интерфейсы с большим номером.
        ordered = sorted(
            group,
            key=lambda info: (
                0 if int(info.get("usage_page") or 0) >= 0xFF00 else 1,
                -int(info.get("interface_number") or 0),
            ),
        )
        cached = self._protocol_cache.get(key)
        offline_reading: Reading | None = None
        if cached is not None:
            cached_path, cached_name = cached
            cached_info = next(
                (info for info in ordered if info.get("path") == cached_path),
                None,
            )
            if cached_info is not None:
                cached_protocol = next(
                    (
                        protocol
                        for protocol in _protocols_for(cached_info, kind, brand)
                        if protocol[0] == cached_name
                    ),
                    None,
                )
                if cached_protocol is not None:
                    reading = self._read_protocols(
                        key, cached_info, [cached_protocol]
                    )
                    if reading is not None and reading.online:
                        return reading
                    offline_reading = reading
            self._protocol_cache.pop(key, None)

        for info in ordered:
            protocols = _protocols_for(info, kind, brand)
            if not protocols:
                continue
            reading = self._read_protocols(key, info, protocols)
            if reading is not None:
                if reading.online:
                    return reading
                if offline_reading is None:
                    offline_reading = reading
        return offline_reading

    def _read_protocols(
        self,
        key: tuple[int, int, str],
        info: dict,
        protocols: list[tuple[str, object]],
    ) -> Reading | None:
        path = info.get("path")
        if not path:
            return None
        try:
            dev = _open_hid_device(path)
        except Exception as exc:  # noqa: BLE001
            if self.debug:
                print(f"[vendor] {path}: не открылся: {exc}", flush=True)
            return None

        offline_reading: Reading | None = None
        try:
            for name, func in protocols:
                try:
                    reading = func(dev)  # type: ignore[operator]
                except Exception as exc:  # noqa: BLE001
                    if self.debug:
                        print(f"[vendor] {name}: ошибка {exc}", flush=True)
                    continue
                if reading is None:
                    continue

                reading.protocol = reading.protocol or name
                if not reading.online:
                    if offline_reading is None:
                        offline_reading = reading
                    continue

                self._protocol_cache[key] = (path, name)
                if self.debug:
                    print(
                        f"[vendor] {name}: {reading.level}% "
                        f"{'заряжается' if reading.charging else ''}".rstrip(),
                        flush=True,
                    )
                return reading
        finally:
            try:
                dev.close()
            except Exception:  # noqa: BLE001
                pass
        return offline_reading

    def _read_ajazz_legacy(self, group: list[dict]) -> Reading | None:
        """Парная схема AJ139 Pro rev1: FF02:0002 — запрос, FF01:0000 — ответ."""
        feature = [
            info
            for info in group
            if int(info.get("usage_page") or 0) == 0xFF02
            and int(info.get("usage") or 0) == 2
        ]
        answer = [
            info
            for info in group
            if int(info.get("usage_page") or 0) == 0xFF01
            and int(info.get("usage") or 0) == 0
        ]
        if not feature or not answer:
            return None

        handles = []
        try:
            for info in (feature[0], answer[0]):
                path = info.get("path")
                if not path:
                    return None
                dev = _open_hid_device(path)
                handles.append(dev)
            return read_ajazz_legacy(handles[0], handles[1])
        except Exception as exc:  # noqa: BLE001
            if self.debug:
                print(f"[vendor] ajazz-aj139-legacy: ошибка {exc}", flush=True)
            return None
        finally:
            for dev in handles:
                try:
                    dev.close()
                except Exception:  # noqa: BLE001
                    pass

    def _make_state(
        self, key: tuple[int, int, str], group: list[dict], reading: Reading
    ) -> dict:
        info = group[0]
        vid = int(info.get("vendor_id") or 0)
        pid = int(info.get("product_id") or 0)
        product = _product(info)
        model = reading.model or product or MODEL_NAMES.get((vid, pid)) or f"{vid:04x}:{pid:04x}"
        return make_state(
            key=_device_key(info),
            kind=_kind_hint(group),
            model=model,
            level=reading.level,
            charging=reading.charging,
            online=reading.online,
            status=reading.status,
            source=self.name,
            native=reading.protocol,
        )


def diagnose() -> list[str]:
    """Строки для diagnose.txt: что видно и что ответило устройство."""
    if hid is None and not (
        sys.platform.startswith("linux") and os.path.isdir("/sys/class/hidraw")
    ):
        return ["vendor: модуль hid не установлен"]
    try:
        infos = _enumerate_hid_devices()
    except Exception as exc:  # noqa: BLE001
        return [f"vendor: enumerate не удался: {exc}"]

    lines: list[str] = []
    groups: dict[tuple[int, int, str], list[dict]] = {}
    for info in infos:
        if not _is_candidate(info):
            continue
        text = _text(info)
        if is_audio(text):
            continue
        groups.setdefault(_group_key(info), []).append(info)

    if not groups:
        lines.append(
            f"vendor: подходящих 2.4G-донглов не найдено (всего HID: {len(infos)})"
        )
    source = VendorHidSource()
    for key, group in groups.items():
        kind = _kind_hint(group)
        first = group[0]
        brand = _brand(first) or "generic"
        vid = int(first.get("vendor_id") or 0)
        pid = int(first.get("product_id") or 0)
        if vid == 0x25A7 and pid in (0xFA7B, 0xFA7C):
            reading = source._read_ajazz_legacy(group)
            if reading is not None:
                lines.append(
                    f"vendor: {vid:04x}:{pid:04x} -> "
                    f"ajazz-aj139-legacy: {reading.level}%"
                )
                continue
        attempted = False
        for info in sorted(group, key=lambda i: -int(i.get("interface_number") or 0)):
            vid = int(info.get("vendor_id") or 0)
            pid = int(info.get("product_id") or 0)
            product = _product(info)
            usage_page = int(info.get("usage_page") or 0)
            usage = int(info.get("usage") or 0)
            head = (
                f"vendor: {vid:04x}:{pid:04x} iface={info.get('interface_number')} "
                f"usage={usage_page:04x}/{usage:04x} kind={kind} brand={brand} "
                f"{product!r}"
            )
            protocols = _protocols_for(info, kind, brand)
            if not protocols:
                continue
            attempted = True
            path = info.get("path")
            if not path:
                lines.append(head + " -> нет path")
                continue
            try:
                dev = _open_hid_device(path)
            except Exception as exc:  # noqa: BLE001
                lines.append(head + f" -> не открылся: {exc}")
                continue
            try:
                trace: list[str] = []
                for name, func in protocols:
                    try:
                        if name == "xctech-0x10":
                            reading = read_xctech_battery(dev, trace)
                        else:
                            reading = func(dev)  # type: ignore[operator]
                    except Exception as exc:  # noqa: BLE001
                        lines.append(head + f" -> {name}: ошибка {exc}")
                        continue
                    if reading is not None:
                        lines.append(
                            head
                            + f" -> {name}: {reading.level}%"
                            + (" зарядка" if reading.charging else "")
                            + (f" [{'; '.join(trace)}]" if trace else "")
                        )
                        break
                else:
                    detail = f" [{'; '.join(trace)}]" if trace else ""
                    lines.append(head + " -> ни один протокол не ответил" + detail)
            finally:
                try:
                    dev.close()
                except Exception:  # noqa: BLE001
                    pass
        if not attempted:
            lines.append(
                f"vendor: {vid:04x}:{pid:04x} kind={kind} brand={brand} "
                "-> подходящий HID-интерфейс не найден"
            )
    return lines
