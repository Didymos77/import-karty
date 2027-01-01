#!/bin/bash
# auto-otevirani.sh: vypínač „otevřít Import karty samo po zasunutí karty“ (s "auto_import": true
# aplikace pak rovnou kopíruje, jinak jen ukáže plán).
#   auto-otevirani.sh stav       # zapnuto/vypnuto, agent načtený?, poslední řádky logu
#   auto-otevirani.sh vypnout    # agent zůstane, jen nic neotevírá (stejné jako přepínač v aplikaci)
#   auto-otevirani.sh zapnout    # zapne; při prvním použití nainstaluje launchd agent
# Přepínač v aplikaci i tenhle příkaz píšou tentýž klíč: defaults org.importkarty.app autoOtevirat.
# Agent: ~/Library/LaunchAgents/org.importkarty.auto.plist, vygeneruje se s cestou ke
# karta-pripojena.py vedle tohoto souboru (v balíčku aplikace nebo v repozitáři).
# Žádný jazykový model, nic neodesílá.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
LABEL=org.importkarty.auto
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOM=org.importkarty.app
PY="${IMPORT_KARTY_PYTHON:-}"
if [ -z "$PY" ]; then
  for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    [ -x "$p" ] && { PY="$p"; break; }
  done
fi

plist() {
  cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<!-- Import karty: po zasunutí karty otevře aplikaci. Generuje auto-otevirani.sh. -->
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>$HERE/karta-pripojena.py</string>
  </array>
  <key>StartOnMount</key><true/>
  <!-- WatchPaths kvůli vysunutí: StartOnMount při odpojení nespustí nic, a vysunutou kartu
       je třeba zapomenout, jinak by ji po novém zasunutí skript bral za viděnou. -->
  <key>WatchPaths</key><array><string>/Volumes</string></array>
  <key>ThrottleInterval</key><integer>2</integer>
  <key>RunAtLoad</key><false/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/import-karty-auto.out.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/import-karty-auto.out.log</string>
</dict>
</plist>
PLIST
}

case "${1:-stav}" in
  vypnout)
    defaults write "$DOM" autoOtevirat -bool false ;;
  zapnout)
    defaults write "$DOM" autoOtevirat -bool true
    mkdir -p "$HOME/Library/LaunchAgents"
    NOVY="$(mktemp)"
    plist > "$NOVY"
    plutil -lint "$NOVY" >/dev/null
    if ! cmp -s "$NOVY" "$PLIST"; then
      [ -e "$PLIST" ] && cp "$PLIST" "$PLIST.zaloha-$(date +%Y%m%d-%H%M%S)"
      cp "$NOVY" "$PLIST"
      launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    fi
    rm -f "$NOVY"
    if ! launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
      launchctl bootstrap "gui/$(id -u)" "$PLIST"
      # karty, které už jsou zasunuté, neotvírat zpětně
      "$PY" "$HERE/karta-pripojena.py" --zapamatuj
    fi ;;
  stav) ;;
  *) echo "Použití: $0 stav|zapnout|vypnout"; exit 2 ;;
esac
v=$(defaults read "$DOM" autoOtevirat 2>/dev/null || echo 1)
[ "$v" = "0" ] && echo "Automatické otevírání: VYPNUTO" || echo "Automatické otevírání: zapnuto"
launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 && echo "Agent $LABEL: načtený" || echo "Agent $LABEL: NENÍ načtený"
tail -n 3 "$HOME/Library/Logs/import-karty-auto.log" 2>/dev/null || true
