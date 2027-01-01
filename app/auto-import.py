#!/usr/bin/env python3
"""auto-import.py: inserted card = everything on its own (Import karty 2.0).

Model: none. Everything is deterministic (copy log, plugin queue, pgrep, diskutil, SQLite
read-only). A language model would add nothing here and cost tokens on every card.

Switched on by "auto_import": true in the config (default false = card insert only shows the
plan, as in 1.x). Chain:
karta-pripojena.py (launchd) -> app runs spust-kopii.sh --auto -> copy (import-karty.py,
SHA-256 of every file against the card) -> po-kopii.py zpracuj (queue for the plugin, red
label waits) -> THIS script, detached, one at a time (flock):
  1. copy did not succeed -> red sentence, card stays inserted, nothing else;
  2. nothing new -> green sentence, Lightroom is not started and the card stays inserted
     (you inserted a known card for a reason; eject it with the button);
  3. eject the card (only volumes from the "Karty:" line of the same run, with DCIM, never the
     destination volume, a protected disk, a fixed internal disk or a volume on the same
     physical disk as the destination; same guards as the app);
  4. without "lightroom.fronta" the run ends here (copy + verify + eject);
  5. Lightroom not running -> start it in the background (lr-spust.py lr --pozadi, with
     "lightroom.katalog" when set); running -> leave it alone;
  6. wait until the Import karty plugin has processed the queue (.zpracovano + .vysledek,
     at most 30 min) and VERIFY the count: added + already there = queued = copied;
  7. Lightroom started by the import: the app asks "Zavřít Lightroom" (close) or "Prohlížet
     fotky" (browse). Without an answer nothing is closed. Only the Lightroom this script
     started (PID remembered at start) is closed, and only through lr-zavri
     (NSRunningApplication.terminate = a normal Quit with Lightroom's own catalog backup
     dialog; no Apple Event, no kill). A Lightroom that was running before the card, or that
     the user started during the copy, is never closed. After "Prohlížet fotky" the app keeps
     offering "Zavřít Lightroom" (nabidka=zavrit) with the same guards;
  8. after Lightroom is closed: red folder label (po-kopii.barvy, optional, with catalog
     backup) and an independent catalog check: every queued file that is still where it was
     copied must be in the catalog. Files the user moved or deleted in Lightroom meanwhile are
     the user's work, not an import error. The catalog runs in WAL mode, so it is read ONLY
     after Lightroom has quit (mode=ro, never immutable=1; over_katalog refuses otherwise).
     Without "lightroom.katalog" the independent check is skipped (the plugin count stays);
  9. one sentence: green "Hotovo ...", or red "Nesedí: ..." (plus a macOS notification).
Steps 7 and 8 are done by the detached watcher `cekej` (every 3 s, at most 24 h): it reads
the choice written by the app (<AUTO>/auto-volba.txt), waits until Lightroom has quit and
rewrites the sentence.

Output for the app: <AUTO>/auto-import.txt (id = "=== START" line, stav=bezi|volba|ok|ceka|chyba,
veta=..., krok=... one per line, nabidka=zavrit). Log: ~/Library/Logs/import-karty-auto-import.log.
Deletes nothing, never touches photos (only reads the list from the queue), writes to the
catalog only through po-kopii.barvy (and only when "lightroom.cervena_slozka" is on).
Sends nothing anywhere.

    auto-import.py dokonci   # spust-kopii.sh --auto, after the copy (also a failed one)
    auto-import.py cekej     # watcher: Lightroom stayed open
    auto-import.py stav
    auto-import.py --check   # gate for build.sh

Test-only variables: all of po-kopii.py, plus IMPORT_KARTY_LR_SPUST, _LR_ZAVRI (commands;
_LR_ZAVRI gets the PID as last argument), _HLIDAC_KROK, _VOLUMES, _CILOVY_SVAZEK,
_AUTO_LOG2, _CEKANI_FRONTA, _CEKANI_ZAVRENI, _KROK, _OZNAMENI_VYPNOUT=1,
_DISKUTIL_VYPNOUT=1 (eject via `hdiutil detach`, for a disk image in a sandbox).
"""
import datetime as dt
import fcntl
import importlib.util
import json
import os
import plistlib
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("po_kopii", os.path.join(HERE, "po-kopii.py"))
PK = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PK)
ik_config = PK.ik_config

E = os.environ
HOME = os.path.expanduser("~")
CFG = PK.CFG
AUTO_DIR = PK.AUTO_DIR
STAV = os.path.join(AUTO_DIR, "auto-import.txt")
KONTEXT = os.path.join(AUTO_DIR, "auto-import.json")
ZAMEK = os.path.join(AUTO_DIR, "auto-import.lock")
HLIDAC_ZAMEK = os.path.join(AUTO_DIR, "auto-hlidac.lock")
LOG = E.get("IMPORT_KARTY_AUTO_LOG2", HOME + "/Library/Logs/import-karty-auto-import.log")
LR_ID = "com.adobe.LightroomClassicCC7"
# Lightroom se spouští na pozadí (open -g): startující Lightroom vpředu by bral klávesy tomu,
# kdo zrovna píše v jiném okně. Okno volby a „Prohlížet fotky“ ho dopředu dají samy.
LR_SPUST = E.get("IMPORT_KARTY_LR_SPUST", "")
# Zavírání bez Apple Eventu: Apple Event chce souhlas „Automatizace“ (a u ad hoc podpisu po
# každém buildu znovu). lr-zavri (lr-zavri.swift, build.sh ho dá do Contents/MacOS):
# NSRunningApplication.terminate() = normální Quit, dialog zálohy katalogu funguje dál.
LR_ZAVRI_VYCHOZI = os.path.normpath(os.path.join(HERE, "..", "MacOS", "lr-zavri"))
# shlex.quote: cesta vede přes „Import karty.app“ (mezera) a volání pomocníka se dělí shlex.split;
# bez uvozovek vzniklo „/Applications/Import“ a zavření Lightroomu padalo (hlídač zmizel potichu).
LR_ZAVRI = E.get("IMPORT_KARTY_LR_ZAVRI", shlex.quote(LR_ZAVRI_VYCHOZI))
VOLBA = os.path.join(AUTO_DIR, "auto-volba.txt")   # píše aplikace: id=<START>, volba=zavrit|prohlizet
VOLUMES = E.get("IMPORT_KARTY_VOLUMES", "/Volumes")
# Svazek cíle a chráněné disky (stejný zdroj jako karta-pripojena.py a aplikace: konfigurace)
SVAZEK_CILE = E.get("IMPORT_KARTY_CILOVY_SVAZEK", ik_config.svazek_cile(CFG["cil"]) or "")
ZNAME = {"Macintosh HD", "Recovery"} | set(CFG["chranene_disky"]) | (
    {os.path.basename(SVAZEK_CILE)} if SVAZEK_CILE else set())
