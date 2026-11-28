#!/bin/sh
# Собирает .deb и tar.gz из готового dist/Volt.
set -eu

VERSION="${1:-0.3.6}"
ARCH="${2:-amd64}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST="$ROOT/dist"
PKG="$ROOT/build/deb/volt_${VERSION}_${ARCH}"
OUT="$DIST/Volt-linux-x86_64.tar.gz"

if [ ! -x "$DIST/Volt" ]; then
    echo "Нет $DIST/Volt — сначала собери PyInstaller." >&2
    exit 1
fi

rm -rf "$PKG"
mkdir -p \
    "$PKG/DEBIAN" \
    "$PKG/opt/volt" \
    "$PKG/usr/share/applications" \
    "$PKG/usr/lib/udev/rules.d" \
    "$PKG/usr/share/icons/hicolor"

install -Dm755 "$DIST/Volt" "$PKG/opt/volt/Volt"
install -Dm644 "$ROOT/packaging/linux/volt.desktop" \
    "$PKG/usr/share/applications/ru.mazik23.volt.desktop"
install -Dm644 "$ROOT/72-batteryapp.rules" \
    "$PKG/usr/lib/udev/rules.d/72-batteryapp.rules"

for size in 512 256 128 64 48 32; do
    install -Dm644 "$ROOT/batteryapp/assets/icon-$size.png" \
        "$PKG/usr/share/icons/hicolor/${size}x${size}/apps/ru.mazik23.volt.png"
done

cat > "$PKG/DEBIAN/control" <<EOF
Package: volt
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Maintainer: mazik23 <nazarshevchuk-creator@users.noreply.github.com>
Depends: libnotify-bin, libegl1, libxkbcommon-x11-0, libdbus-1-3, libfontconfig1, libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-shape0
Recommends: upower, bluez
Description: Заряд беспроводных мышей и клавиатур
 Volt показывает заряд беспроводной периферии и присылает
 уведомление, когда остаётся 10% и меньше.
EOF

dpkg-deb --build --root-owner-group "$PKG" \
    "$DIST/volt_${VERSION}_${ARCH}.deb"

STAGE="$ROOT/build/tar/Volt"
rm -rf "$ROOT/build/tar"
mkdir -p "$STAGE"
install -m755 "$DIST/Volt" "$STAGE/Volt"
install -m644 "$ROOT/packaging/linux/volt.desktop" "$STAGE/ru.mazik23.volt.desktop"
install -m644 "$ROOT/72-batteryapp.rules" "$STAGE/72-batteryapp.rules"
install -m644 "$ROOT/LICENSE" "$STAGE/LICENSE"
install -m644 "$ROOT/README.md" "$STAGE/README.md"
mkdir -p "$STAGE/icons"
cp "$ROOT"/batteryapp/assets/icon-*.png "$STAGE/icons/"
tar -C "$ROOT/build/tar" -czf "$OUT" Volt

echo "Готово:"
echo "  $DIST/volt_${VERSION}_${ARCH}.deb"
echo "  $OUT"
