#!/usr/bin/env python3
"""po-kopii.py: co se stane po úspěšné kopii karty (aplikace Import karty).

Model: žádný. Všechno je deterministické (log, evidence, karty zakázek, SQLite).

Volá ho spust-kopii.sh, jen když kopie skončila kódem 0 a větou úspěchu. Kopírovací
logiku import-karty.py nemění, jen navazuje na její výsledek. Všechny tři kroky jsou
volitelné a ve výchozí konfiguraci vypnuté (ik_config.py, config.example.json):

  1. Lightroom (lightroom.fronta = true): seznam souborů, které tento běh zkopíroval
     (evidence, zdroj „kopie“, čas mezi START a KONEC běhu), zapíše do fronty
     <AUTO>/lr-fronta/<běh>.fronta. Plugin Import karty frontu hlídá každých 10 s a
     soubory přidá do katalogu na místě (nic nekopíruje). Když Lightroom neběží, fronta
     počká na jeho příští spuštění. lightroom.katalog omezí frontu na jeden katalog.
  2. Kontrola karty zakázky (karty_zakazek = složka s Markdown kartami): ke každé
     zakázkové složce (YYYY-MM-DD_název, ne deníček) najde kartu podle shoot_date a slov
     názvu. Hlásí: karta chybí / stav neodpovídá fázi výběru (má být select) / OK. Jen čte.
  3. Červená složka (lightroom.cervena_slozka = true, značka „k výběru“) u zakázkových
     i deníčkových složek. SDK Lightroomu barvu složky nastavit neumí (LrFolder nemá
     metodu na štítek), proto zápis do SQLite katalogu, a to JEN když Lightroom neběží
     (pgrep i zámek .lrcat.lock), s předchozí zálohou katalogu (sqlite backup +
     quick_check; lightroom.zalohy, při nedostatku místa lightroom.zalohy_nahradni),
     idempotentně: složka s jakoukoli barvou se nemění. Zápis do katalogu mimo Lightroom
     není Adobe podporovaný postup: zapínej vědomě, záloha se dělá vždy předem.
     Čekající barvy drží <AUTO>/cervene.json; zkouší se po kopii, v odpojeném hlídači
     „cekej“ (každou minutu, nejvýš 24 h), při otevření aplikace a při zasunutí karty.

Výstup pro aplikaci: <AUTO>/po-kopii.txt (řádky klíč=hodnota, id = řádek „=== START“ běhu).
Log: ~/Library/Logs/import-karty-po-kopii.log.

Nic nemaže, na fotky ani na karty zakázek nesahá, nic neodesílá.

Použití:
    po-kopii.py zpracuj      # po úspěšné kopii (spust-kopii.sh)
    po-kopii.py barvy        # zkusit čekající červené složky (bezpečné kdykoli)
    po-kopii.py cekej        # hlídač: barvy každou minutu, dokud něco čeká (max 24 h)
    po-kopii.py stav         # vypíše po-kopii.txt a stav fronty

Proměnné pro test: IMPORT_KARTY_LOG, _AUTO_DIR, _EVIDENCE, _KATALOG, _ZAK_DIR, _WIP,
_LR_VZOR, _PO_LOG, _ZALOHY, _ZALOHY_NAHRADNI, _KATALOG_ROOT.
"""
import datetime as dt
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import ik_config  # noqa: E402

CFG = ik_config.nacti()
LR = CFG["lightroom"]
E = os.environ
HOME = os.path.expanduser("~")
KOPIE_LOG = E.get("IMPORT_KARTY_LOG", HOME + "/Library/Logs/import-karty.log")
AUTO_DIR = E.get("IMPORT_KARTY_AUTO_DIR", HOME + "/Library/Application Support/Import karty")
FRONTA_DIR = os.path.join(AUTO_DIR, "lr-fronta")
STAV_TXT = os.path.join(AUTO_DIR, "po-kopii.txt")
CERVENE = os.path.join(AUTO_DIR, "cervene.json")
ZAMEK = os.path.join(AUTO_DIR, "po-kopii.lock")
EVIDENCE = E.get("IMPORT_KARTY_EVIDENCE", CFG["evidence"])
LR_FRONTA = bool(LR.get("fronta"))
KATALOG = E.get("IMPORT_KARTY_KATALOG", LR.get("katalog") or "")   # "" = kterýkoli otevřený
CERVENA = bool(LR.get("cervena_slozka")) and bool(KATALOG)
ZALOHY = E.get("IMPORT_KARTY_ZALOHY", LR.get("zalohy") or (
    os.path.join(os.path.dirname(KATALOG), "import-karty-zalohy") if KATALOG else ""))
