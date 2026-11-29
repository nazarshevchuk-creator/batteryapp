"""Диагностика: что видит система и что видит приложение.

Файл нужен, когда на чужой машине устройство не появилось: в GUI-сборке
Windows нет консоли, поэтому всё складывается в ``diagnose.txt``.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time

from . import __version__, paths
from .logging_util import log

BT_KEY = "{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2"

POWERSHELL_DUMP = r"""
$ErrorActionPreference = "SilentlyContinue"
Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'BTH*' } | ForEach-Object {
    $prop = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName '""" + BT_KEY + r"""'
    $battery = if ($prop -and $null -ne $prop.Data) { $prop.Data } else { "-" }
    "BT | class=$($_.Class) | battery=$battery | name=$($_.FriendlyName) | id=$($_.InstanceId)"
}
"""

POWERSHELL_PNP = r"""
$ErrorActionPreference = "SilentlyContinue"
Get-PnpDevice -PresentOnly | Where-Object {
    $_.Class -in @('HIDClass', 'Mouse', 'Keyboard', 'Bluetooth')
} | ForEach-Object {
    "PNP | class=$($_.Class) | status=$($_.Status) | name=$($_.FriendlyName) | id=$($_.InstanceId)"
}
"""


def _decode(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _hid_lines() -> list[str]:
    lines: list[str] = []
    devices: list[dict] = []
    if sys.platform.startswith("linux"):
        try:
            from .vendor_hid import _enumerate_linux_hidraw

            devices = _enumerate_linux_hidraw()
            lines.append("hid: linux /dev/hidraw + sysfs")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"hidraw: ОШИБКА ({exc})")
    if not devices:
        try:
            import hid  # type: ignore[import-not-found]
        except Exception as exc:  # noqa: BLE001
            lines.append(f"hid: НЕ ИМПОРТИРУЕТСЯ ({exc})")
            return lines
        lines.append(f"hid: {getattr(hid, '__file__', '?')}")
        try:
            devices = hid.enumerate()
        except Exception as exc:  # noqa: BLE001
            lines.append(f"hid.enumerate(): ОШИБКА ({exc})")
            return lines
    lines.append(f"hid.enumerate(): {len(devices)} устройств")
    for info in devices:
        lines.append(
            "  "
            f"vid={info.get('vendor_id', 0):04x} "
            f"pid={info.get('product_id', 0):04x} "
            f"usage_page={info.get('usage_page', 0):04x} "
            f"usage={info.get('usage', 0):04x} "
            f"iface={info.get('interface_number', -1)} "
            f"product={_decode(info.get('product_string') or '')!r} "
            f"manufacturer={_decode(info.get('manufacturer_string') or '')!r} "
            f"serial={_decode(info.get('serial_number') or '')!r}"
        )
    return lines


def _windows_bluetooth_lines() -> list[str]:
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
                POWERSHELL_DUMP,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"PowerShell: ОШИБКА ({exc})"]
    lines = ["PowerShell Bluetooth:"]
    if completed.returncode != 0:
        lines.append(f"  код возврата {completed.returncode}")
    text = (completed.stdout or "").strip()
    if text:
        lines.extend("  " + line for line in text.splitlines())
    else:
        lines.append("  пусто")
    err = (completed.stderr or "").strip()
    if err:
        lines.append("  stderr: " + err.replace("\n", " ")[:500])
    return lines


def _windows_pnp_lines() -> list[str]:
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
                POWERSHELL_PNP,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"PowerShell PnP: ОШИБКА ({exc})"]
    lines = ["PowerShell PnP (HID/Mouse/Keyboard/Bluetooth):"]
    if completed.returncode != 0:
        lines.append(f"  код возврата {completed.returncode}")
    text = (completed.stdout or "").strip()
    if text:
        lines.extend("  " + line for line in text.splitlines())
    else:
        lines.append("  пусто")
    err = (completed.stderr or "").strip()
    if err:
        lines.append("  stderr: " + err.replace("\n", " ")[:500])
    return lines


def collect(monitor=None) -> str:
    import platform

    lines = [
        f"Volt {__version__}",
        f"platform={sys.platform} frozen={getattr(sys, 'frozen', False)}",
        f"release={platform.release()} version={platform.version()} "
        f"machine={platform.machine()}",
        f"executable={sys.executable}",
        f"config={paths.CONFIG_DIR}",
        f"time={time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    lines.extend(_hid_lines())
    lines.append("")
    try:
        from .vendor_hid import diagnose as vendor_diagnose

        lines.extend(vendor_diagnose())
    except Exception as exc:  # noqa: BLE001 — диагностика не должна падать
        lines.append(f"vendor: ошибка диагностики: {exc}")
    lines.append("")
    lines.extend(_windows_bluetooth_lines())
    lines.append("")
    lines.extend(_windows_pnp_lines())
    if monitor is not None:
        lines.append("")
        lines.append("Состояние монитора:")
        try:
            for key, state in monitor.snapshot().items():
                lines.append(
                    f"  {key}: level={state.get('level')} online={state.get('online')} "
                    f"charging={state.get('charging')} status={state.get('status')!r} "
                    f"model={state.get('model')!r}"
                )
        except Exception as exc:  # noqa: BLE001
            lines.append(f"  ОШИБКА snapshot: {exc}")

    text = "\n".join(lines) + "\n"
    try:
        paths.ensure_config_dir()
        paths.DIAGNOSE_PATH.write_text(text, encoding="utf-8")
    except OSError as exc:
        text += f"\nНе удалось записать {paths.DIAGNOSE_PATH}: {exc}\n"
    log("diagnose: " + text.replace("\n", " | ")[:2000])
    return text


def notify_user() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                f"Диагностика сохранена:\n{paths.DIAGNOSE_PATH}\n\n"
                "Пришли этот файл, чтобы стало понятно, какие устройства видит Windows.",
                "Volt",
                0x40,
            )
        except Exception:  # noqa: BLE001
            pass
    else:
        print(paths.DIAGNOSE_PATH)


def as_json(monitor=None) -> str:
    return json.dumps(
        {"version": __version__, "platform": sys.platform, "report": collect(monitor)},
        ensure_ascii=False,
        indent=2,
    )
