#!/usr/bin/env python3
"""karta-pripojena.py: po zasunutí paměťové karty otevře aplikaci Import karty.

Spouští ho launchd agent `org.importkarty.auto` (StartOnMount = při každém připojení
jakéhokoli svazku; instaluje `auto-otevirani.sh zapnout`). Skript sám rozhodne, jestli
přibyla KARTA:
  - svazek přímo v /Volumes se složkou DCIM v kořeni,
  - ne svazek cíle, ne chráněný disk z konfigurace, ne pevný interní disk,
    ne svazek na stejném fyzickém disku jako cíl, síťové svazky ne (diskutil je nezná).
Když přibyla karta, kterou ještě neviděl, zapíše požadavek a otevře aplikaci. Aplikace pak
sama pustí „Ukaž plán“ (nic nekopíruje, výchozí), nebo s "auto_import": true rovnou kopii
(spust-kopii.sh --auto) a zbytek dokončí auto-import.py.
Známé omezení (2.0.2): karta zasunutá, zatímco běží kopie jiné karty, se zapíše jako viděná
a sama se po doběhnutí nezkopíruje; je nutné ji vysunout a zasunout znovu.

Neotevírá:
  - když nepřibyla žádná nová karta (mount Time Machine, NASu, cílového disku ...),
  - pro kartu, která už jednou otevření vyvolala a pořád je připojená (identita = VolumeUUID),
    po vysunutí se zapomene, takže další zasunutí otevře znovu,
  - když běží kopie (pgrep „import-karty.py --kopirovat“ nebo živý zámek spust-kopii.sh),
  - když je automatické otevírání vypnuté (přepínač v aplikaci, klíč autoOtevirat v
    předvolbách org.importkarty.app).
Dvě karty najednou = jedno otevření: běhy se řadí zámkem a před skenem se čeká PRODLEVA s.

Žádný jazykový model: rozhodnutí je čistě deterministické (souborový systém + diskutil).
Nic nemaže, na kartu nesahá, nic neodesílá.

Proměnné pro test v sandboxu: IMPORT_KARTY_VOLUMES, _AUTO_DIR, _LOG, _AUTO_LOG,
_OTEVRI (příkaz místo open, dostane cestu k aplikaci), _DOMENA, _PRODLEVA, _VZOR, _APP,
_DISKUTIL_VYPNOUT=1 (bez diskutil: identita = cesta, pro falešné složky).

    karta-pripojena.py              # běh z launchd
    karta-pripojena.py --zapamatuj  # připojené karty vzít za viděné, nic neotevírat
"""
import fcntl
import json
import os
import plistlib
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import ik_config  # noqa: E402

CFG = ik_config.nacti()
E = os.environ
HOME = os.path.expanduser("~")
VOLUMES = E.get("IMPORT_KARTY_VOLUMES", "/Volumes")
AUTO_DIR = E.get("IMPORT_KARTY_AUTO_DIR", HOME + "/Library/Application Support/Import karty")
STAV = os.path.join(AUTO_DIR, "videne-karty.json")
POZADAVEK = os.path.join(AUTO_DIR, "nahled.pozadavek")   # aplikace ho hlídá každou sekundu
ZAMEK = os.path.join(AUTO_DIR, "karta-pripojena.lock")
KOPIE_LOG = E.get("IMPORT_KARTY_LOG", HOME + "/Library/Logs/import-karty.log")
KOPIE_ZAMEK = KOPIE_LOG + ".lock"                         # shlock ze spust-kopii.sh (obsahuje PID)
AUTO_LOG = E.get("IMPORT_KARTY_AUTO_LOG", HOME + "/Library/Logs/import-karty-auto.log")
VZOR = E.get("IMPORT_KARTY_VZOR", "import-karty.py --kopirovat")  # bez kotvy $, proces má parametry
APP = E.get("IMPORT_KARTY_APP", "/Applications/Import karty.app")
DOMENA = E.get("IMPORT_KARTY_DOMENA", "org.importkarty.app")
PRODLEVA = float(E.get("IMPORT_KARTY_PRODLEVA", "5"))
BEZ_DISKUTIL = E.get("IMPORT_KARTY_DISKUTIL_VYPNOUT") == "1"
# Svazek cíle a chráněné disky nejsou kartou nikdy, i kdyby na nich ležela složka DCIM.
SVAZEK_CILE = ik_config.svazek_cile(CFG["cil"])
ZNAME = {"Macintosh HD", "Recovery"} | set(CFG["chranene_disky"]) | (
    {os.path.basename(SVAZEK_CILE)} if SVAZEK_CILE else set())


def log(zprava):
    os.makedirs(os.path.dirname(AUTO_LOG), exist_ok=True)
    with open(AUTO_LOG, "a", encoding="utf-8") as f:
        f.write("{} {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), zprava))


def diskutil(cesta):
    try:
        r = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", cesta],
                           capture_output=True, timeout=20)
        return plistlib.loads(r.stdout) if r.returncode == 0 else None
    except Exception:
        return None


