#!/bin/bash
# Zkopíruje plugin Import karty do Lightroom Classic. Projeví se po restartu Lightroomu.
# Existující instalaci nepřepíše naslepo: starou verzi odsune vedle (.zaloha-<čas>).
set -euo pipefail
ZDROJ="$(cd "$(dirname "$0")" && pwd)/ImportKarty.lrplugin"
MODULY="$HOME/Library/Application Support/Adobe/Lightroom/Modules"
CIL="$MODULY/ImportKarty.lrplugin"
mkdir -p "$MODULY"
if [ -e "$CIL" ]; then mv "$CIL" "$CIL.zaloha-$(date +%Y%m%d-%H%M%S)"; fi
mkdir -p "$CIL"
cp "$ZDROJ"/*.lua "$CIL/"
diff -r "$ZDROJ" "$CIL" && echo "OK: plugin Import karty nainstalovaný, restartuj Lightroom."
