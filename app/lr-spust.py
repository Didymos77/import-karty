#!/usr/bin/env python3
"""lr-spust.py: start Lightroom Classic for the "Lr" / "Lr deep" buttons and for the automatic
import (Import karty 2.0). Optionally pauses apps while Lightroom runs and restores them after.

Model: none. Deterministic (pgrep, open, zavri-aplikace). Deletes nothing, sends nothing.

    lr-spust.py lr   [--katalog PATH] [--pozadi]   # Lightroom + pause "lightroom.pozastavit"
    lr-spust.py deep [--katalog PATH] [--pozadi]   # also "lightroom.pozastavit_deep"
    lr-spust.py hlidej                              # detached watcher (started automatically)
    lr-spust.py stav

Apps to pause are bundle ids from the config ONLY (default: none, so both buttons just start
Lightroom). They are closed with a normal Quit through zavri-aplikace (NSRunningApplication
.terminate, no Apple Event, no kill); an app that refuses stays open. After Lightroom quits
the watcher restarts, hidden (open -g -j), those listed in "lightroom.obnovit" (null = all
that were closed). "Lr deep" while Lightroom already runs as "Lr" closes the extra apps once;
the other way round nothing is reopened until Lightroom quits.
--pozadi: do not bring Lightroom to the front; if it is not running, start it in the
background (open -g), so a starting Lightroom does not steal keystrokes from another window.
--katalog: open this catalog when Lightroom is not running yet (automatic import).

State: <AUTO>/lr-pauza.json (mode, closed apps). Log: ~/Library/Logs/import-karty-lr.log.
Exit: 0 Lightroom runs, 1 it did not start within 90 s, 2 bad usage.
Test-only variables: IMPORT_KARTY_AUTO_DIR, IMPORT_KARTY_LR_VZOR, LR_SPUST_OTEVRI (command
instead of /usr/bin/open), IMPORT_KARTY_ZAVRI_APLIKACE, IMPORT_KARTY_LR_LOG,
IMPORT_KARTY_LR_KROK, IMPORT_KARTY_LR_START_S.
"""
import datetime as dt
import fcntl
import json
import os
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import ik_config  # noqa: E402

CFG = ik_config.nacti()
LR = CFG["lightroom"]
E = os.environ
HOME = os.path.expanduser("~")
AUTO_DIR = E.get("IMPORT_KARTY_AUTO_DIR", HOME + "/Library/Application Support/Import karty")
STAV = os.path.join(AUTO_DIR, "lr-pauza.json")
ZAMEK_HLIDACE = os.path.join(AUTO_DIR, "lr-pauza.lock")
LOG = E.get("IMPORT_KARTY_LR_LOG", HOME + "/Library/Logs/import-karty-lr.log")
LR_ID = "com.adobe.LightroomClassicCC7"
# bez kotvy $: Lightroom může běžet s parametry za cestou
LR_VZOR = E.get("IMPORT_KARTY_LR_VZOR", "Adobe Lightroom Classic.app/Contents/MacOS/Adobe Lightroom Classic")
OTEVRI = shlex.split(E.get("LR_SPUST_OTEVRI", "/usr/bin/open"))
ZAVRI_APLIKACE = E.get("IMPORT_KARTY_ZAVRI_APLIKACE",
                       os.path.normpath(os.path.join(HERE, "..", "MacOS", "zavri-aplikace")))
KROK = float(E.get("IMPORT_KARTY_LR_KROK", "5"))
START_S = float(E.get("IMPORT_KARTY_LR_START_S", "90"))


def log(zprava):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("{} {}\n".format(dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), zprava))


def jmeno(rezim):
    return "Lr deep" if rezim == "deep" else "Lr"


def seznam(klic):
    v = LR.get(klic) or []
    return [x for x in v if isinstance(x, str) and x.strip()]


def lr_bezi():
    return subprocess.run(["/usr/bin/pgrep", "-f", LR_VZOR], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def nacti():
    try:
        with open(STAV, encoding="utf-8") as f:
            d = json.load(f)
        return {"rezim": d.get("rezim", ""), "zavreno": list(d.get("zavreno", []))}
    except (OSError, ValueError):
        return {"rezim": "", "zavreno": []}


def uloz(d):
    os.makedirs(AUTO_DIR, exist_ok=True)
    text = json.dumps(d, ensure_ascii=False, indent=1) + "\n"
    tmp = STAV + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, STAV)
    with open(STAV, encoding="utf-8") as f:   # zpětné čtení: ticho není důkaz
        if f.read() != text:
            raise SystemExit("CHYBA: zápis {} se nepovedl".format(STAV))