CEKANI_FRONTA = float(E.get("IMPORT_KARTY_CEKANI_FRONTA", str(30 * 60)))     # addPhoto tisíců fotek
CEKANI_ZAVRENI = float(E.get("IMPORT_KARTY_CEKANI_ZAVRENI", str(15 * 60)))   # zavření + záloha katalogu
KROK = float(E.get("IMPORT_KARTY_KROK", "5"))
HLIDAC_MAX_S = 24 * 3600
BEZ_DISKUTIL = E.get("IMPORT_KARTY_DISKUTIL_VYPNOUT") == "1"
PO_ZAVRENI = ("Nezávislá kontrola počtu v katalogu a červená proběhnou samy, až se Lightroom zavře."
              if PK.CERVENA else "Nezávislá kontrola počtu v katalogu proběhne sama, až se Lightroom zavře.")


def nfc(s):
    return unicodedata.normalize("NFC", s)


def log(zprava):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("{} {}\n".format(dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), zprava))


def souboru(n):
    return "{} {}".format(n, "fotka nebo video" if n == 1 else (
        "fotky a videa" if 2 <= n <= 4 else "fotek a videí"))


# ------------------------------------------------------------------ stav pro aplikaci
class Stav:
    def __init__(self, ident):
        self.id, self.stav, self.veta, self.kroky = ident, "bezi", "", []
        # „zavrit“ = aplikace nabízí „Zavřít Lightroom“ i po volbě Prohlížet (Lightroom spustil
        # import a pořád běží). Každý konec() nabídku ruší, pokud ji výslovně nenechá.
        self.nabidka = ""

    def krok(self, text, zapsat=True):
        self.kroky.append(text)
        log("krok: " + text)
        if zapsat:
            self.uloz()

    def konec(self, stav, veta, nabidka=""):
        self.stav, self.veta, self.nabidka = stav, veta, nabidka
        log("{}: {}".format(stav, veta))
        self.uloz()

    def uloz(self):
        radky = ["id=" + self.id, "stav=" + self.stav, "veta=" + self.veta.replace("\n", " ")]
        if self.nabidka:
            radky.append("nabidka=" + self.nabidka)
        radky += ["krok=" + k.replace("\n", " ") for k in self.kroky]
        PK.zapis_atomicky(STAV, "\n".join(radky) + "\n")   # se zpětným čtením

    @classmethod
    def nacti(cls):
        s = cls("")
        try:
            for r in open(STAV, encoding="utf-8").read().split("\n"):
                k, _, v = r.partition("=")
                if k == "id":
                    s.id = v
                elif k == "stav":
                    s.stav = v
                elif k == "veta":
                    s.veta = v
                elif k == "krok":
                    s.kroky.append(v)
                elif k == "nabidka":
                    s.nabidka = v
        except OSError:
            pass
        return s


def oznam(veta, chyba):
    if E.get("IMPORT_KARTY_OZNAMENI_VYPNOUT") == "1":
        return
    t = veta.replace("\\", "").replace('"', "'")
    # display notification je oznámení, ne ovládání jiné aplikace (souhlas Automatizace nechce)
    subprocess.run(["/usr/bin/osascript", "-e", 'display notification "{}" with title "Import karty"{}'.format(
        t[:230], ' sound name "Basso"' if chyba else "")], capture_output=True)


# ------------------------------------------------------------------ log kopie
def blok_behu():
    """Řádky posledního bloku logu kopie (od „=== START“)."""
    try:
        radky = open(PK.KOPIE_LOG, encoding="utf-8").read().split("\n")
    except OSError:
        return []
    starty = [i for i, r in enumerate(radky) if r.startswith("=== START")]
    return radky[starty[-1]:] if starty else []


def karty_z_bloku(blok):
    for r in blok:
        if r.startswith("Karty: "):
            return [k.strip() for k in r[len("Karty: "):].split(", ") if k.strip()]
    return []


def zkopirovano_z_bloku(blok):
    for r in blok:
        m = re.search(r"Zkopírováno a ověřeno SHA-256: (\d+) soubor", r)
        if m:
            return int(m.group(1))
    return None


# ------------------------------------------------------------------ vysunutí karty
def diskutil(cesta):
    try:
        r = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", cesta], capture_output=True, timeout=20)
        return plistlib.loads(r.stdout) if r.returncode == 0 else None
    except Exception:
        return None


