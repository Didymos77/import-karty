#!/bin/bash
# build.sh: postaví „Import karty.app“ (bez Xcode projektu, jen swiftc z Command Line Tools).
# Skripty (import-karty.py, ik_config.py, spust-kopii.sh, po-kopii.py, karta-pripojena.py,
# auto-otevirani.sh, auto-import.py, lr-spust.py, kontrola-karty.py) se zkopírují do Contents/Resources,
# pomocníci lr-zavri a zavri-aplikace (Swift) do Contents/MacOS. Aplikace je pak samostatná.
# Podpis: stálá lokální identita (výchozí název „Import karty local signing“, jiný přes
# IMPORT_KARTY_PODPIS; založí ji app/vytvor-podpis.sh). Bez ní ad hoc podpis s varováním:
# ad hoc má po každém buildu jiný otisk a macOS se pak znovu ptá na souhlasy (Vyměnitelné svazky).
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
PY="${IMPORT_KARTY_PYTHON:-}"
if [ -z "$PY" ]; then
  for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    [ -x "$p" ] && { PY="$p"; break; }
  done
fi

# Brána: auto-import nic nemaže, kartu vysouvá jen po pojistkách, zavírá jen Lightroom, který
# sám spustil (lr-zavri, terminate, bez Apple Events), katalog nečte za běhu Lightroomu ani
# s immutable, a nic volitelného (automatický import, tlačítka, seznamy aplikací) není
# výchozí zapnuté ani natvrdo v kódu. Když neprojde, build skončí.
"$PY" "$HERE/auto-import.py" --check
# Brána (2.1): kontrola karty smí kartu jen číst. Když čtecí část obsahuje zápis, build neprojde.
"$PY" "$HERE/kontrola-karty.py" --check

swiftc -O -parse-as-library -target "$(uname -m)-apple-macos14.0" \
  -o "$NEW/Contents/MacOS/ImportKarty" "$HERE/ImportKarty.swift"
# pomocníci: slušné zavření Lightroomu a pozastavení aplikací (NSRunningApplication.terminate)
swiftc -O -target "$(uname -m)-apple-macos14.0" -o "$NEW/Contents/MacOS/lr-zavri" "$HERE/lr-zavri.swift"
swiftc -O -target "$(uname -m)-apple-macos14.0" -o "$NEW/Contents/MacOS/zavri-aplikace" "$HERE/zavri-aplikace.swift"
cp "$HERE/napoveda.txt" "$NEW/Contents/Resources/napoveda.txt"
cp "$ROOT/import-karty.py" "$ROOT/ik_config.py" "$NEW/Contents/Resources/"
for f in spust-kopii.sh po-kopii.py karta-pripojena.py auto-otevirani.sh auto-import.py lr-spust.py kontrola-karty.py; do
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
PODPIS="${IMPORT_KARTY_PODPIS:-Import karty local signing}"
ID_PODPIS="$(security find-identity -p codesigning ${IMPORT_KARTY_KLICENKA:+"$IMPORT_KARTY_KLICENKA"} 2>/dev/null \
  | awk -v n="\"$PODPIS\"" 'index($0, n) {print $2; exit}')"
if [ -n "$ID_PODPIS" ]; then
  codesign --force --deep -s "$ID_PODPIS" ${IMPORT_KARTY_KLICENKA:+--keychain "$IMPORT_KARTY_KLICENKA"} "$NEW"
  echo "Podpis: stálá identita „${PODPIS}“ (souhlasy macOS platí i po dalším buildu)."
else
  codesign --force --deep -s - "$NEW"
  echo "POZOR: podpis ad hoc (identita „${PODPIS}“ v klíčence není). macOS se po každém novém buildu"
  echo "       znovu zeptá na přístup ke kartě (Vyměnitelné svazky). Jednou pusť app/vytvor-podpis.sh."
fi

mkdir -p "$CIL"
if [ -e "$APP" ]; then
  ARCH="$HOME/Library/Caches/import-karty-app"
  mkdir -p "$ARCH"
  mv "$APP" "$ARCH/Import karty $(date +%Y%m%d-%H%M%S).app"
fi
mv "$NEW" "$APP"
# zpětná kontrola
test -x "$APP/Contents/MacOS/ImportKarty"
test -x "$APP/Contents/MacOS/lr-zavri"
test -x "$APP/Contents/MacOS/zavri-aplikace"
test -s "$APP/Contents/Resources/auto-import.py"
test -s "$APP/Contents/Resources/lr-spust.py"
test -s "$APP/Contents/Resources/kontrola-karty.py"
# lr-zavri na aplikaci, která Lightroom není (Finder), nesmí nic zavřít: kód 3
FINDER="$(pgrep -x Finder | head -1 || true)"
if [ -n "$FINDER" ]; then
  set +e; "$APP/Contents/MacOS/lr-zavri" "$FINDER" >/dev/null; rc=$?; set -e
  [ $rc -eq 3 ] || { echo "lr-zavri: Finder (není Lightroom) vrátil $rc místo 3"; exit 1; }
fi
# zavri-aplikace Finder ani Lightroom nezavře nikdy
"$APP/Contents/MacOS/zavri-aplikace" com.apple.finder com.adobe.LightroomClassicCC7 \
  | grep -c '^chraneno ' | grep -qx 2 || { echo "zavri-aplikace: chráněné aplikace neodmítl"; exit 1; }
test -s "$APP/Contents/Resources/napoveda.txt"
test -s "$APP/Contents/Resources/import-karty.py"
codesign --verify "$APP"
if [ -n "$ID_PODPIS" ]; then
  codesign -d -r- "$APP" 2>&1 | grep -q "certificate leaf" \
    || { echo "Podpis: aplikace nemá stálý požadavek podpisu (certificate leaf)"; exit 1; }
fi
echo "Postaveno: $APP"