def pozastav(ids):
    """Zavře aplikace z konfigurace (zavri-aplikace), vrátí bundle id těch, které se zavřely."""
    if not ids:
        return []
    if not os.access(ZAVRI_APLIKACE, os.X_OK):
        log("zavri-aplikace chybí ({}), nic nepozastavuji".format(ZAVRI_APLIKACE))
        return []
    r = subprocess.run([ZAVRI_APLIKACE] + ids, capture_output=True, text=True, timeout=30 + 12 * len(ids))
    zavreno = [x.split(" ", 1)[1] for x in r.stdout.split("\n") if x.startswith("zavreno ")]
    log("pozastavení: {}".format(" | ".join(x for x in r.stdout.split("\n") if x) or "nic"))
    return zavreno


def spust_hlidace():
    subprocess.Popen(["/usr/bin/nohup", sys.executable, os.path.abspath(__file__), "hlidej"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                     start_new_session=True)


def po_startu(rezim):
    """Pozastavení podle režimu a zápis stavu. Lr deep za běhu Lr dodělá jen rozdíl."""
    d = nacti()
    ids = seznam("pozastavit") + (seznam("pozastavit_deep") if rezim == "deep" else [])
    ids = [x for i, x in enumerate(ids) if x not in ids[:i]]
    zavreno = pozastav(ids)
    d["zavreno"] = d["zavreno"] + [x for x in zavreno if x not in d["zavreno"]]
    d["rezim"] = "deep" if (rezim == "deep" or d.get("rezim") == "deep") else "lr"
    uloz(d)
    if d["zavreno"]:
        spust_hlidace()
    return zavreno


def spust(rezim, katalog, pozadi):
    if lr_bezi():
        if not pozadi:
            subprocess.run(OTEVRI + ["-b", LR_ID], capture_output=True)
        z = po_startu(rezim)
        print("Lightroom už běží, režim {}.{}".format(jmeno(nacti()["rezim"]),
              " Pozastaveno: {}.".format(", ".join(z)) if z else ""))
        return 0
    d = nacti()
    d["rezim"] = ""        # nový start Lightroomu nedědí režim z minula
    uloz(d)
    cmd = OTEVRI + (["-g"] if pozadi else []) + ["-b", LR_ID]
    if katalog and os.path.exists(katalog):
        cmd.append(katalog)
    r = subprocess.run(cmd, capture_output=True, text=True)
    log("spuštění Lightroomu ({}): kód {} {}".format(jmeno(rezim), r.returncode, (r.stdout + r.stderr).strip()))
    konec = time.time() + START_S
    while time.time() < konec:
        if lr_bezi():
            z = po_startu(rezim)
            print("Lightroom startuje, režim {}.{}".format(jmeno(rezim),
                  " Pozastaveno: {}.".format(", ".join(z)) if z else ""))
            return 0
        time.sleep(1)
    print("Lightroom do {} s nenaběhl.".format(int(START_S)))
    return 1


def hlidej():
    """Po zavření Lightroomu spustí zpátky pozastavené aplikace (skrytě). Jeden hlídač naráz."""
    os.makedirs(AUTO_DIR, exist_ok=True)
    f = open(ZAMEK_HLIDACE, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0
    # Lightroom může teprve startovat
    start = time.time()
    while not lr_bezi() and time.time() - start < 120:
        time.sleep(KROK)
    while lr_bezi():
        time.sleep(KROK)
    d = nacti()
    obnovit = LR.get("obnovit")
    vratit = [x for x in d["zavreno"] if obnovit is None or x in obnovit]
    for x in vratit:
        r = subprocess.run(OTEVRI + ["-g", "-j", "-b", x], capture_output=True, text=True)
        log("obnoveno {}: kód {}".format(x, r.returncode))
    vynechano = [x for x in d["zavreno"] if x not in vratit]
    log("Lightroom zavřen: obnoveno {}, nespouštím {}".format(", ".join(vratit) or "nic",
                                                           ", ".join(vynechano) or "nic"))
    uloz({"rezim": "", "zavreno": []})
    return 0


def main():
    a = sys.argv[1:]
    if not a or a[0] not in ("lr", "deep", "hlidej", "stav"):
        print("Použití: lr-spust.py lr|deep [--katalog CESTA] [--pozadi] | hlidej | stav")
        return 2
    if a[0] == "hlidej":
        return hlidej()
    if a[0] == "stav":
        d = nacti()
        print("Lightroom {}, režim {}, pozastaveno: {}".format(
            "běží" if lr_bezi() else "neběží", jmeno(d["rezim"]) if d["rezim"] else "-",
            ", ".join(d["zavreno"]) or "nic"))
        return 0
    katalog = None
    if "--katalog" in a:
        i = a.index("--katalog")
        if i + 1 >= len(a):
            print("--katalog chce cestu")
            return 2
        katalog = os.path.expanduser(a[i + 1])
    return spust(a[0], katalog, "--pozadi" in a)


if __name__ == "__main__":
    sys.exit(main())