def karty():
    """{identita: cesta} pro připojené karty."""
    out = {}
    cil = None if (BEZ_DISKUTIL or not SVAZEK_CILE) else diskutil(SVAZEK_CILE)
    k_disk = (cil or {}).get("ParentWholeDisk")
    try:
        jmena = sorted(os.listdir(VOLUMES))
    except OSError:
        return out
    for jm in jmena:
        cesta = os.path.join(VOLUMES, jm)
        if jm.startswith(".") or jm in ZNAME:
            continue
        if os.path.islink(cesta) or not os.path.isdir(os.path.join(cesta, "DCIM")):
            continue
        if BEZ_DISKUTIL:
            out[cesta] = cesta
            continue
        i = diskutil(cesta)
        if not i:                       # síťový svazek (NAS) nebo něco, co diskutil nezná
            continue
        if i.get("MountPoint") != cesta:
            continue
        if i.get("Internal") and not i.get("RemovableMedia"):
            continue                    # pevný interní disk; vestavěná SD čtečka je Internal + RemovableMedia
        if k_disk and i.get("ParentWholeDisk") == k_disk:
            continue
        ident = i.get("VolumeUUID") or "{}|{}".format(i.get("DeviceIdentifier"), jm)
        out[ident] = cesta
    return out


def kopie_bezi():
    if subprocess.run(["/usr/bin/pgrep", "-f", VZOR], capture_output=True).returncode == 0:
        return True
    try:
        pid = int(open(KOPIE_ZAMEK).read().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def zapnuto():
    r = subprocess.run(["/usr/bin/defaults", "read", DOMENA, "autoOtevirat"],
                       capture_output=True, text=True)
    return not (r.returncode == 0 and r.stdout.strip() in ("0", "false", "NO"))


def nacti_stav():
    try:
        return set(json.load(open(STAV, encoding="utf-8")).get("videne", []))
    except (OSError, ValueError):
        return set()


def uloz_stav(videne):
    tmp = STAV + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"videne": sorted(videne), "zmeneno": time.strftime("%Y-%m-%d %H:%M:%S")}, f,
                  ensure_ascii=False, indent=1)
    os.replace(tmp, STAV)


def jeden_sken():
    """Jedno rozhodnutí nad aktuálním stavem /Volumes. Vrací návratový kód."""
    ted = karty()
    videne = nacti_stav() & set(ted)        # vysunuté karty zapomenout
    nove = {k: v for k, v in ted.items() if k not in videne}
    uloz_stav(videne | set(nove))
    if not nove:
        log("změna svazků, žádná nová karta (připojené karty: {})".format(len(ted)))
        return 0
    jmena = ", ".join(sorted(nove.values()))
    if not zapnuto():
        log("nová karta {}, automatické otevírání je vypnuté".format(jmena))
        return 0
    if kopie_bezi():
        log("nová karta {}, běží kopie, neotevírám".format(jmena))
        return 0
    with open(POZADAVEK, "w", encoding="utf-8") as f:
        f.write("{}\n{}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), jmena))
    prikaz = E.get("IMPORT_KARTY_OTEVRI")
    cmd = [prikaz, APP] if prikaz else ["/usr/bin/open", "-a", APP]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        log("CHYBA: aplikace se neotevřela ({}): {}".format(r.returncode, (r.stderr or "").strip()))
        return 1
    log("nová karta {}, otevřena aplikace{}".format(
        jmena, " (kopie a import samy)" if CFG.get("auto_import") else " s náhledem"))
    return 0


def svazky():
    try:
        return sorted(os.listdir(VOLUMES))
    except OSError:
        return []


def barvy_na_pozadi():
    """Čekající červené složky (po-kopii.py barvy) zkusit i při změně svazků.
    Odpojeně a bez čekání: když nic nečeká, skončí za zlomek sekundy; zapisuje jen při
    zavřeném Lightroomu. Jen když existuje cervene.json (bez něj není co dělat)."""
    if E.get("IMPORT_KARTY_BARVY_VYPNOUT") == "1" or not os.path.exists(os.path.join(AUTO_DIR, "cervene.json")):
        return
    try:
        subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "po-kopii.py"),
                          "barvy"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        log("po-kopii.py barvy se nespustil: {}".format(e))


def main():
    os.makedirs(AUTO_DIR, exist_ok=True)
    if "--zapamatuj" not in sys.argv:
        barvy_na_pozadi()
    with open(ZAMEK, "w") as zf:
        fcntl.flock(zf, fcntl.LOCK_EX)          # souběžné běhy (dvě karty naráz) se řadí
        if "--zapamatuj" in sys.argv:
            ted = karty()
            uloz_stav(set(ted))
            print("Zapamatováno: {}".format(", ".join(sorted(ted.values())) or "žádná karta"))
            log("zapamatováno bez otevření: {}".format(", ".join(sorted(ted.values())) or "-"))
            return 0
        time.sleep(PRODLEVA)                    # počkat, až se připojí i druhá karta
        # launchd zahodí mount, který přijde, zatímco skript běží (test 26. 12. 2026: karta
        # zasunutá během běhu po vysunutí jiné se neotevřela). Proto po skenu ještě chvíli
        # hlídat /Volumes sám a při změně skenovat znovu. Druhé otevření = aplikace jen
        # pustí plán znovu i s další kartou.
        rc = 0
        for _ in range(6):
            pred = svazky()
            rc = jeden_sken() or rc
            time.sleep(PRODLEVA)
            if svazky() == pred:
                break
        return rc


if __name__ == "__main__":
    sys.exit(main())
