"""Точка входа: ``python -m batteryapp`` или ``python -m batteryapp --once``."""

from __future__ import annotations

import argparse
import json
import sys
import time

from .core import create_monitor


def _out(text: str) -> None:
    """В windowed-сборке Windows sys.stdout равен None."""
    if sys.stdout is not None:
        print(text)


def _human(snap: dict) -> str:
    lines = []
    for st in snap.values():
        name = st["name"]
        if st.get("model"):
            name += f" ({st['model']})"
        level = st.get("level")
        if level is not None:
            head = f"{name}: {level}%"
        elif st.get("charging"):
            head = f"{name}: заряжается"
        else:
            head = f"{name}: нет данных"
        details = []
        if st.get("status"):
            details.append(st["status"])
        if not st.get("online"):
            details.append("не в сети")
        lines.append(head + (" — " + ", ".join(details) if details else ""))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="batteryapp", description="Заряд беспроводных устройств")
    parser.add_argument("--once", action="store_true", help="прочитать заряд и выйти")
    parser.add_argument("--json", action="store_true", help="вывести JSON (с --once)")
    parser.add_argument("--debug", action="store_true", help="печатать HID-кадры")
    parser.add_argument("--no-notify", action="store_true", help="не отправлять уведомления")
    parser.add_argument(
        "--diagnose",
        action="store_true",
        help="собрать диагностику в файл и выйти",
    )
    parser.add_argument(
        "--hidden",
        action="store_true",
        help="запустить в фоне без окна (для автозапуска)",
    )
    args = parser.parse_args(argv)

    if args.diagnose:
        from .diagnostics import collect, notify_user

        monitor = create_monitor(debug=args.debug, notify=False, history=False)
        monitor.start()
        time.sleep(3)
        try:
            monitor.scan_sources()
        except Exception:  # noqa: BLE001 — диагностика не должна падать
            pass
        time.sleep(1)
        _out(collect(monitor))
        monitor.stop()
        if not args.no_notify:
            notify_user()
        return 0

    if args.once:
        monitor = create_monitor(debug=args.debug, notify=False, history=False)
        monitor.start()
        # Стандартные источники (sysfs/BlueZ/UPower) отвечают сразу.
        monitor.scan_sources()
        # Мыши нужно два кадра (~4 с).
        deadline = time.time() + 7.0
        while time.time() < deadline:
            snap = monitor.snapshot()
            mouse = snap.get("mouse", {})
            status = mouse.get("status") or ""
            if (
                mouse.get("level") is not None
                and status != "подключение…"
            ) or mouse.get("charging"):
                break
            if "нет доступа" in status:
                break
            time.sleep(0.2)
        # Ресивер клавиатуры заполняет уровень не сразу (~10–15 с).
        snap = monitor.snapshot()
        if (snap.get("keyboard", {}).get("status") or "") == "уровень ещё не получен":
            deadline = time.time() + 12.0
            while time.time() < deadline:
                snap = monitor.snapshot()
                if snap.get("keyboard", {}).get("level") is not None:
                    break
                time.sleep(0.5)
        snap = monitor.snapshot()
        monitor.stop()

        if args.json:
            _out(json.dumps(snap, ensure_ascii=False, indent=2))
        else:
            _out(_human(snap))
        return 0

    from .ui_qt import run

    return run(
        notify=not args.no_notify,
        debug=args.debug,
        startup_hidden=args.hidden,
    )


if __name__ == "__main__":
    raise SystemExit(main())