def proc_ne(svazek):
    """Proč tenhle svazek NEsmí být vysunut (None = smí). Stejné pojistky jako Vysouvac.proc_ne."""
    s = os.path.normpath(svazek)
    if not s.startswith(VOLUMES + "/"):
        return "není svazek v {}".format(VOLUMES)
    if SVAZEK_CILE and (s == SVAZEK_CILE or s.startswith(SVAZEK_CILE + "/")):
        return "je to cílový disk"
    if os.path.basename(s) in ZNAME:
        return "je to známý disk, ne karta"
    if not os.path.isdir(os.path.join(s, "DCIM")):
        return "není připojená nebo nemá DCIM"
    if BEZ_DISKUTIL:
        return None
    i = diskutil(s)
    if not i:
        return "diskutil ji nezná"
    if i.get("Internal") and not i.get("RemovableMedia"):
        return "je to interní disk"
    if i.get("MountPoint") and i.get("MountPoint") != s:
        return "není kořen svazku"
    k = diskutil(SVAZEK_CILE) if SVAZEK_CILE else None
    if k and k.get("ParentWholeDisk") and k.get("ParentWholeDisk") == i.get("ParentWholeDisk"):
        return "leží na stejném disku jako cíl"
    return None


def vysun(karty):
    """(věta, ok). Nevysouvá nic, co neprojde proc_ne."""
    if not karty:
        return "Kartu v logu kopie nevidím, nevysouvám nic.", False
    vety, ok = [], True
    for k in karty:
        jm = os.path.basename(k)
        duvod = proc_ne(k)
        if duvod == "není připojená nebo nemá DCIM" and not os.path.exists(k):
            vety.append("{}: už není zasunutá.".format(jm))
            continue
        if duvod:
            vety.append("{}: nevysunuto, {}.".format(jm, duvod))
            ok = False
            continue
        prikaz = ["/usr/bin/hdiutil", "detach", k] if BEZ_DISKUTIL else ["/usr/sbin/diskutil", "eject", k]
        r = subprocess.run(prikaz, capture_output=True, text=True)
        txt = (r.stdout + r.stderr).strip().replace("\n", " ")
        if r.returncode == 0 and not os.path.exists(os.path.join(k, "DCIM")):
            vety.append("{}: vysunuta, můžeš ji vytáhnout.".format(jm))
        else:
            proc = "disk je používán (má na kartě něco otevřeného Finder nebo jiná aplikace)" \
                if ("dissent" in txt.lower() or "in use" in txt.lower() or "busy" in txt.lower()) else txt
            vety.append("{}: nešlo vysunout, {}.".format(jm, proc))
            ok = False
    return " ".join(vety), ok


# ------------------------------------------------------------------ Lightroom
def lr_zamceny():
    return PK.lr_bezi() or bool(PK.KATALOG and os.path.exists(PK.KATALOG + ".lock"))


def fronta_soubory(jmeno):
    for pripona in (".fronta", ".zpracovano"):
        p = os.path.join(PK.FRONTA_DIR, jmeno + pripona)
        if os.path.exists(p):
            return [r[len("soubor="):] for r in open(p, encoding="utf-8").read().split("\n")
                    if r.startswith("soubor=")]
    return []


def nacti_vysledek(jmeno):
    p = os.path.join(PK.FRONTA_DIR, jmeno + ".vysledek")
    try:
        d = dict(r.split("=", 1) for r in open(p, encoding="utf-8").read().split("\n") if "=" in r)
    except OSError:
        return None
    # plugin 1.4 čísla nepsal: dopočet z věty (2.0 je píše, tohle je jen pro starý plugin)
    if "pridano" not in d:
        v = d.get("veta", "")
        m = re.search(r"přidáno (\d+)", v)
        d["pridano"] = m.group(1) if m else "0"
        m = re.search(r"(\d+) už tam bylo", v)
        d["uz_bylo"] = m.group(1) if m else "0"
    return d


def po_kopii_stav(start_radek):
    """fronta a složky k červené z po-kopii.txt, jen když patří k tomuto běhu."""
    try:
        radky = open(PK.STAV_TXT, encoding="utf-8").read().split("\n")
    except OSError:
        return None, []
    d = [r.split("=", 1) for r in radky if "=" in r]
    if dict(d).get("id") != start_radek:
        return None, []
    return dict(d).get("fronta"), [v for k, v in d if k == "slozka"]


def lr_spust_prikaz():
    if LR_SPUST:
        return shlex.split(LR_SPUST)
    return [sys.executable, os.path.join(HERE, "lr-spust.py"), "lr", "--pozadi"] + (
        ["--katalog", PK.KATALOG] if PK.KATALOG else [])


def spust_lr():
    r = subprocess.run(lr_spust_prikaz(), capture_output=True, text=True, timeout=180)
    log("spuštění Lightroomu: kód {} {}".format(r.returncode, (r.stdout + r.stderr).strip()))
    return r.returncode == 0


def lr_pid():
    """PID běžícího Lightroomu Classic (nejnižší, tj. hlavní proces), nebo None."""
    r = subprocess.run(["/usr/bin/pgrep", "-f", PK.LR_VZOR], capture_output=True, text=True)
    pidy = sorted(int(x) for x in r.stdout.split() if x.isdigit())
    return pidy[0] if pidy else None


def zavri_lr(pid):
    """Požádá Lightroom s tímhle PID o normální zavření (lr-zavri, bez Apple Events)."""
    r = subprocess.run(shlex.split(LR_ZAVRI) + [str(pid)], capture_output=True, text=True, timeout=60)
    log("zavření Lightroomu {}: kód {} {}".format(pid, r.returncode, (r.stdout + r.stderr).strip()))
    return r.returncode == 0


def cekej_na(podminka, limit):
    konec = time.time() + limit
    while time.time() < konec:
        if podminka():
            return True
        time.sleep(KROK)
    return podminka()


