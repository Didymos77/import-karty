#!/bin/bash
# build.sh: postaví „Import karty.app“ (bez Xcode projektu, jen swiftc z Command Line Tools).
# Skripty (import-karty.py, ik_config.py, spust-kopii.sh, po-kopii.py, karta-pripojena.py,
# auto-otevirani.sh) se zkopírují do Contents/Resources, aplikace je pak samostatná.
# Předchozí verzi aplikace neodmaže, odsune ji do ~/Library/Caches/import-karty-app/.
# Použití: build.sh [cílová složka, výchozí /Applications]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
CIL="${1:-/Applications}"
APP="$CIL/Import karty.app"
VERZE="$(cat "$ROOT/VERSION" 2>/dev/null || echo 0.0.0)"
B="$(mktemp -d "${TMPDIR:-/tmp}/import-karty-build.XXXX")"
NEW="$B/Import karty.app"
mkdir -p "$NEW/Contents/MacOS" "$NEW/Contents/Resources"
trap 'rm -rf "$B"' EXIT   # dočasná build složka (jen naše)

swiftc -O -parse-as-library -target "$(uname -m)-apple-macos14.0" \
  -o "$NEW/Contents/MacOS/ImportKarty" "$HERE/ImportKarty.swift"
cp "$HERE/napoveda.txt" "$NEW/Contents/Resources/napoveda.txt"
cp "$ROOT/import-karty.py" "$ROOT/ik_config.py" "$NEW/Contents/Resources/"
for f in spust-kopii.sh po-kopii.py karta-pripojena.py auto-otevirani.sh; do
  cp "$HERE/$f" "$NEW/Contents/Resources/"
  chmod +x "$NEW/Contents/Resources/$f"
done

# ikona
swiftc -O -o "$B/make-icon" "$HERE/make-icon.swift"
"$B/make-icon" "$B/icon.png"
mkdir -p "$B/AppIcon.iconset"
for z in 16 32 128 256 512; do
  sips -z $z $z "$B/icon.png" --out "$B/AppIcon.iconset/icon_${z}x${z}.png" >/dev/null
  sips -z $((z*2)) $((z*2)) "$B/icon.png" --out "$B/AppIcon.iconset/icon_${z}x${z}@2x.png" >/dev/null
done
iconutil -c icns "$B/AppIcon.iconset" -o "$NEW/Contents/Resources/AppIcon.icns"

cat > "$NEW/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Import karty</string>
  <key>CFBundleDisplayName</key><string>Import karty</string>
  <key>CFBundleIdentifier</key><string>org.importkarty.app</string>
  <key>CFBundleExecutable</key><string>ImportKarty</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERZE</string>
  <key>CFBundleVersion</key><string>$(date +%Y%m%d%H%M)</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
codesign --force --deep -s - "$NEW"   # ad-hoc podpis, jen pro tento Mac

mkdir -p "$CIL"
if [ -e "$APP" ]; then
  ARCH="$HOME/Library/Caches/import-karty-app"
  mkdir -p "$ARCH"
  mv "$APP" "$ARCH/Import karty $(date +%Y%m%d-%H%M%S).app"
fi
mv "$NEW" "$APP"
# zpětná kontrola
test -x "$APP/Contents/MacOS/ImportKarty"
test -s "$APP/Contents/Resources/napoveda.txt"
test -s "$APP/Contents/Resources/import-karty.py"
codesign --verify "$APP"
echo "Postaveno: $APP"