ZALOHY_NAHRADNI = E.get("IMPORT_KARTY_ZALOHY_NAHRADNI", LR.get("zalohy_nahradni") or "")
ZAK_DIR = E.get("IMPORT_KARTY_ZAK_DIR", CFG["karty_zakazek"] or "")
WIP = E.get("IMPORT_KARTY_WIP", CFG["cil"])
# Root folder v katalogu Lightroomu (absolutePath v AgLibraryRootFolder), končí lomítkem.
KATALOG_ROOT = E.get("IMPORT_KARTY_KATALOG_ROOT", LR.get("koren_v_katalogu") or (
    (ik_config.svazek_cile(WIP) or os.path.dirname(WIP)) + "/"))
if not KATALOG_ROOT.endswith("/"):
    KATALOG_ROOT += "/"
# bez kotvy $: Lightroom může běžet s parametry
LR_VZOR = E.get("IMPORT_KARTY_LR_VZOR", "Adobe Lightroom Classic.app/Contents/MacOS/Adobe Lightroom Classic")
PO_LOG = E.get("IMPORT_KARTY_PO_LOG", HOME + "/Library/Logs/import-karty-po-kopii.log")
USPECH = "Všechno z karty je na cílovém disku"
ZAKAZKOVA = re.compile(r"^(\d{4}-\d{2}-\d{2})_(.+)$")
DENICEK = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HLIDAC_MAX_S = 24 * 3600
HLIDAC_KROK_S = float(E.get("IMPORT_KARTY_HLIDAC_KROK", "60"))  # proměnná jen pro test


def nfc(s):
    return unicodedata.normalize("NFC", s)


def soubory_cz(n):
    return "{} {}".format(n, "soubor" if n == 1 else ("soubory" if 2 <= n <= 4 else "souborů"))


def log(zprava):
    os.makedirs(os.path.dirname(PO_LOG), exist_ok=True)
    with open(PO_LOG, "a", encoding="utf-8") as f:
        f.write("{} {}\n".format(dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), zprava))


class Zamek:
    def __enter__(self):
        os.makedirs(AUTO_DIR, exist_ok=True)
        self.f = open(ZAMEK, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def zapis_atomicky(cesta, text):
    os.makedirs(os.path.dirname(cesta), exist_ok=True)
    tmp = cesta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, cesta)
    with open(cesta, encoding="utf-8") as f:   # zpětné čtení
        if f.read() != text:
            raise SystemExit("CHYBA: zápis {} se nepovedl".format(cesta))


# ------------------------------------------------------------------ poslední běh kopie
def posledni_beh():
    """(start_radek, start, konec, kod, uspech) posledního bloku logu, nebo None."""
    try:
        with open(KOPIE_LOG, encoding="utf-8") as f:
            radky = f.read().split("\n")
    except OSError:
        return None
    starty = [i for i, r in enumerate(radky) if r.startswith("=== START")]
    if not starty:
        return None
    blok = radky[starty[-1]:]
    konce = [r for r in blok if r.startswith("=== KONEC")]
    if not konce:
        return None
    m1 = re.match(r"=== START (\S+ \S+)", blok[0])
    m2 = re.match(r"=== KONEC (\S+ \S+) kód (\d+)", konce[-1])
    if not (m1 and m2):
        return None
    f = "%Y-%m-%d %H:%M:%S"
    return (blok[0], dt.datetime.strptime(m1.group(1), f), dt.datetime.strptime(m2.group(1), f),
            int(m2.group(2)), any(USPECH in r for r in blok))


def soubory_behu(start, konec):
    with open(EVIDENCE, encoding="utf-8") as f:
        ev = json.load(f)
    out = []
    for v in ev.get("soubory", {}).values():
        if v.get("zdroj") != "kopie" or not v.get("cil") or not v.get("kdy"):
            continue
        try:
            kdy = dt.datetime.fromisoformat(v["kdy"])
        except ValueError:
            continue
        if start <= kdy <= konec + dt.timedelta(seconds=1):
            out.append(v["cil"])
    return sorted(set(out))