def over_katalog(soubory):
    """(chybí, přesunuté, smazané): soubory z fronty, které v katalogu NEJSOU, i když na disku
    na původním místě jsou; a soubory, které na původním místě už nejsou (uživatel je mezi
    importem a zavřením Lightroomu přesunul, pak jsou v katalogu jinde, nebo smazal). Jeho práce
    v Lightroomu není chyba importu. Jen čtení, při zavřeném Lightroomu.
    Boční JPG vedle RAW Lightroom vede jako sidecar téže fotky, počítá se jako přidaný.
    Katalog běží ve WAL. Za běhu Lightroomu by čtení čerstvé zápisy nevidělo (immutable=1
    WAL ignoruje úplně), proto se čte jen po zavření a jen mode=ro (ten WAL započítá)."""
    if lr_zamceny():
        raise RuntimeError("Lightroom běží, katalog za běhu nečtu (WAL)")
    con = sqlite3.connect("file:{}?mode=ro".format(PK.KATALOG), uri=True)
    try:
        roots = sorted(con.execute("select id_local, absolutePath from AgLibraryRootFolder").fetchall(),
                       key=lambda r: -len(r[1]))
        slozky = {}
        chybi, presunute, smazane = [], [], []
        for p in soubory:
            if not os.path.exists(p):
                base, ext = os.path.splitext(nfc(os.path.basename(p)))
                jinde = con.execute("select count(*) from AgLibraryFile where baseName = ? and "
                                    "lower(extension) = ?", (base, ext[1:].lower())).fetchone()[0]
                (presunute if jinde else smazane).append(p)
                continue
            root = next((r for r in roots if p.startswith(r[1])), None)
            if not root:
                chybi.append(p)
                continue
            rel = nfc(os.path.dirname(p[len(root[1]):]) + "/")
            klic = root[0]
            if klic not in slozky:
                slozky[klic] = {nfc(cesta): fid for fid, cesta in con.execute(
                    "select id_local, pathFromRoot from AgLibraryFolder where rootFolder = ?", (klic,))}
            fid = slozky[klic].get(rel)
            if fid is None:
                chybi.append(p)
                continue
            base, ext = os.path.splitext(nfc(os.path.basename(p)))
            ext = ext[1:].lower()
            nalez = False
            for b, e, side in con.execute("select baseName, extension, sidecarExtensions from AgLibraryFile "
                                          "where folder = ?", (fid,)):
                if nfc(b or "").lower() != base.lower():
                    continue
                if (e or "").lower() == ext or ext in [x.strip().lower() for x in (side or "").split(",")]:
                    nalez = True
                    break
            if not nalez:
                chybi.append(p)
        return chybi, presunute, smazane
    finally:
        con.close()


def stav_cervene(slozky):
    d = PK.nacti_cervene()
    # slozka_zmizela: složku uživatel v Lightroomu vyprázdnil nebo přesunul, červenou není kam dát
    return [s for s in slozky if d.get(s, {}).get("stav") not in ("hotovo", "jina_barva", "slozka_zmizela")]


# ------------------------------------------------------------------ konec po zavření Lightroomu
def dokonci_po_zavreni(st, ctx):
    """Krok 8 a 9. Volá se jen při zavřeném Lightroomu (bez zámku katalogu)."""
    with PK.Zamek():
        PK.barvy()
    problemy = list(ctx.get("problemy", []))
    soubory = fronta_soubory(ctx["fronta"]) if ctx.get("fronta") else []
    presunute, smazane = [], []
    if not PK.KATALOG:
        chybi = None
        if soubory:
            st.krok("Nezávislá kontrola katalogu vypnutá (v konfiguraci není lightroom.katalog), "
                    "platí počet z hlášení pluginu.", zapsat=False)
    else:
        try:
            chybi, presunute, smazane = over_katalog(soubory) if soubory else ([], [], [])
        except sqlite3.Error as e:
            chybi = None
            problemy.append("katalog nejde přečíst ({})".format(e))
    if (presunute or smazane) and not os.path.isdir(PK.WIP):
        problemy.append("cílový disk není připojený, katalog proti disku nejde ověřit")
        presunute, smazane, chybi = [], [], None
    elif presunute or smazane:
        st.krok("Po importu jsi v Lightroomu třídil: {}. To je tvoje práce, ne chyba importu.".format(
            ", ".join(x for x in ("přesunuto {} (v katalogu jsou jinde)".format(len(presunute)) if presunute else "",
                                  "smazáno {}".format(len(smazane)) if smazane else "") if x)), zapsat=False)
    if chybi:
        problemy.append("v katalogu {} chybí {} z {} (první: {})".format(
            os.path.basename(PK.KATALOG), len(chybi), len(soubory), os.path.basename(chybi[0])))
    elif chybi == [] and soubory:
        zbyva = len(soubory) - len(presunute) - len(smazane)
        k = os.path.basename(PK.KATALOG)
        if zbyva == len(soubory):
            t = "Kontrola katalogu {}: všechny soubory z karty v něm jsou ({}).".format(k, len(soubory))
        elif zbyva:
            t = "Kontrola katalogu {}: všechny, které zůstaly na původním místě ({} z {}), v něm jsou.".format(
                k, zbyva, len(soubory))
        else:
            t = "Kontrola katalogu {}: na původním místě nezůstal žádný soubor, nic nechybí.".format(k)
        st.krok(t, zapsat=False)
    nehotove = stav_cervene(ctx.get("slozky", []))
    if nehotove:
        d = PK.nacti_cervene()
        problemy.append("červená se nenastavila: " + "; ".join(
            PK.veta_barvy(s, d.get(s, {})) for s in nehotove))
    elif ctx.get("slozky"):
        d = PK.nacti_cervene()
        zmizele = [s for s in ctx["slozky"] if d.get(s, {}).get("stav") == "slozka_zmizela"]
        ostatni = [s for s in ctx["slozky"] if s not in zmizele]
        if ostatni:
            st.krok("Červená složka nastavená: {}.".format(
                ", ".join(os.path.basename(s) for s in ostatni)), zapsat=False)
        for s in zmizele:
            st.krok(PK.veta_barvy(s, d[s]), zapsat=False)
        ctx["cervena_veta"] = ("červená není potřeba (složku jsi v Lightroomu vyprázdnil)"
                               if zmizele and not ostatni else "červená nastavená")
    konec_vetou(st, ctx, problemy)


