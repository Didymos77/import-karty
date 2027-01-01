#!/bin/bash
# spust-kopii.sh: ostrá kopie import-karty.py odpojeně od okna, s logem.
# Volá ji aplikace „Import karty“ (tlačítko Kopírovat); jde pustit i z terminálu nebo launcheru.
#
# Proč odpojeně: kopie běží v nové relaci (setsid), přežije zavření okna i aplikace.
# Logiku ani pojistky kopie neobsahuje, ty jsou jen v import-karty.py.
# Použití: spust-kopii.sh [--od 15.12.]
# Výstup: ~/Library/Logs/import-karty.log (každý běh = blok „=== START“ ... „=== KONEC … kód N“).
# Kód: 0 kopie spuštěna, 3 kopie nebo kontrola karty už běží, 1 nespustila se.
# Po úspěšném konci (kód 0) pustí po-kopii.py zpracuj (volitelně Lightroom, karta zakázky, červená).
# 2.0: `spust-kopii.sh --auto` = kopie spuštěná sama po zasunutí karty ("auto_import": true).
# Řádek START dostane značku [auto] (aplikace se pak neptá „Vysunout kartu?“) a po konci běhu,
# úspěšném i neúspěšném, se odpojeně pustí auto-import.py dokonci: vysunutí karty, volitelně
# Lightroom, ověření počtu, volba Zavřít / Prohlížet, červená, jedna věta. Zámek kopie se tím nedrží.
# Proměnné IMPORT_KARTY_SKRIPT / _LOG / _VZOR / _PYTHON pro test nebo jiné umístění.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
# import-karty.py leží vedle (balíček aplikace) nebo o složku výš (repozitář)
if [ -f "$HERE/import-karty.py" ]; then VYCHOZI_SKRIPT="$HERE/import-karty.py"; else VYCHOZI_SKRIPT="$HERE/../import-karty.py"; fi
SKRIPT="${IMPORT_KARTY_SKRIPT:-$VYCHOZI_SKRIPT}"
LOG="${IMPORT_KARTY_LOG:-$HOME/Library/Logs/import-karty.log}"
VZOR="${IMPORT_KARTY_VZOR:-import-karty.py --kopirovat}"   # bez kotvy $: proces má parametry
LOCK="${LOG}.lock"
# plná cesta: aplikace z Docku nemá Homebrew v PATH
PY="${IMPORT_KARTY_PYTHON:-}"
if [ -z "$PY" ]; then
  for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    [ -x "$p" ] && { PY="$p"; break; }
  done
fi

if [ "${1:-}" = "--auto" ]; then
  shift
  export IMPORT_KARTY_AUTO=1
fi

if [ "${1:-}" = "--uvnitr" ]; then
  shift
  # shlock: atomický zámek s PID, mrtvý PID pozná sám (nic se nemusí mazat)
  if ! /usr/bin/shlock -f "$LOCK" -p $$; then
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') druhé spuštění odmítnuto, kopie už běží" >> "$LOG"
    exit 3
  fi
  echo "=== START $(date '+%Y-%m-%d %H:%M:%S') import-karty.py --kopirovat $*${IMPORT_KARTY_AUTO:+ [auto]}" >> "$LOG"
  /usr/bin/caffeinate -ims "$PY" -u "$SKRIPT" --kopirovat "$@" >> "$LOG" 2>&1 < /dev/null
  rc=$?
  echo "=== KONEC $(date '+%Y-%m-%d %H:%M:%S') kód $rc" >> "$LOG"
  # Po úspěchu: fronta pro Lightroom, kontrola karty zakázky, červená složka (vše volitelné).
  # Vlastní log a stav (po-kopii.txt), do logu kopie nepíše: aplikace bere výslednou větu
  # z jeho posledního řádku. Kopii samotnou to nijak neovlivní.
  if [ $rc -eq 0 ] && [ -z "${IMPORT_KARTY_PO_KOPII_VYPNOUT:-}" ]; then
    PO="${IMPORT_KARTY_PO_KOPII:-$HERE/po-kopii.py}"
    "$PY" "$PO" zpracuj >> "${IMPORT_KARTY_PO_LOG:-$HOME/Library/Logs/import-karty-po-kopii.log}" 2>&1 < /dev/null
  fi
  # 2.0: automatický import dokončí odpojený auto-import.py (tady by držel zámek kopie
  # i desítky minut, než Lightroom přidá fotky a zavře se).
  if [ -n "${IMPORT_KARTY_AUTO:-}" ]; then
    AI="${IMPORT_KARTY_AUTO_IMPORT:-$HERE/auto-import.py}"
    nohup /usr/bin/perl -MPOSIX -e 'POSIX::setsid(); exec @ARGV' "$PY" "$AI" dokonci \
      >> "${IMPORT_KARTY_AUTO_LOG2:-$HOME/Library/Logs/import-karty-auto-import.log}" 2>&1 < /dev/null &
  fi
  exit $rc
fi

# 2.1: kontrola zdraví karty (kontrola-karty.py) čte tutéž kartu; souběh by zpomalil obojí
if /usr/bin/pgrep -f "${IMPORT_KARTY_VZOR_KONTROLA:-kontrola-karty.py zkontroluj}" >/dev/null 2>&1; then
  echo "Běží kontrola karty, kopii nespouštím. Pusť ji, až kontrola doběhne (obvykle do minuty)."
  exit 3
fi
if /usr/bin/pgrep -f "$VZOR" >/dev/null 2>&1; then
  echo "Kopie už běží, druhou nespouštím. Průběh je v aplikaci Import karty (log $LOG)."
  exit 3
fi
mkdir -p "$(dirname "$LOG")"
# setsid v nové relaci + nohup: zavření okna ani aplikace kopii nezabije
nohup /usr/bin/perl -MPOSIX -e 'POSIX::setsid(); exec @ARGV' /bin/bash "$0" --uvnitr "$@" >/dev/null 2>&1 < /dev/null &
sleep 2
if /usr/bin/pgrep -f "$VZOR" >/dev/null 2>&1; then
  echo "Kopie běží na pozadí. Okno můžeš zavřít, doběhne sama. Průběh a výsledek ukáže aplikace Import karty."
  exit 0
fi
# Mohla už skončit (prázdná karta, chybí --od): ukaž konec posledního bloku
if tail -n 1 "$LOG" 2>/dev/null | grep -q '^=== KONEC'; then
  awk '/^=== START/{b=""} {b=b $0 "\n"} END{printf "%s", b}' "$LOG"
  exit 0
fi
echo "Kopie se nespustila. Log: $LOG"
exit 1
