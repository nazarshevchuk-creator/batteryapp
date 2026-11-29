"""Windows-бэкенд: HID-донглы, Bluetooth и стандартные HID-батареи.

Читаем только то, что можно читать безопасно:

* мышь Xenta/Attack Shark (1d57:fa60) — пассивные input-репорты;
* клавиатура Rongyuan (3151:*) — read-only feature report 0xF7;
* Bluetooth Classic и BLE — свойство PnP ``System.Devices.BatteryLife``;
* HID-устройства со стандартной battery-коллекцией — best-effort.

Аудиоустройства (включая G435) отфильтровываются до открытия.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import threading
import time

try:
    import hid  # type: ignore[import-not-found]
except ImportError:  # на Linux модуль нужен только для тестов
    hid = None  # type: ignore[assignment]

from .core import (
    HISTORY_PATH,
    MOUSE_MODELS,
    DeviceState,
    HistoryStore,
    HidrawInfo,
    KbDecision,
    KbReading,
    Notifier,
    decide_keyboard_state,
    load_last_known,
    parse_mouse_frame,
    save_last_known,
    set_notify_threshold,
)
from .logging_util import log
from .sources import classify_kind, is_audio, make_state, merge_states
from .vendor_hid import VendorHidSource, is_vendor_handled

if sys.platform == "win32" and hid is None:
    log("windows: модуль hid не импортирован — HID-устройства недоступны")

MOUSE_VID = 0x1D57
MOUSE_PID = 0xFA60
KEYBOARD_VID = 0x3151
WIRED_KEYBOARD_PIDS = {0x4015, 0x5002}
AUDIO_IDS = {(0x046D, 0x0ACB)}  # Logitech G435 — не открывать

BLUETOOTH_BATTERY_KEY = "{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2"

POWERSHELL_SCRIPT = r"""
$ErrorActionPreference = "SilentlyContinue"
$items = @()
Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'BTH*' } | ForEach-Object {
    $prop = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName '""" + BLUETOOTH_BATTERY_KEY + r"""'
    if ($prop -and $null -ne $prop.Data -and "$($prop.Data)" -match '^\d+$') {
        $items += [pscustomobject]@{
            name = $_.FriendlyName
            instance = $_.InstanceId
            class = $_.Class
            battery = [int]$prop.Data
        }
    }
}
if ($items.Count -gt 0) { $items | ConvertTo-Json -Compress }
"""


def _no_window_flag() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _short_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]


def _device_key(prefix: str, info: dict) -> str:
    serial = info.get("serial_number") or ""
    path = info.get("path") or ""
    raw = serial or path.decode("utf-8", "replace") if isinstance(path, bytes) else serial or str(path)
    return f"{prefix}:{info.get('vendor_id', 0):04x}:{info.get('product_id', 0):04x}:{_short_hash(raw)}"


# ---------------------------------------------------------------------------
# Мышь Attack Shark / Xenta
# ---------------------------------------------------------------------------

class WindowsMouseReader:
    SILENT_AFTER = 6.0

    def __init__(self, debug: bool = False):
        self.debug = debug
        self._lock = threading.Lock()
        self._state = DeviceState(
            key="mouse", name="Мышь", kind="mouse", status="поиск донгла…"
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_frame = 0.0
        self._last_candidate: int | None = None
        self._candidate_count = 0
        last = load_last_known().get("mouse")
        self._last_level = last if isinstance(last, int) and 1 <= last <= 100 else None
        self._stable = self._last_level
        self._code: int | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="win-mouse-battery", daemon=True
        )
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
            old_status = self._state.status
            for key, value in kwargs.items():
                setattr(self._state, key, value)
            self._state.updated = time.time()
            new_status = self._state.status
        if new_status != old_status:
            log(f"win-mouse: {new_status or 'в сети'}")

    def _candidates(self) -> list[dict]:
        if hid is None:
            return []
        try:
            devices = hid.enumerate(MOUSE_VID, MOUSE_PID)
        except Exception:  # noqa: BLE001
            return []
        # Сначала интерфейс статуса (usage page 0x000A), потом остальные.
        devices.sort(
            key=lambda d: (
                0 if d.get("usage_page") == 0x000A else 1,
                d.get("interface_number", 0),
            )
        )
        return devices

    def _run(self) -> None:
        while not self._stop.is_set():
            devices = self._candidates()
            if not devices:
                self._set(
                    online=False,
                    level=self._last_level,
                    charging=False,
                    status="донгл мыши не найден",
                )
                self._stop.wait(5)
                continue

            opened = False
            for info in devices:
                if self._stop.is_set():
                    break
                path = info.get("path")
                if not path:
                    continue
                try:
                    dev = hid.device()
                    dev.open_path(path)
                    dev.set_nonblocking(0)
                except Exception:  # noqa: BLE001
                    continue

                opened = True
                if self.debug:
                    print(f"[win-mouse] слушаю {info.get('product_string')} {path}", flush=True)
                got_frame = False
                deadline = time.monotonic() + 6.0
                try:
                    while not self._stop.is_set():
                        if not got_frame and time.monotonic() > deadline:
                            # Это не тот интерфейс — пробуем следующий.
                            break
                        try:
                            data = dev.read(64, 1000)
                        except Exception:  # noqa: BLE001
                            break
                        if data:
                            before = self._last_frame
                            self._handle(bytes(data))
                            if self._last_frame != before:
                                got_frame = True
                        elif (
                            self._last_frame
                            and time.monotonic() - self._last_frame > self.SILENT_AFTER
                        ):
                            self._set(online=False, status="не в сети (спит?)")
                finally:
                    try:
                        dev.close()
                    except Exception:  # noqa: BLE001
                        pass
                if got_frame:
                    break
            if not opened:
                self._set(online=False, status="не удалось открыть донгл мыши")
                self._stop.wait(5)
            elif not self._last_frame:
                self._set(online=False, status="донгл найден, но заряд не приходит")
                self._stop.wait(5)
            else:
                self._stop.wait(5)

    def _handle(self, data: bytes) -> None:
        parsed = parse_mouse_frame(data)
        if parsed is None:
            return
        code, level, charging, status = parsed
        self._last_frame = time.monotonic()
        if self.debug:
            print(
                f"[win-mouse] кадр {data[:8].hex(' ')} -> код={code:#04x} "
                f"level={level} charging={charging}",
                flush=True,
            )

        if code != self._code:
            self._code = code
            self._set(model=MOUSE_MODELS.get(code))

        if charging:
            self._set(online=True, charging=True, level=self._stable, status="заряжается")
            return
        if level is None:
            self._set(
                online=True,
                charging=False,
                level=self._stable,
                status=status or "нет данных",
            )
            return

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
            self._set(
                online=True,
                charging=False,
                level=self._stable,
                status="подключение…",
            )


# ---------------------------------------------------------------------------
# Клавиатура Rongyuan
# ---------------------------------------------------------------------------

class WindowsKeyboardReader:
    def __init__(self, debug: bool = False):
        self.debug = debug
        self._lock = threading.Lock()
        self._state = DeviceState(
            key="keyboard", name="Клавиатура", kind="keyboard", status="поиск…"
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        last = load_last_known().get("keyboard")
        self._last_level = last if isinstance(last, int) and 1 <= last <= 100 else None
        self._prev_online_level: int | None = self._last_level
        self._trend_charging: bool = self._load_recent_trend_charging()
        self._last_rise_ts: float = time.monotonic() if self._trend_charging else 0.0

    def _load_recent_trend_charging(self) -> bool:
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
        self._thread = threading.Thread(
            target=self._run, name="win-keyboard-battery", daemon=True
        )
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
            old_status = self._state.status
            for key, value in kwargs.items():
                setattr(self._state, key, value)
            self._state.updated = time.time()
            new_status = self._state.status
        if new_status != old_status:
            log(f"win-keyboard: {new_status or 'в сети'}")

    def _devices(self) -> list[dict]:
        if hid is None:
            return []
        try:
            devices = hid.enumerate(KEYBOARD_VID)
        except Exception:  # noqa: BLE001
            return []
        # Vendor-коллекция Rongyuan: usage page 0xFFFF, usage 2.
        preferred = [
            d for d in devices
            if d.get("usage_page") == 0xFFFF and d.get("usage") == 0x0002
        ]
        if preferred:
            return preferred
        # Windows не всегда отдаёт usage из дескриптора. Тогда, как и на
        # Linux, пробуем все интерфейсы этого VID, кроме аудио и устройств,
        # которые уже ведёт vendor-модуль (мыши AJAZZ на том же VID 0x3151).
        # Запрос 0xF7 только читает статус и ничего не меняет.
        result = []
        for d in devices:
            product = str(d.get("product_string") or "")
            manufacturer = str(d.get("manufacturer_string") or "")
            if is_audio(product, manufacturer) or is_vendor_handled(d):
                continue
            if any(word in product.lower() for word in ("mouse", "мышь", "мышк")):
                continue
            result.append(d)
        return result

    def _run(self) -> None:
        while not self._stop.is_set():
            devices = self._devices()
            receiver_pids = {
                int(d.get("product_id") or 0)
                for d in devices
                if any(
                    w in str(d.get("product_string") or "").lower()
                    for w in ("2.4g", "wireless", "receiver", "dongle")
                )
            }
            wired = any(
                d.get("product_id") in WIRED_KEYBOARD_PIDS
                or (
                    bool(receiver_pids)
                    and int(d.get("product_id") or 0) not in receiver_pids
                )
                for d in devices
            )
            if not devices:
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
            for info in devices:
                try:
                    readings.append(self._query(info))
                except Exception as exc:  # noqa: BLE001
                    error = f"ошибка чтения: {exc}"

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
            self._stop.wait(decision.wait)

    def _query(self, info: dict) -> KbReading:
        dev = hid.device()
        dev.open_path(info["path"])
        try:
            command = bytes([0x00, 0xF7] + [0] * 62)
            dev.send_feature_report(command)
            time.sleep(0.05)
            reply = bytes(dev.get_feature_report(0x00, 65))
        finally:
            try:
                dev.close()
            except Exception:  # noqa: BLE001
                pass

        if self.debug:
            print(
                f"[win-keyboard] {info.get('product_string')}: {reply[:10].hex(' ')}",
                flush=True,
            )

        if len(reply) < 5:
            return KbReading(self._info(info), None, False, "короткий ответ клавиатуры")
        if len(reply) == 64:
            reply = b"\x00" + reply

        if reply[1] == 0x8F:
            return KbReading(
                self._info(info), None, True, "нет данных (клавиатура не отдаёт заряд)"
            )
        if reply[1] not in (0, 1):
            return KbReading(self._info(info), None, False, "неизвестный ответ клавиатуры")

        level = reply[2]
        charging = len(reply) > 3 and reply[3] == 1
        offline = reply[4]
        if 1 <= level <= 100:
            return KbReading(
                self._info(info),
                level,
                offline == 0 or charging,
                "заряжается" if charging else "",
                charging=charging,
            )
        if offline == 0 or charging:
            return KbReading(
                self._info(info),
                None,
                True,
                "заряжается" if charging else "уровень ещё не получен",
                charging=charging,
            )
        return KbReading(self._info(info), None, False, "не в сети")

    @staticmethod
    def _info(info: dict) -> HidrawInfo:
        return HidrawInfo(
            path=str(info.get("path")),
            vid=int(info.get("vendor_id") or 0),
            pid=int(info.get("product_id") or 0),
            name=str(info.get("product_string") or ""),
            descriptor=b"",
        )


# ---------------------------------------------------------------------------
# Bluetooth через PnP-свойство Windows
# ---------------------------------------------------------------------------

class WindowsBluetoothSource:
    name = "windows-bluetooth"
    SCAN_INTERVAL = 5.0

    def poll(self) -> list[dict]:
        if sys.platform != "win32":
            return []
        try:
            completed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    POWERSHELL_SCRIPT,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                creationflags=_no_window_flag(),
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"win-bluetooth: powershell не запустился: {exc}")
            return []
        raw = completed.stdout.strip()
        if not raw:
            if completed.returncode != 0:
                log(
                    "win-bluetooth: powershell вернул "
                    f"{completed.returncode}: {(completed.stderr or '')[:300]}"
                )
            return []
        try:
            data = json.loads(raw)
        except ValueError as exc:
            log(f"win-bluetooth: не разобрал JSON ({exc}): {raw[:300]}")
            return []
        if isinstance(data, dict):
            data = [data]

        result: list[dict] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            level = item.get("battery")
            name = item.get("name") or ""
            instance = item.get("instance") or ""
            device_class = item.get("class") or ""
            if not isinstance(level, int) or not 0 <= level <= 100:
                continue
            kind = classify_kind(name, device_class, instance)
            if kind not in ("mouse", "keyboard"):
                continue
            if is_audio(name, device_class):
                continue
            result.append(
                make_state(
                    key="winbt:" + _short_hash(instance or name),
                    kind=kind,
                    model=name or instance,
                    level=level,
                    charging=False,
                    online=True,
                    status="",
                    source=self.name,
                    native=instance,
                )
            )
        return result


# ---------------------------------------------------------------------------
# Стандартная HID-батарея (best-effort)
# ---------------------------------------------------------------------------

class WindowsHidBatterySource:
    name = "windows-hid"
    SCAN_INTERVAL = 2.0

    def poll(self) -> list[dict]:
        if hid is None or sys.platform != "win32":
            return []
        try:
            devices = hid.enumerate()
        except Exception:  # noqa: BLE001
            return []

        result: list[dict] = []
        for info in devices:
            vid = int(info.get("vendor_id") or 0)
            pid = int(info.get("product_id") or 0)
            if (vid, pid) in AUDIO_IDS:
                continue
            if vid == MOUSE_VID and pid == MOUSE_PID:
                continue
            if is_vendor_handled(info):
                continue
            if vid == KEYBOARD_VID:
                continue
            product = str(info.get("product_string") or "")
            manufacturer = str(info.get("manufacturer_string") or "")
            if is_audio(product, manufacturer):
                continue
            usage_page = info.get("usage_page")
            usage = info.get("usage")
            is_battery = (usage_page == 0x0084 and usage == 0x0008) or (
                usage_page == 0x0006 and usage == 0x0020
            )
            if not is_battery:
                continue
            kind = classify_kind(product, manufacturer)
            if kind not in ("mouse", "keyboard"):
                continue

            path = info.get("path")
            if not path:
                continue
            try:
                dev = hid.device()
                dev.open_path(path)
                try:
                    report = bytes(dev.get_feature_report(0x01, 64))
                finally:
                    try:
                        dev.close()
                    except Exception:  # noqa: BLE001
                        pass
            except Exception:  # noqa: BLE001
                continue

            level = None
            if len(report) >= 3 and 1 <= report[2] <= 100:
                level = report[2]
            else:
                for byte in report[1:6]:
                    if 1 <= byte <= 100:
                        level = byte
                        break
            if level is None:
                continue

            result.append(
                make_state(
                    key=_device_key("winhid", info),
                    kind=kind,
                    model=product or manufacturer,
                    level=level,
                    charging=False,
                    online=True,
                    status="",
                    source=self.name,
                    native=str(path),
                )
            )
        return result


# ---------------------------------------------------------------------------
# Монитор Windows
# ---------------------------------------------------------------------------

class WindowsMonitor:
    EXTERNAL_SCAN_INTERVAL = 1.0
    AUXILIARY_SCAN_INTERVAL = 5.0
    EXTERNAL_OFFLINE_GRACE = 10.0
    MOUSE_OFFLINE_GRACE = 2.0
    KEYBOARD_OFFLINE_GRACE = 8.0
    EXTERNAL_KEEP = 3600.0

    def __init__(self, debug: bool = False, notify: bool = True, history: bool = True):
        self.mouse = WindowsMouseReader(debug=debug)
        self.keyboard = WindowsKeyboardReader(debug=debug)
        self.notifier = Notifier() if notify else None
        self.history = HistoryStore() if history else None
        self.sources = [
            VendorHidSource(debug=debug),
        ]
        self.auxiliary_sources = [
            WindowsHidBatterySource(),
            WindowsBluetoothSource(),
        ]
        self._external: dict[str, dict] = {}
        self._external_seen: dict[str, float] = {}
        self._auxiliary_states: dict[str, dict] = {}
        self._auxiliary_seen: dict[str, float] = {}
        self._external_lock = threading.Lock()
        self._auxiliary_lock = threading.Lock()
        self._scan_lock = threading.Lock()
        self._last_known_lock = threading.Lock()
        self._scan_stop = threading.Event()
        self._scan_thread: threading.Thread | None = None
        self._auxiliary_threads: dict[str, threading.Thread] = {}
        self._last_known = load_last_known()
        self._logged_external: set[str] = set()

    def start(self) -> None:
        log(f"win-monitor: старт, hid={'ok' if hid is not None else 'нет'}")
        self.mouse.start()
        self.keyboard.start()
        if self._scan_thread and self._scan_thread.is_alive():
            scan_running = True
        else:
            scan_running = False
        auxiliary_running = (
            len(self._auxiliary_threads) == len(self.auxiliary_sources)
            and all(thread.is_alive() for thread in self._auxiliary_threads.values())
        )
        if scan_running and auxiliary_running:
            return
        self._scan_stop.clear()
        if not scan_running:
            self._scan_thread = threading.Thread(
                target=self._scan_loop, name="win-battery-sources", daemon=True
            )
            self._scan_thread.start()
        for source in self.auxiliary_sources:
            source_name = getattr(source, "name", type(source).__name__)
            thread = self._auxiliary_threads.get(source_name)
            if thread and thread.is_alive():
                continue
            thread = threading.Thread(
                target=self._auxiliary_loop,
                args=(source,),
                name=f"win-{source_name}",
                daemon=True,
            )
            self._auxiliary_threads[source_name] = thread
            thread.start()

    def stop(self) -> None:
        self.mouse.stop()
        self.keyboard.stop()
        self._scan_stop.set()
        threads = [self._scan_thread, *self._auxiliary_threads.values()]
        for thread in threads:
            if thread:
                thread.join(timeout=5)
        if self.history is not None:
            self.history.save()

    def _scan_loop(self) -> None:
        while not self._scan_stop.is_set():
            try:
                self.scan_sources()
            except Exception as exc:  # noqa: BLE001
                log(f"win-sources: ошибка сканирования: {exc}")
            self._scan_stop.wait(self.EXTERNAL_SCAN_INTERVAL)

    def _auxiliary_loop(self, source) -> None:
        source_name = getattr(source, "name", type(source).__name__)
        interval = getattr(source, "SCAN_INTERVAL", self.AUXILIARY_SCAN_INTERVAL)
        while not self._scan_stop.is_set():
            states: list[dict] = []
            try:
                states.extend(source.poll())
            except Exception as exc:  # noqa: BLE001
                log(f"win-sources: {source_name}: {exc}")
            try:
                self._publish_auxiliary(merge_states(states), source=source_name)
            except Exception as exc:  # noqa: BLE001
                log(f"win-sources: {source_name} scan failed: {exc}")
            self._scan_stop.wait(interval)

    def scan_sources(self) -> None:
        with self._scan_lock:
            self._scan_sources()

    def _scan_sources(self) -> None:
        states: list[dict] = []
        for source in self.sources:
            source_name = getattr(source, "name", type(source).__name__)
            try:
                source_states = source.poll()
                states.extend(source_states)
                if source_name == VendorHidSource.name:
                    self._publish_found(merge_states(states))
            except Exception as exc:  # noqa: BLE001
                log(f"win-sources: {source_name}: {exc}")
                continue

        found = merge_states(states)
        new_keys = set(found) - self._logged_external
        if new_keys:
            log(
                "win-sources: найдено "
                + ", ".join(
                    f"{found[k].get('model') or k}={found[k].get('level')}%"
                    for k in sorted(new_keys)
                )
            )
        self._logged_external = set(found)
        self._publish_found(found)
        now = time.time()
        with self._external_lock:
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
                grace = (
                    self.MOUSE_OFFLINE_GRACE
                    if kind == "mouse"
                    else self.KEYBOARD_OFFLINE_GRACE
                    if kind == "keyboard"
                    else self.EXTERNAL_OFFLINE_GRACE
                )
                if age < grace:
                    continue
                stale = dict(state)
                stale["online"] = False
                stale["charging"] = False
                stale["status"] = "не найдено"
                stale["updated"] = now
                self._external[key] = stale

    def _publish_found(self, found: dict[str, dict]) -> None:
        now = time.time()
        self._remember_levels(found)
        with self._external_lock:
            for key, state in found.items():
                self._external[key] = state
                self._external_seen[key] = now

    def _remember_levels(self, found: dict[str, dict]) -> None:
        for key, state in found.items():
            level = state.get("level")
            with self._last_known_lock:
                if level is None:
                    last = self._last_known.get(key)
                    if isinstance(last, int) and 1 <= last <= 100:
                        state["level"] = last
                elif isinstance(level, int):
                    self._last_known[key] = level
                    save_last_known(key, level)

    def _publish_auxiliary(
        self,
        found: dict[str, dict],
        now: float | None = None,
        source: str | None = None,
    ) -> None:
        now = time.time() if now is None else now
        self._remember_levels(found)
        with self._auxiliary_lock:
            for key, state in found.items():
                self._auxiliary_states[key] = state
                self._auxiliary_seen[key] = now
            for key in list(self._auxiliary_states):
                if key in found:
                    continue
                if (
                    source is not None
                    and self._auxiliary_states[key].get("source") != source
                ):
                    continue
                age = now - self._auxiliary_seen.get(key, now)
                if age > self.EXTERNAL_KEEP:
                    del self._auxiliary_states[key]
                    self._auxiliary_seen.pop(key, None)
                    continue
                if age < self.EXTERNAL_OFFLINE_GRACE:
                    continue
                stale = dict(self._auxiliary_states[key])
                stale["online"] = False
                stale["charging"] = False
                stale["status"] = "не найдено"
                stale["updated"] = now
                self._auxiliary_states[key] = stale

    def snapshot(self) -> dict:
        snap = {"mouse": self.mouse.snapshot(), "keyboard": self.keyboard.snapshot()}
        with self._external_lock:
            external = [dict(state) for state in self._external.values()]
        with self._auxiliary_lock:
            auxiliary = [dict(state) for state in self._auxiliary_states.values()]
        for key, state in merge_states(external + auxiliary).items():
            snap[key] = state
        return snap

    def set_threshold(self, threshold: int) -> int:
        if self.notifier is not None:
            value = self.notifier.set_threshold(threshold)
        else:
            value = set_notify_threshold(threshold)
        self.tick()
        return value

    def tick(self) -> None:
        for state in self.snapshot().values():
            if self.history is not None:
                self.history.record(state)
            if self.notifier:
                self.notifier.check(state)

    def tick_notifications(self) -> None:
        self.tick()