def konec_vetou(st, ctx, problemy):
    n = ctx.get("zkopirovano", 0)
    if problemy:
        veta = "Nesedí: " + "; ".join(x.rstrip(". ") for x in problemy) + "."
        st.konec("chyba", veta)
        oznam(veta, True)
    else:
        casti = ["{} zkopírováno a ověřeno proti kartě".format(souboru(n))]
        if ctx.get("fronta_zapnuta"):
            casti.append("všechno prošlo do Lightroomu" + (
                " (katalog {})".format(os.path.basename(PK.KATALOG)) if PK.KATALOG else ""))
        if ctx.get("cervena_veta"):
            casti.append(ctx["cervena_veta"])
        casti.append(ctx.get("karta_veta", "karta vysunuta"))
        veta = "Hotovo: " + ", ".join(casti) + "."
        st.konec("ok", veta)
        oznam(veta, False)
    try:
        os.remove(KONTEXT)
    except OSError:
        pass


def uloz_kontext(ctx):
    PK.zapis_atomicky(KONTEXT, json.dumps(ctx, ensure_ascii=False, indent=1) + "\n")


def spust_hlidace():
    subprocess.Popen(["/usr/bin/nohup", sys.executable, os.path.abspath(__file__), "cekej"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                     start_new_session=True)


# ------------------------------------------------------------------ příkazy
def dokonci():
    os.makedirs(AUTO_DIR, exist_ok=True)
    zf = open(ZAMEK, "w")
    fcntl.flock(zf, fcntl.LOCK_EX)      # dvě karty za sebou: druhá počká na první
    blok = blok_behu()
    beh = PK.posledni_beh()
    if not blok or not beh:
        log("poslední běh kopie v logu není nebo nedoběhl, nic nedělám")
        return 1
    start_radek, _, _, kod, uspech = beh
    st = Stav(start_radek)
    karty = karty_z_bloku(blok)
    n = zkopirovano_z_bloku(blok)

    # 1. kopie neuspěla: karta zůstává, dál nic
    if kod != 0 or not uspech:
        posledni = next((r.strip() for r in reversed(blok) if r.strip() and not r.startswith("===")),
                        "kopie nic nevypsala").rstrip(". ")
        veta = "Nesedí: import nedoběhl ({}). Karta zůstává zasunutá, do Lightroomu nic nejde.".format(posledni)
        st.konec("chyba", veta)
        oznam(veta, True)
        return 1
    st.krok("Zkopírováno a každý soubor ověřen proti kartě (SHA-256): {}.".format(souboru(n or 0)))

    fronta, slozky = po_kopii_stav(start_radek)
    fronta_zapnuta = PK.LR_FRONTA
    soubory = fronta_soubory(fronta) if (fronta and fronta_zapnuta) else []

    # 2. nic nového: kartu NEvysouvat. Známou kartu člověk zasouvá hlavně kvůli „Zkontrolovat
    # kartu“ (2.1, potřebuje kartu zasunutou), vysune ji tlačítkem Vysunout kartu.
    if not n and not soubory:
        veta = ("Hotovo: nic nového, všechno z karty už na cílovém disku bylo. Karta zůstává zasunutá "
                "(třeba pro Zkontrolovat kartu), vysuneš ji tlačítkem Vysunout kartu.")
        st.konec("ok", veta)
        oznam(veta, False)
        return 0

    # 3. vysunout kartu hned: fotky jsou na cílovém disku ověřené, Lightroom bere z cílového disku
    karta_veta, karta_ok = vysun(karty)
    st.krok(karta_veta)
    problemy = [] if karta_ok else [karta_veta]
    ctx = {"id": start_radek, "zkopirovano": n or 0, "problemy": problemy,
           "karta_veta": "karta vysunuta" if karta_ok else "karta nevysunuta",
           "fronta": fronta, "slozky": slozky, "fronta_zapnuta": fronta_zapnuta}

    # 4. bez Lightroomu: kopie, ověření a vysunutí jsou celý import
    if not fronta_zapnuta:
        konec_vetou(st, ctx, problemy)
        return 0 if not problemy else 1
    if not fronta:
        problemy.append("po-kopii.py nezapsal frontu pro Lightroom (log ~/Library/Logs/import-karty-po-kopii.log)")
        konec_vetou(st, ctx, problemy)
        return 1
    if len(soubory) != (n or 0):
        problemy.append("ve frontě pro Lightroom je {}, zkopírováno {}".format(len(soubory), n or 0))

    # 5. Lightroom: spustit jen když neběží; zavírat jen ten, který spustil automat
    spustil, lr_pid_spusteny = False, None
    if PK.lr_bezi():
        st.krok("Lightroom už běží, fotky přidá do něj. Nezavírám ho.")
    else:
        st.krok("Spouštím Lightroom na pozadí, přidá {}.".format(souboru(len(soubory))))
        if spust_lr():
            spustil = True
            lr_pid_spusteny = lr_pid()
        else:
            problemy.append("Lightroom se nespustil, fotky čekají ve frontě na jeho příští spuštění")
            konec_vetou(st, ctx, problemy)
            return 1

    # 6. plugin zpracuje frontu, pak ověřit počet přidaných proti zkopírovaným
    def hotovo():
        return os.path.exists(os.path.join(PK.FRONTA_DIR, fronta + ".zpracovano"))
    hotova = cekej_na(lambda: hotovo() or not PK.lr_bezi(), CEKANI_FRONTA) and hotovo()
    v = nacti_vysledek(fronta) or {}
    if not hotova:
        duvod = v.get("veta") or ("Lightroom se zavřel dřív" if not PK.lr_bezi()
                                  else "plugin Import karty frontu do {} min nezpracoval".format(int(CEKANI_FRONTA // 60)))
        problemy.append("do Lightroomu se nepřidalo ({}). Fronta čeká, přidá se při příštím spuštění".format(duvod))
        konec_vetou(st, ctx, problemy)   # Lightroom nechávám, jak je: něco v něm nesedí
        return 1
    pridano, uz = int(v.get("pridano", 0)), int(v.get("uz_bylo", 0))
    if pridano + uz != len(soubory) or v.get("stav") != "hotovo":
        problemy.append("Lightroom vzal {} z {} ({})".format(pridano + uz, len(soubory), v.get("veta", "")))
    else:
        st.krok("Podle hlášení pluginu Lightroom přidal {}{}, sedí na zkopírované.".format(
            souboru(pridano), ", {} už v katalogu bylo".format(uz) if uz else ""))
    ctx["problemy"] = problemy
    ctx["plugin"] = "podle hlášení pluginu přidáno {}{}".format(
        pridano, ", {} už v katalogu bylo".format(uz) if uz else "")

    # 7. Lightroom, který běžel před kartou: nezavírat, kontrola a červená po zavření.
    # Lightroom, který spustil import: volba v okně aplikace (Zavřít Lightroom / Prohlížet fotky),
    # bez odpovědi se nic nezavírá. Obojí dokončí odpojený hlídač.
    ctx["spustil"] = spustil
    ctx["lr_pid"] = lr_pid_spusteny if spustil else None
    if problemy:
        ctx["volba"] = "zadna"
        uloz_kontext(ctx)
        st.konec("chyba", "Nesedí: " + "; ".join(x.rstrip(". ") for x in problemy) + ". Lightroom nechávám "
                 "otevřený. " + PO_ZAVRENI)
        oznam(st.veta, True)
    elif not spustil:
        ctx["volba"] = "zadna"
        uloz_kontext(ctx)
        st.konec("ceka", "Zatím sedí: {} zkopírováno, {}, {}. Lightroom jsi měl otevřený, nezavírám ho. "
                 "{}".format(souboru(n or 0), ctx["plugin"], ctx["karta_veta"], PO_ZAVRENI))
    else:
        ctx["volba"] = "ceka"
        uloz_kontext(ctx)
        st.konec("volba", "Sedí: {} zkopírováno, {}, {}. Zavřít Lightroom, nebo prohlížet fotky? "
                 "{}".format(souboru(n or 0), ctx["plugin"], ctx["karta_veta"], PO_ZAVRENI))
        oznam("Sedí. Zavřít Lightroom, nebo prohlížet fotky? Vyber v okně Import karty.", False)
    spust_hlidace()
    return 0


def nacti_volbu(ident):
    """Volba z aplikace k tomuto běhu: 'zavrit', 'prohlizet' nebo None."""
    try:
        d = dict(r.split("=", 1) for r in open(VOLBA, encoding="utf-8").read().split("\n") if "=" in r)
    except OSError:
        return None
    if d.get("id") != ident or d.get("volba") not in ("zavrit", "prohlizet"):
        return None
    return d["volba"]


def vyrid_volbu(st, ctx):
    """Hlídač: provede volbu z okna. Zavírá jen Lightroom, který spustil import (stejný PID)."""
    volba = nacti_volbu(ctx.get("id"))
    # Po „Prohlížet fotky“ zůstává „Zavřít Lightroom“ v nabídce. Stejné pojistky: spustil
    # import, stejný PID.
    if ctx.get("volba") not in ("ceka", "prohlizet") or not volba:
        return False
    if ctx.get("volba") == "prohlizet" and volba == "prohlizet":
        return False   # už vyřízeno, nepřepisovat stav každé 3 s
    if volba == "prohlizet":
        ctx["volba"] = "prohlizet"
        uloz_kontext(ctx)
        st.konec("ceka", "Prohlížíš: {} zkopírováno, {}, {}. Lightroom nechávám otevřený. Až budeš hotový, "
                 "zavři ho tady tlačítkem Zavřít Lightroom nebo sám. {}".format(
                     souboru(ctx.get("zkopirovano", 0)), ctx.get("plugin", ""), ctx.get("karta_veta", ""),
                     PO_ZAVRENI), nabidka="zavrit")
        return True
    # volba == "zavrit"
    ted = lr_pid()
    if not ctx.get("spustil") or not ctx.get("lr_pid") or ted != ctx["lr_pid"]:
        ctx["volba"] = "zadna"
        uloz_kontext(ctx)
        st.konec("ceka", "Lightroom nezavírám: teď běží jiný, než spustil import (zavři ho sám). " + PO_ZAVRENI)
        return True
    st.stav, st.nabidka = "bezi", ""
    st.krok("Zavírám Lightroom (tvoje volba, spustil ho import).")
    if not zavri_lr(ted):
        ctx["volba"] = "zadna"
        uloz_kontext(ctx)
        st.konec("ceka", "Lightroom se zavřít nepodařilo, zavři ho sám. " + PO_ZAVRENI)
        return True
    ctx["volba"] = "zavira"
    ctx["zavira_od"] = time.time()
    uloz_kontext(ctx)
    return True


def cekej():
    os.makedirs(AUTO_DIR, exist_ok=True)
    f = open(HLIDAC_ZAMEK, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0   # hlídač už běží
    log("hlídač: čekám na zavření Lightroomu")
    konec = time.time() + HLIDAC_MAX_S
    # 3 s: na kliknutí „Zavřít Lightroom“ se nemá čekat minutu (pgrep je levný)
    krok = float(E.get("IMPORT_KARTY_HLIDAC_KROK", "3"))
    while time.time() < konec:
        try:
            ctx = json.load(open(KONTEXT, encoding="utf-8"))
        except (OSError, ValueError):
            log("hlídač: nic nečeká, končím")
            return 0
        st = Stav.nacti()
        if st.id != ctx.get("id"):
            log("hlídač: stav patří jinému běhu, končím")
            return 0
        if not lr_zamceny():
            dokonci_po_zavreni(st, ctx)
            log("hlídač: dokončeno")
            return 0
        vyrid_volbu(st, ctx)
        if ctx.get("volba") == "zavira" and time.time() - ctx.get("zavira_od", 0) > CEKANI_ZAVRENI:
            ctx["volba"] = "zadna"
            uloz_kontext(ctx)
            st.konec("ceka", "Lightroom se zatím nezavřel (nejspíš čeká na dialog zálohy katalogu, potvrď ho). "
                     + PO_ZAVRENI)
            oznam("Lightroom čeká na potvrzení (záloha katalogu?). Pak se import dokončí sám.", False)
        time.sleep(krok)
    log("hlídač: 24 h vypršelo, Lightroom pořád běží")
    return 0


def check():
    """Brána pro build.sh: pravidla strojově, ne jen v komentáři. Kód 1 = build neprojde."""
    chyby = []
    zdroj = open(os.path.abspath(__file__), encoding="utf-8").read()
    telo = zdroj.split('def check():')[0]
    for zakazane in ("rmtree", "os.unlink", "shutil.move", "os.rename", "pkill", "kill -9", "SIGKILL"):
        if zakazane in telo:
            chyby.append("auto-import.py obsahuje {} (nic nemazat, Lightroom jen slušně zavřít)".format(zakazane))
    if telo.count("os.remove(") != 1 or "os.remove(KONTEXT)" not in telo:
        chyby.append("auto-import.py smí mazat jen svůj kontext (os.remove(KONTEXT))")
    if telo.count('"/usr/sbin/diskutil", "eject"') != 1 or telo.find("duvod = proc_ne(k)") > telo.find('"eject"'):
        chyby.append("vysunutí karty musí jít jen přes vysun() po proc_ne()")
    # Zavírat jen přes lr-zavri (NSRunningApplication.terminate), žádný Apple Event, jen
    # Lightroom, který spustil import (stejný PID), a jen po volbě „Zavřít Lightroom“.
    if "to quit" in telo or "tell application" in telo or "NSAppleScript" in telo:
        chyby.append("auto-import.py zavírá přes Apple Event (osascript quit); jen lr-zavri (terminate)")
    if not LR_ZAVRI_VYCHOZI.endswith("/MacOS/lr-zavri"):
        chyby.append("výchozí zavírač Lightroomu musí být lr-zavri z balíčku aplikace")
    if telo.count("zavri_lr(") != 2:
        chyby.append("zavri_lr() se smí volat jen na jednom místě (vyrid_volbu)")
    vv = telo[telo.find("def vyrid_volbu("):telo.find("def cekej(")]
    if ('ted != ctx["lr_pid"]' not in vv or 'not ctx.get("spustil")' not in vv or 'volba == "prohlizet"' not in vv
            or vv.find('ted != ctx["lr_pid"]') > vv.find("zavri_lr(ted)") or "zavri_lr(ted)" not in vv):
        chyby.append("Lightroom se smí zavřít jen když ho spustil import, se stejným PID, po volbě Zavřít")
    if '"prohlizet")' not in vv or 'nabidka="zavrit"' not in vv:
        chyby.append("po volbě Prohlížet musí zůstat nabídka Zavřít Lightroom")
    lz = open(os.path.join(HERE, "lr-zavri.swift"), encoding="utf-8").read()
    lz_kod = "\n".join(r for r in lz.split("\n") if not r.strip().startswith("//"))
    if ".terminate()" not in lz_kod or any(x in lz_kod for x in ("forceTerminate", "kill(", "NSAppleScript", "osascript")):
        chyby.append("lr-zavri.swift: jen terminate() (normální Quit s dialogem zálohy), nic jiného")
    if LR_ID not in lz_kod or "app.bundleIdentifier == lrId" not in lz_kod:
        chyby.append("lr-zavri.swift musí ověřit, že PID je Lightroom Classic")
    za = open(os.path.join(HERE, "zavri-aplikace.swift"), encoding="utf-8").read()
    za_kod = "\n".join(r for r in za.split("\n") if not r.strip().startswith("//"))
    if ".terminate()" not in za_kod or any(x in za_kod for x in ("forceTerminate", "kill(", "NSAppleScript", "osascript")):
        chyby.append("zavri-aplikace.swift: jen terminate() (normální Quit), nic jiného")
    if LR_ID not in za_kod or "nikdy" not in za_kod:
        chyby.append("zavri-aplikace.swift musí odmítnout Lightroom a systémové aplikace (seznam nikdy)")
    bs = open(os.path.join(HERE, "build.sh"), encoding="utf-8").read()
    for x in ("lr-zavri.swift", "Contents/MacOS/lr-zavri", "zavri-aplikace.swift", "Contents/MacOS/zavri-aplikace"):
        if x not in bs:
            chyby.append("build.sh nestaví {}".format(x))
    # Katalog je ve WAL: za běhu Lightroomu se nečte a nikde ne immutable=1
    for jm in ("auto-import.py", "po-kopii.py", "ImportKarty.swift", "karta-pripojena.py", "lr-spust.py"):
        t = telo if jm == "auto-import.py" else open(os.path.join(HERE, jm), encoding="utf-8").read()
        if re.search(r"[?&]immutable", t):   # URI sqlite „…?mode=ro&immutable=1“
            chyby.append("{} čte katalog s immutable (nevidí WAL)".format(jm))
    ok_ = telo[telo.find("def over_katalog("):]
    ok_ = ok_[:ok_.find("sqlite3.connect(")]
    if "if not os.path.exists(p):" not in telo[telo.find("def over_katalog("):telo.find("def stav_cervene(")]:
        chyby.append("over_katalog(): soubor přesunutý nebo smazaný v Lightroomu není chyba importu")
    if "if lr_zamceny():" not in ok_ or "raise" not in ok_:
        chyby.append("over_katalog() musí odmítnout čtení za běhu Lightroomu")
    # Veřejná verze: nic osobního natvrdo, všechno volitelné je výchozí vypnuté
    v = ik_config.VYCHOZI
    if v.get("auto_import") is not False:
        chyby.append("ik_config: auto_import musí být výchozí False")
    lrv = v.get("lightroom", {})
    if lrv.get("tlacitka") is not False or lrv.get("pozastavit") != [] or lrv.get("pozastavit_deep") != [] \
            or lrv.get("fronta") is not False or lrv.get("cervena_slozka") is not False:
        chyby.append("ik_config: Lightroom (fronta, červená, tlačítka, seznamy aplikací) musí být výchozí vypnutý a prázdný")
    bundle = re.compile(r"""["']((?:com|net|org|io|us|de|cz|notion)\.[A-Za-z0-9.\-]+)["']""")
    for jm in ("lr-spust.py", "auto-import.py", "po-kopii.py", "karta-pripojena.py", "zavri-aplikace.swift",
               "lr-zavri.swift", "ImportKarty.swift", "../ik_config.py"):
        t = telo if jm == "auto-import.py" else open(os.path.join(HERE, jm), encoding="utf-8").read()
        for b in set(bundle.findall(t)):
            if b in (LR_ID, "org.importkarty.app", "org.importkarty.auto") or b.startswith("com.apple."):
                continue
            chyby.append("{}: natvrdo bundle id {} (seznam aplikací patří jen do konfigurace)".format(jm, b))
    kp = open(os.path.join(HERE, "karta-pripojena.py"), encoding="utf-8").read()
    sw = open(os.path.join(HERE, "ImportKarty.swift"), encoding="utf-8").read()
    if 'CFG["chranene_disky"]' not in kp or '"chranene_disky"' not in sw or 'CFG["chranene_disky"]' not in telo:
        chyby.append("chráněné disky musí číst karta-pripojena.py, auto-import.py i aplikace z konfigurace")
    # 2.1: kontrola karty. Karta bez nového obsahu zůstává zasunutá (kvůli kontrole), kontrolu
    # pouští jen aplikace (tlačítko), kopie se s ní nesmí potkat, chráněné disky z konfigurace.
    nic = telo[telo.find("if not n and not soubory:"):]
    nic = nic[:nic.find("return 0")]
    if not nic or "vysun(" in nic or "zůstává zasunutá" not in nic:
        chyby.append("karta bez nového obsahu se nesmí vysunout (zůstává kvůli Zkontrolovat kartu)")
    kk = open(os.path.join(HERE, "kontrola-karty.py"), encoding="utf-8").read()
    if 'CFG["chranene_disky"]' not in kk or "SVAZEK_CILE" not in kk:
        chyby.append("kontrola-karty.py musí brát chráněné disky a svazek cíle z konfigurace")
    if ik_config.VYCHOZI.get("kontrola_karty", {}).get("vzorku", 0) <= 0:
        chyby.append("ik_config: kontrola_karty.vzorku musí být kladné")
    for jm in ("auto-import.py", "po-kopii.py", "karta-pripojena.py", "lr-spust.py", "spust-kopii.sh",
               "auto-otevirani.sh"):
        t = telo if jm == "auto-import.py" else open(os.path.join(HERE, jm), encoding="utf-8").read()
        t = "\n".join(r for r in t.split("\n") if "pgrep" not in r)   # hlídání běžící kontroly smí
        if re.search(r"kontrola-karty\.py[\"']?\s*,?\s*[\"']?zkontroluj", t):
            chyby.append("{} spouští kontrolu karty (smí jen aplikace, tlačítkem)".format(jm))
    sk = open(os.path.join(HERE, "spust-kopii.sh"), encoding="utf-8").read()
    if 'pgrep -f "${IMPORT_KARTY_VZOR_KONTROLA:-kontrola-karty.py zkontroluj}"' not in sk:
        chyby.append("spust-kopii.sh musí odmítnout kopii, když běží kontrola karty")
    if "Cesty.kontrola, \"zkontroluj\"" not in sw or 'keyboardShortcut("t")' not in sw:
        chyby.append("aplikace musí mít tlačítko Zkontrolovat kartu (Cmd+T)")
    for c in chyby:
        print("BRÁNA: " + c)
    print("brána auto-import: {}".format("OK" if not chyby else "NEPROŠLA"))
    return 1 if chyby else 0


def main():
    if "--check" in sys.argv:
        return check()
    prikaz = sys.argv[1] if len(sys.argv) > 1 else "stav"
    if prikaz == "dokonci":
        try:
            return dokonci()
        except Exception as e:   # hlasitě, ne tiše: aplikace ukáže červenou větu
            log("PÁD: {!r}".format(e))
            beh = PK.posledni_beh()
            st = Stav.nacti() if os.path.exists(STAV) else Stav(beh[0] if beh else "")
            if beh and st.id != beh[0]:
                st = Stav(beh[0])
            st.konec("chyba", "Nesedí: automatický import spadl ({}). Log ~/Library/Logs/import-karty-auto-import.log.".format(e))
            oznam(st.veta, True)
            return 1
    if prikaz == "cekej":
        try:
            return cekej()
        except Exception as e:   # hlasitě: hlídač nesmí zmizet potichu
            log("PÁD hlídače: {!r}".format(e))
            st = Stav.nacti()
            if st.id:
                st.konec("chyba", "Nesedí: hlídač automatického importu spadl ({}). Lightroom zavři sám, "
                         "log ~/Library/Logs/import-karty-auto-import.log.".format(e))
                oznam(st.veta, True)
            return 1
    if prikaz == "stav":
        if os.path.exists(STAV):
            print(open(STAV, encoding="utf-8").read())
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