def zakazkove_slozky(soubory):
    """Kořeny zakázkových složek (YYYY-MM-DD_název přímo v <cil>/<rok>/), bez deníčku."""
    out = set()
    for p in soubory:
        if not p.startswith(WIP + "/"):
            continue
        casti = p[len(WIP) + 1:].split("/")
        if len(casti) >= 3 and ZAKAZKOVA.match(nfc(casti[1])) and not casti[1].endswith("_TRASH"):
            out.add(os.path.join(WIP, casti[0], casti[1]))
    return sorted(out)


def denickove_slozky(soubory):
    """Kořeny deníčkových složek (YYYY-MM-DD přímo v <cil>/<rok>/). Červenou dostanou taky."""
    out = set()
    for p in soubory:
        if not p.startswith(WIP + "/"):
            continue
        casti = p[len(WIP) + 1:].split("/")
        if len(casti) >= 3 and DENICEK.match(nfc(casti[1])):
            out.add(os.path.join(WIP, casti[0], casti[1]))
    return sorted(out)


# ------------------------------------------------------------------ karta zakázky
def front_matter(cesta):
    out = {}
    with open(cesta, encoding="utf-8") as f:
        radky = f.read().split("\n")
    if not radky or radky[0].strip() != "---":
        return out
    for r in radky[1:]:
        if r.strip() == "---":
            break
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", r)
        if m:
            v = re.sub(r"\s+#.*$", "", m.group(2).strip()).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[m.group(1)] = v
    return out


def slova(s):
    bez = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return frozenset(k for k in re.split(r"[^0-9a-z]+", bez.lower()) if k and k not in {"a", "and"})


def kontrola_karty(slozka):
    """Jedna věta pro aplikaci. Karty jen čte."""
    jmeno = nfc(os.path.basename(slozka))
    m = ZAKAZKOVA.match(jmeno)
    datum, nazev = m.group(1), m.group(2)
    kand = []
    for fn in sorted(os.listdir(ZAK_DIR)):
        if not (fn.startswith("zak-") and fn.endswith(".md")):
            continue
        fm = front_matter(os.path.join(ZAK_DIR, fn))
        if fm.get("shoot_date", "").strip() != datum:
            continue
        if fm.get("status", "").startswith("archived"):
            continue
        fm["_soubor"] = fn[:-3]
        kand.append(fm)
    if not kand:
        return "chybí", "{}: karta zakázky chybí (ve složce karet není karta s datem focení {}).".format(jmeno, datum)
    if len(kand) > 1:
        cil = slova(nazev)
        skore = sorted(((len(cil & slova(k.get("name", "") + " " + k["_soubor"])), k) for k in kand),
                       key=lambda x: -x[0])
        if skore[0][0] == 0 or skore[0][0] == skore[1][0]:
            return "chybí", "{}: kartu nejde určit jednoznačně ({} karet z {}: {}).".format(
                jmeno, len(kand), datum, ", ".join(k["_soubor"] for k in kand))
        karta = skore[0][1]
    else:
        karta = kand[0]
    stav = karta.get("status", "").strip() or "(prázdný)"
    if stav == "select":
        return "ok", "{}: karta {} OK, stav select (výběr) sedí na červenou.".format(jmeno, karta["_soubor"])
    return "nesedí", ("{}: stav karty neodpovídá. Karta {} má stav {}, ve fázi výběru (červená) "
                      "má být select{}.").format(
        jmeno, karta["_soubor"], stav, "")


