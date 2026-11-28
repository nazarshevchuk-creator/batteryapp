#!/bin/sh
set -eu

cd "$(dirname "$0")"
APP_DIR="$(pwd)"

echo "==> Проверяю Python, Qt (PySide6) и hidapi"
if [ ! -x ".venv/bin/python" ]; then
    echo "    Создаю .venv"
    python3 -m venv .venv
fi
PY=".venv/bin/python"

if ! "$PY" -c "import PySide6" >/dev/null 2>&1 \
    || ! "$PY" -c "import hid" >/dev/null 2>&1; then
    echo "    Ставлю зависимости"
    "$PY" -m pip install --upgrade pip >/dev/null
    "$PY" -m pip install -r requirements.txt
fi

"$PY" -c "import PySide6, hid; print('    Qt и hidapi OK')"

if ! command -v notify-send >/dev/null 2>&1; then
    echo "ВНИМАНИЕ: notify-send не найден. Уведомления не будут работать." >&2
fi

echo "==> Ставлю udev-правило (нужен sudo)"
if [ "$(id -u)" -eq 0 ]; then
    install -Dm644 72-batteryapp.rules /etc/udev/rules.d/72-batteryapp.rules
    udevadm control --reload-rules
    udevadm trigger --subsystem-match=hidraw
else
    sudo install -Dm644 72-batteryapp.rules /etc/udev/rules.d/72-batteryapp.rules
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=hidraw
fi

echo "==> Ставлю иконку"
for size in 512 256 128 64 48 32; do
    install -Dm644 "batteryapp/assets/icon-$size.png" \
        "$HOME/.local/share/icons/hicolor/${size}x${size}/apps/ru.mazik23.volt.png"
done
# Убираю иконки старого имени, если остались.
rm -f "$HOME"/.local/share/icons/hicolor/*/apps/ru.mazik23.batteryapp.png
gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true

echo "==> Создаю ярлык в меню приложений"
mkdir -p "$HOME/.local/share/applications"
rm -f "$HOME/.local/share/applications/batteryapp.desktop"
cat > "$HOME/.local/share/applications/ru.mazik23.volt.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Volt
Comment=Заряд беспроводных устройств с оповещением при 15%
Exec=$APP_DIR/run.sh
Icon=$HOME/.local/share/icons/hicolor/512x512/apps/ru.mazik23.volt.png
StartupWMClass=ru.mazik23.volt
Terminal=false
Categories=Utility;
EOF

chmod +x "$APP_DIR/run.sh" "$APP_DIR/install.sh"

cat <<EOF

Готово.

Запуск:            $APP_DIR/run.sh
Только проверка:   $APP_DIR/run.sh --once
Автозапуск (niri): добавь в ~/.config/niri/config.kdl:
    spawn-at-startup "$APP_DIR/run.sh" "--hidden"

Окно можно закрыть — приложение останется в фоне и продолжит
следить за зарядом. Повторный запуск снова покажет окно.
EOF