# ------------------------------------------------------------------ Lightroom
def lr_bezi():
    return subprocess.run(["/usr/bin/pgrep", "-f", LR_VZOR], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def nacti_cervene():
    try:
        with open(CERVENE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def uloz_cervene(d):
    zapis_atomicky(CERVENE, json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def najdi_slozku(con, slozka):
    """id_local složky v katalogu, nebo None. Porovnává v NFC (macOS ukládá i NFD)."""
    if not slozka.startswith(KATALOG_ROOT):
        return None
    hledam = nfc(slozka[len(KATALOG_ROOT):].rstrip("/") + "/")
    root = con.execute("select id_local from AgLibraryRootFolder where absolutePath = ?",
                       (KATALOG_ROOT,)).fetchone()
    if not root:
        return None
    datum = os.path.basename(slozka)[:10]
    for fid, path in con.execute("select id_local, pathFromRoot from AgLibraryFolder "
                                 "where rootFolder = ? and pathFromRoot like ?",
                                 (root[0], "%" + datum + "%")):
        if nfc(path) == hledam:
            return fid
    return None


def barvy_slozky(con, fid):
    return [r[0] for r in con.execute(
        "select label from AgLibraryFolderLabel where folder = ? and labelType = 'Color'", (fid,))]


CESKY = {"red": "červená", "blue": "modrá", "green": "zelená", "yellow": "žlutá", "purple": "fialová"}


def barvy():
    """Zapíše čekající červené složky, když to jde. Vrací počet ještě čekajících."""
    if not CERVENA:
        return 0
    d = nacti_cervene()
    cekaji = {k: v for k, v in d.items() if v.get("stav") in ("ceka", "ceka_na_import", "ceka_na_lr")}
    if not cekaji:
        return 0
    if lr_bezi() or os.path.exists(KATALOG + ".lock"):
        for v in cekaji.values():
            v["stav"] = "ceka_na_lr"
        uloz_cervene(d)
        obnov_barvy_v_stavu(d)
        return len(cekaji)
    if not os.path.exists(KATALOG):
        log("katalog {} neexistuje, barvy čekají".format(KATALOG))
        return len(cekaji)

    con = sqlite3.connect("file:{}?mode=ro".format(KATALOG), uri=True)
    zapsat = []
    try:
        for slozka, v in cekaji.items():
            fid = najdi_slozku(con, slozka)
            if fid is None and not os.path.isdir(slozka) and os.path.isdir(WIP):
                # 2.0.2: složku uživatel mezi importem a zavřením Lightroomu vyprázdnil (fotky
                # přesunul nebo smazal). Čekat na ni nemá smysl, hlídač by katalog četl 24 h dokola.
                v["stav"], v["kdy"] = "slozka_zmizela", dt.datetime.now().isoformat(timespec="seconds")
                continue
            if fid is None:
                v["stav"] = "ceka_na_import"
                continue
            b = barvy_slozky(con, fid)
            if "red" in b:
                v["stav"], v["kdy"] = "hotovo", dt.datetime.now().isoformat(timespec="seconds")
                v["pozn"] = "už byla červená"
            elif b:
                v["stav"], v["pozn"] = "jina_barva", ", ".join(CESKY.get(x, x) for x in b)
            else:
                zapsat.append((slozka, fid))
    finally:
        con.close()

    if zapsat:
        zaloha = zaloz_zalohu()
        if zaloha and not lr_bezi() and not os.path.exists(KATALOG + ".lock"):
            zapis_cervene(zapsat, d, zaloha)
        elif zaloha:
            for s, _ in zapsat:
                d[s]["stav"] = "ceka_na_lr"
        else:
            for s, _ in zapsat:
                d[s]["stav"], d[s]["pozn"] = "ceka", "záloha katalogu se nepovedla (místo na disku?), viz ~/Library/Logs/import-karty-po-kopii.log"
    uloz_cervene(d)
    obnov_barvy_v_stavu(d)
    return sum(1 for v in d.values() if v.get("stav", "").startswith("ceka"))


def misto_na_zalohu(velikost):
    """Složka pro zálohu katalogu: lightroom.zalohy, a když tam není místo,
    lightroom.zalohy_nahradni (třeba na cílovém disku mimo složky s fotkami).
    Rezerva 1,5 GB, ať se systémový disk nezaplní. None = nikde není místo."""
    for slozka in (ZALOHY, ZALOHY_NAHRADNI):
        if not slozka:
            continue
        rodic = os.path.dirname(slozka)
        if not os.path.isdir(rodic):
            continue
        st = os.statvfs(rodic)
        if st.f_bavail * st.f_frsize >= velikost * 1.1 + 1.5e9:
            return slozka
        log("na zálohu katalogu není místo v {} ({:.1f} GB volných)".format(
            rodic, st.f_bavail * st.f_frsize / 1e9))
    return None


def zaloz_zalohu():
    """Konzistentní záloha katalogu (sqlite backup) + quick_check. Vrací cestu nebo None."""
    slozka = misto_na_zalohu(os.path.getsize(KATALOG))
    if not slozka:
        log("zálohu katalogu není kam dát, barvy nezapisuji")
        return None
    os.makedirs(slozka, exist_ok=True)
    cil = os.path.join(slozka, "{}.pred-cervenou-{}".format(
        os.path.basename(KATALOG), dt.datetime.now().strftime("%Y%m%d-%H%M%S")))
    src = sqlite3.connect("file:{}?mode=ro".format(KATALOG), uri=True)
    dst = sqlite3.connect(cil)
    try:
        src.backup(dst)
        ok = dst.execute("pragma quick_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if ok != "ok":
        log("záloha {} neprošla quick_check ({}), barvy nezapisuji".format(cil, ok))
        return None
    log("záloha katalogu: {}".format(cil))
    return cil


def zapis_cervene(zapsat, d, zaloha):
    con = sqlite3.connect(KATALOG, timeout=5)
    try:
        con.execute("begin immediate")
        for slozka, fid in zapsat:
            if barvy_slozky(con, fid):       # idempotence i proti souběhu
                continue
            # id_local bere Lightroom z jednoho počítadla pro celý katalog
            con.execute("update Adobe_variablesTable set value = value + 1 "
                        "where name = 'Adobe_entityIDCounter'")
            nove = int(float(con.execute("select value from Adobe_variablesTable "
                                         "where name = 'Adobe_entityIDCounter'").fetchone()[0]))
            con.execute("insert into AgLibraryFolderLabel (id_local, id_global, folder, label, "
                        "labelData, labelGenerics, labelType) values (?, ?, ?, 'red', '', '', 'Color')",
                        (nove, str(uuid.uuid4()).upper(), fid))
        con.commit()
    except sqlite3.Error as e:
        con.rollback()
        log("zápis barvy selhal ({}), nic se nezměnilo".format(e))
        for s, _ in zapsat:
            d[s]["stav"], d[s]["pozn"] = "ceka", "zápis selhal: {}".format(e)
        return
    finally:
        con.close()
    # zpětné čtení
    con = sqlite3.connect("file:{}?mode=ro".format(KATALOG), uri=True)
    try:
        for slozka, fid in zapsat:
            if "red" in barvy_slozky(con, fid):
                d[slozka].update(stav="hotovo", kdy=dt.datetime.now().isoformat(timespec="seconds"),
                                 zaloha=zaloha)
                log("červená: {}".format(slozka))
            else:
                d[slozka].update(stav="ceka", pozn="po zápisu barvu nevidím")
                log("červená NEZAPSÁNA (zpětné čtení): {}".format(slozka))
    finally:
        con.close()


def veta_barvy(slozka, v):
    jm = os.path.basename(slozka)
    s = v.get("stav")
    if s == "hotovo":
        return "{}: červená složka v Lightroomu nastavená{}.".format(
            jm, " (už byla)" if v.get("pozn") == "už byla červená" else "")
    if s == "jina_barva":
        return "{}: složka už má barvu {}, červenou nenastavuji.".format(jm, v.get("pozn", ""))
    if s == "ceka_na_import":
        return "{}: červená počká, až Lightroom složku přidá do katalogu.".format(jm)
    if s == "slozka_zmizela":
        return "{}: složka už na disku není (fotky jsi v Lightroomu přesunul nebo smazal), červenou nenastavuji.".format(jm)
    if s == "ceka_na_lr":
        return ("{}: červená se nastaví po zavření Lightroomu (za běhu do katalogu zapisovat "
                "nejde, Lightroom to SDK neumí).").format(jm)
    return "{}: červená čeká{}.".format(jm, " ({})".format(v["pozn"]) if v.get("pozn") else "")


def obnov_barvy_v_stavu(d):
    """V po-kopii.txt přepíše řádky barva= podle cervene.json."""
    try:
        with open(STAV_TXT, encoding="utf-8") as f:
            radky = f.read().split("\n")
    except OSError:
        return
    slozky = [r[len("slozka="):] for r in radky if r.startswith("slozka=")]
    nove = [r for r in radky if r and not r.startswith("barva=")]
    for s in slozky:
        if s in d:
            nove.append("barva=" + veta_barvy(s, d[s]))
    zapis_atomicky(STAV_TXT, "\n".join(nove) + "\n")


# ------------------------------------------------------------------ příkazy
def zpracuj():
    beh = posledni_beh()
    if not beh:
        print("Poslední běh kopie v logu nenašel (nebo ještě běží). Nic nedělám.")
        return 1
    start_radek, start, konec, kod, uspech = beh
    if kod != 0 or not uspech:
        print("Poslední kopie neskončila úspěchem, nic dál nepředávám.")
        return 1
    soubory = soubory_behu(start, konec)
    jmeno = start.strftime("%Y%m%d-%H%M%S")
    fronta = os.path.join(FRONTA_DIR, jmeno + ".fronta")
    radky = ["id=" + start_radek, "fronta=" + jmeno]
    kat = os.path.basename(KATALOG) if KATALOG else "otevřený v Lightroomu"
    if not LR_FRONTA:
        pass   # Lightroom vypnutý v konfiguraci
    elif not soubory:
        radky.append("lr=Lightroom: z karty nepřibylo nic nového, do katalogu není co přidat.")
    else:
        hotova = os.path.exists(fronta[:-len(".fronta")] + ".zpracovano")
        if not os.path.exists(fronta) and not hotova:
            obsah = "# import-karty lr-fronta v1, zapsal po-kopii.py\nid={}\nkatalog={}\n".format(
                start_radek, KATALOG) + "".join("soubor={}\n".format(p) for p in soubory)
            zapis_atomicky(fronta, obsah)
            log("fronta {}: {}".format(os.path.basename(fronta), soubory_cz(len(soubory))))
        if hotova:
            radky.append("lr=Lightroom: tahle kopie už v katalogu je.")
        elif lr_bezi():
            radky.append("lr=Lightroom: předávám {}, plugin Import karty je přidá do katalogu "
                         "({}) do 10 s (bez kopírování).".format(soubory_cz(len(soubory)), kat))
        else:
            radky.append("lr=Lightroom neběží: {} přidám do katalogu ({}), až ho příště "
                         "spustíš. Nic se neztratí, čeká to ve frontě.".format(
                             soubory_cz(len(soubory)), kat))

    zak = zakazkove_slozky(soubory)
    k_vyberu = (zak + denickove_slozky(soubory)) if CERVENA else []
    d = nacti_cervene()
    if ZAK_DIR and os.path.isdir(ZAK_DIR):
        for s in zak:
            _, veta = kontrola_karty(s)
            radky.append("karta=" + veta)
    for s in k_vyberu:
        radky.append("slozka=" + s)
        if s not in d or d[s].get("stav") not in ("hotovo", "jina_barva"):
            d.setdefault(s, {}).update(stav="ceka", zalozeno=start_radek)
    with Zamek():
        if k_vyberu:
            uloz_cervene(d)
        zapis_atomicky(STAV_TXT, "\n".join(radky) + "\n")
        ceka = barvy() if k_vyberu else 0
    if ceka:
        spust_hlidace()
    print("\n".join(r.split("=", 1)[1] for r in radky
                    if r.startswith(("lr=", "karta=", "barva="))) or "Po kopii: nic dalšího není zapnuté.")
    return 0


def spust_hlidace():
    """Odpojený hlídač (přežije zavření aplikace). Jeden naráz: drží zámek hlidac.lock."""
    subprocess.Popen(["/usr/bin/nohup", sys.executable, os.path.abspath(__file__), "cekej"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                     start_new_session=True)


def cekej():
    os.makedirs(AUTO_DIR, exist_ok=True)
    f = open(os.path.join(AUTO_DIR, "hlidac.lock"), "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0   # jiný hlídač už běží
    log("hlídač barev start")
    konec = time.time() + HLIDAC_MAX_S
    while time.time() < konec:
        with Zamek():
            ceka = barvy()
        if not ceka:
            log("hlídač barev: nic nečeká, končím")
            return 0
        time.sleep(HLIDAC_KROK_S)
    log("hlídač barev: 24 h vypršelo, zkusí se při otevření aplikace nebo zasunutí karty")
    return 0


def main():
    prikaz = sys.argv[1] if len(sys.argv) > 1 else "stav"
    if prikaz == "zpracuj":
        return zpracuj()
    if prikaz == "barvy":
        with Zamek():
            ceka = barvy()
        if ceka:
            spust_hlidace()
        print("čeká barev: {}".format(ceka))
        return 0
    if prikaz == "cekej":
        return cekej()
    if prikaz == "stav":
        if os.path.exists(STAV_TXT):
            print(open(STAV_TXT, encoding="utf-8").read())
        if os.path.isdir(FRONTA_DIR):
            for fn in sorted(os.listdir(FRONTA_DIR)):
                print("fronta:", fn)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
