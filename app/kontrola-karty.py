#!/usr/bin/env python3
"""kontrola-karty.py: rychlá kontrola zdraví paměťové karty (2.1.0). Kartu JEN ČTE.

Proč: kopie (import-karty.py) ověřuje SHA-256 jen u zkopírovaných fotek. Tohle dává
včasné varování, že karta odchází (nečitelná místa i v prázdném prostoru), dřív než na ni
nafotíte zakázku. Vlastní kód, nic cizího se nespouští.

Jak: z každé zasunuté karty přečte VZOREK úseků (výchozí 640 po 512 KiB = 320 MiB) rozesetých
po celém zařízení (stratifikovaně: karta rozdělená na stejná pásma, v každém náhodné místo,
takže každá další kontrola trefí jiná místa), přímo z /dev/rdiskN, O_RDONLY + F_NOCACHE.
Před čtením ověří velikost sektoru a kapacitu (ioctl), po čtení, že zařízení je pořád totéž.
Vzorky seskupí do 64 dlaždic (mapa čtení). Výsledek jednou větou, historie do
~/Library/Application Support/Import karty/kontrola-karty.jsonl (jen výsledky a offsety chyb,
žádná data z karty).
Je to vzorek, ne čtení celé karty: zelená znamená „ve vzorku žádná chyba“, ne záruku.

Práva: /dev/rdiskN patří root:operator (640), běžný uživatel ho sám otevřít nesmí. Otevře ho
systémový /usr/libexec/authopen (heslo správce nebo Touch ID v dialogu macOS, právo
sys.openfile.readonly.<zařízení>) a předá tomuto procesu hotový deskriptor JEN PRO ČTENÍ
(-stdoutpipe, bez -w/-a/-c/-o). Skript po převzetí ověří, že deskriptor je O_RDONLY. Čte se
pak pod přihlášeným uživatelem, nic neběží jako root a nic se neinstaluje. Heslo zadáváte do
dialogu macOS, aplikace ani skript ho nevidí.
Proč ne root (sudo, osascript „with administrator privileges“): macOS hlídá čtení
vyměnitelných médií i pro roota (TCC „Vyměnitelné svazky“, odpovědný proces = Import karty.app).
Proces běžící jako root se uživatelského souhlasu nedoptá, takže open() vrátí EPERM i po
zadání hesla. authopen se ptá na souhlas aplikace pod uživatelem. Souhlas „Vyměnitelné
svazky“ se vyvolá předem obyčejným výpisem karty (běžný dialog macOS „Povolit“).

Pojistky:
  - NIKDY nezapisuje na kartu: zařízení se otevírá jen O_RDONLY. Brána `--check` (pouští ji
    build.sh) odmítne zdroják, ve kterém by se v čtecí části objevil zápisový příznak nebo
    zápis do deskriptoru, a authopen volaný jinak než jen pro čtení.
  - Karta = svazek v /Volumes se složkou DCIM, ne svazek cíle ("cil") ani disk z
    "chranene_disky"; celý disk s RemovableMedia = ano, fyzický (ne APFS kontejner), ne obraz
    disku, ne tentýž fyzický disk jako cíl nebo chráněný disk, nejvýš
    "kontrola_karty.max_karta_gb" (výchozí 2200 GB). Stejná logika jako vysouvání v aplikaci.
    Čtecí část kartu ověří znovu sama těsně před otevřením.
  - Neběží souběžně s kopií ani s plánem (pgrep „import-karty.py“, zámek spust-kopii.sh);
    spust-kopii.sh naopak nepustí kopii, dokud běží kontrola.
  - Spouští se jen tlačítkem „Zkontrolovat kartu“ (Cmd+T) v aplikaci nebo ručně, nikdy sama.
    Automatický import proto kartu bez nového obsahu nechává zasunutou: zasunete ji kvůli kontrole.

Konfigurace (volitelná, ~/.config/import-karty/config.json, klíč "kontrola_karty"):
  "vzorku" (640), "delka_kib" (512), "limit_cteni_s" (300), "max_karta_gb" (2200),
  "tlacitko" (true; false tlačítko v aplikaci skryje).

Model: žádný jazykový model. Je to čisté čtení bloků a počítání, model by nic nepřidal.

Kódy: 0 všechno čitelné (zeleně), 1 nečitelná místa nebo extrémně pomalé čtení, kartu vyřaďte
        (červeně),
      2 kontrola neproběhla nebo nedoběhla (oranžově: žádná karta, zrušený dialog, běží kopie,
        karta vytažena během kontroly ...),
      3 macOS nedovolil Import karty číst kartu: Soukromí › Soubory a složky › Vyměnitelné svazky
        (oranžově + tlačítko, které otevře ten panel Nastavení),
      4 souhlas s kartou je, ale otevření zařízení macOS pořád odmítá (EPERM): Plný přístup
        k disku (oranžově + tlačítko na ten panel). Jen záloha, běžně nemá nastat.

    kontrola-karty.py zkontroluj   # z aplikace (tlačítko) nebo z Terminálu
    kontrola-karty.py --check      # brána: čtecí část bez zápisu na zařízení

Proměnné jen pro test: IMPORT_KARTY_VOLUMES, _LOG, _VZOR_PLAN, _KONTROLA_HISTORIE,
_TEST_OBRAZ=1 (povolí obraz disku jako kartu), _TEST_CHYBA=3,17 (vzorky s umělou chybou
čtení, jen na ověření hlášení).
"""
import errno
import fcntl
import json
import os
import plistlib
import random
import signal
import socket
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import ik_config  # noqa: E402

CFG = ik_config.nacti()
KK = CFG["kontrola_karty"]
E = os.environ
HOME = os.path.expanduser("~")
VOLUMES = E.get("IMPORT_KARTY_VOLUMES", "/Volumes")
KOPIE_LOG = E.get("IMPORT_KARTY_LOG", HOME + "/Library/Logs/import-karty.log")
KOPIE_ZAMEK = KOPIE_LOG + ".lock"
VZOR_PLAN = E.get("IMPORT_KARTY_VZOR_PLAN", "import-karty.py")   # kopie i plán
HISTORIE = E.get("IMPORT_KARTY_KONTROLA_HISTORIE", ik_config.APP_SUPPORT + "/kontrola-karty.jsonl")
TEST_OBRAZ = E.get("IMPORT_KARTY_TEST_OBRAZ") == "1"
# Svazek cíle a chráněné disky nejsou kartou nikdy (stejně jako v karta-pripojena.py a aplikaci).
SVAZEK_CILE = ik_config.svazek_cile(CFG["cil"])
ZNAME = {"Macintosh HD", "Recovery"} | set(CFG["chranene_disky"]) | (
    {os.path.basename(SVAZEK_CILE)} if SVAZEK_CILE else set())

VZORKU = max(1, int(KK["vzorku"]))
DLAZDIC = min(64, VZORKU)        # dlaždic mapy čtení (aspoň jeden vzorek na dlaždici)
DELKA = int(KK["delka_kib"]) * 1024    # bajtů na vzorek
MAX_KARTA = int(float(KK["max_karta_gb"]) * 1e9)
LIMIT_CTENI = int(KK["limit_cteni_s"])  # s na celé čtení; karta, která vzorek nepřečte za 5 min, odchází
POMALY = 2.0                  # s na vzorek, zapisuje se do historie
F_NOCACHE = 48                # <sys/fcntl.h>
DKIOCGETBLOCKSIZE = 0x40046418   # _IOR('d', 24, uint32_t)
DKIOCGETBLOCKCOUNT = 0x40086419  # _IOR('d', 25, uint64_t)

OK, VYRAD, NEPROBEHLO, BEZ_SOUHLASU, BEZ_FDA = 0, 1, 2, 3, 4
AUTHOPEN = "/usr/libexec/authopen"
LIMIT_HESLO = 600             # s na zadání hesla v dialogu authopen


def diskutil(cesta):
    try:
        r = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", cesta],
                           capture_output=True, timeout=20)
        return plistlib.loads(r.stdout) if r.returncode == 0 else None
    except Exception:
        return None


def gb(n):
    return "{:.0f} GB".format(n / 1e9) if n >= 1e9 else "{:.0f} MB".format(n / 1e6)


# ---------------------------------------------------------------- čtecí část (i jako správce)

def proc_ne_zarizeni(i, ocekavane, povolit_obraz):
    """Proč celý disk NEsmí být čten (None = smí). i = diskutil info celého disku."""
    if not i:
        return "diskutil zařízení nezná (karta vytažena?)"
    if i.get("WholeDisk") is not True:
        return "není celý disk"
    if i.get("RemovableMedia") is not True:
        return "není vyměnitelné médium (karta)"
    obraz = i.get("BusProtocol") == "Disk Image"
    if obraz and not povolit_obraz:
        return "je to obraz disku"
    if i.get("VirtualOrPhysical") == "Virtual" and not obraz:
        return "je to virtuální disk (APFS kontejner)"
    vel = i.get("TotalSize") or i.get("Size") or 0
    if not vel or vel > MAX_KARTA:
        return "nesedí velikost karty ({})".format(vel)
    if ocekavane:
        if vel != ocekavane["velikost"] or i.get("DeviceBlockSize") != ocekavane["sektor"]:
            return "zařízení se změnilo (jiná velikost nebo sektor)"
        if (i.get("MediaName") or "") != ocekavane["media"]:
            return "zařízení se změnilo (jiné médium)"
    return None


def otevri_authopen(rdev):
    """Deskriptor zařízení jen pro čtení od systémového authopen (heslo správce v dialogu macOS).
    Bez -w, -o a -c otevírá authopen vždy O_RDONLY; pro jistotu se to po převzetí ověří."""
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        p = subprocess.Popen([AUTHOPEN, "-stdoutpipe", rdev], stdout=b,
                             stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
    finally:
        b.close()
    fds = []
    try:
        a.settimeout(LIMIT_HESLO)
        _m, fds, _f, _a = socket.recv_fds(a, 16, 4)
    except (OSError, socket.timeout):
        pass
    finally:
        a.close()
    try:
        p.wait(timeout=30 if fds else 5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    err = (p.stderr.read() or b"").decode("utf-8", "replace").strip()
    for navic in fds[1:]:
        os.close(navic)
    if not fds:
        if "not permitted" in err.lower():
            raise OSError(errno.EPERM, "Operation not permitted")
        raise OSError(errno.ECANCELED, "heslo nebylo zadáno ({})".format(err[-160:] or "authopen bez odpovědi"))
    fd = fds[0]
    if fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY:
        os.close(fd)
        raise OSError(errno.EACCES, "authopen nevrátil deskriptor jen pro čtení")
    return fd


def otevri(rdev):
    """Smí-li uživatel číst sám (test, obraz disku): přímo. Jinak přes authopen."""
    if os.access(rdev, os.R_OK):
        return os.open(rdev, os.O_RDONLY)
    return otevri_authopen(rdev)


def cti_kartu(k, povolit_obraz, chyby_test):
    """Přečte vzorky z jedné karty. Vrací dict. Jen O_RDONLY."""
    dev = "/dev/" + k["disk"]
    rdev = "/dev/r" + k["disk"]
    vysl = {"disk": k["disk"], "stav": "neprobehlo", "duvod": ""}
    duvod = proc_ne_zarizeni(diskutil(dev), k, povolit_obraz)
    if duvod:
        vysl["duvod"] = duvod
        return vysl
    try:
        fd = otevri(rdev)
    except OSError as e:
        vysl["duvod"] = "zařízení nejde otevřít pro čtení ({})".format(e.strerror)
        vysl["errno"] = e.errno
        return vysl
    try:
        fcntl.fcntl(fd, F_NOCACHE, 1)
        sektor = struct.unpack("I", fcntl.ioctl(fd, DKIOCGETBLOCKSIZE, b"\0" * 4))[0]
        pocet_bloku = struct.unpack("Q", fcntl.ioctl(fd, DKIOCGETBLOCKCOUNT, b"\0" * 8))[0]
        kapacita = sektor * pocet_bloku
        if sektor != k["sektor"] or kapacita != k["velikost"]:
            vysl["duvod"] = "kapacita nebo sektor nesedí s diskutil ({} x {})".format(sektor, pocet_bloku)
            return vysl
        rdev_id = os.fstat(fd).st_rdev
        # Pásmo zarovnané na sektor: surové zařízení nezarovnaný offset odmítne (EINVAL); bez toho
        # by karta, jejíž kapacita/vzorků není násobek sektoru, vyšla celá „nečitelná“.
        pasmo = (kapacita // VZORKU // sektor) * sektor
        delka = min(DELKA, (pasmo // sektor) * sektor)
        if delka <= 0:
            vysl["duvod"] = "karta je na kontrolu příliš malá"
            return vysl
        rnd = random.SystemRandom()
        vzorky = []   # (offset, ok, sekund, chyba)
        start = time.monotonic()
        prerus = False

        def budik(_s, _f):
            raise TimeoutError()
        signal.signal(signal.SIGALRM, budik)
        signal.alarm(LIMIT_CTENI)
        try:
            for n in range(VZORKU):
                volno = max(0, (pasmo - delka) // sektor)
                off = n * pasmo + rnd.randint(0, volno) * sektor
                t0 = time.monotonic()
                try:
                    if n in chyby_test:
                        raise OSError(5, "umělá chyba (test)")
                    d = os.pread(fd, delka, off)
                    ok = len(d) == delka
                    ch = "" if ok else "krátké čtení {} B".format(len(d))
                except OSError as e:
                    ok, ch = False, "errno {} {}".format(e.errno, e.strerror)
                vzorky.append((off, ok, round(time.monotonic() - t0, 3), ch))
        except TimeoutError:
            prerus = True
        finally:
            signal.alarm(0)
        trvani = round(time.monotonic() - start, 1)
        # zařízení je pořád totéž?
        stejne = True
        try:
            stejne = os.fstat(fd).st_rdev == rdev_id
        except OSError:
            stejne = False
    finally:
        os.close(fd)
    po = diskutil(dev)
    if not stejne or proc_ne_zarizeni(po, k, povolit_obraz):
        vysl["duvod"] = "karta se během kontroly změnila nebo byla vytažena, výsledek neplatí"
        return vysl
    spatne = [v for v in vzorky if not v[1]]
    # karta vytažená během čtení dává chyby všude a diskutil ji pak nezná (ošetřeno výš)
    na_dlazdici = VZORKU // DLAZDIC
    mapa = ""
    for t in range(DLAZDIC):
        cast = vzorky[t * na_dlazdici:(t + 1) * na_dlazdici]
        if not cast:
            mapa += "·"      # nepřečteno (přerušeno limitem)
        elif all(v[1] for v in cast):
            mapa += "■"
        else:
            mapa += "✗"
    vysl.update({
        "stav": "preruseno" if prerus else ("chyby" if spatne else "ok"),
        "precteno": len(vzorky), "vzorku": VZORKU, "delka": delka, "sektor": sektor,
        "kapacita": kapacita, "spatnych": len(spatne), "trvani_s": trvani,
        "nejpomalejsi_s": max([v[2] for v in vzorky] or [0]),
        "pomalych": sum(1 for v in vzorky if v[2] >= POMALY),
        "chyby": [{"offset": v[0], "chyba": v[3]} for v in spatne[:20]],
        "mapa": mapa,
    })
    return vysl


# ---------------------------------------------------------------- běh pod uživatelem

def bezi_kopie_nebo_plan():
    r = subprocess.run(["/usr/bin/pgrep", "-f", VZOR_PLAN], capture_output=True)
    if r.returncode == 0:
        return True
    try:
        pid = int(open(KOPIE_ZAMEK).read().strip())
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def chranene_disky():
    """Fyzické disky cíle a chráněných disků (i pod APFS kontejnerem)."""
    out = set()
    cesty = ([SVAZEK_CILE] if SVAZEK_CILE else []) + [os.path.join(VOLUMES, j) for j in ZNAME]
    for c in cesty:
        if not os.path.ismount(c) and not os.path.isdir(c):
            continue
        i = diskutil(c)
        if not i:
            continue
        w = i.get("ParentWholeDisk")
        if w:
            out.add(w)
            wi = diskutil(w) or {}
            for s in wi.get("APFSPhysicalStores") or []:
                st = diskutil(s.get("APFSPhysicalStore", "")) or {}
                if st.get("ParentWholeDisk"):
                    out.add(st["ParentWholeDisk"])
    return out


def najdi_karty():
    """[(cesta svazku, info svazku, info celého disku)] a [(cesta, proč ne)]."""
    karty, odmitnute = [], []
    try:
        jmena = sorted(os.listdir(VOLUMES))
    except OSError:
        return [], []
    chranene = None
    videne = set()
    for jm in jmena:
        c = os.path.join(VOLUMES, jm)
        if jm.startswith(".") or jm in ZNAME or os.path.islink(c):
            continue
        if not os.path.isdir(os.path.join(c, "DCIM")):
            continue
        if chranene is None:
            chranene = chranene_disky()
        i = diskutil(c)
        if not i:
            odmitnute.append((c, "diskutil ji nezná"))
            continue
        w = i.get("ParentWholeDisk") or ""
        wi = diskutil(w) if w else None
        duvod = proc_ne_zarizeni(wi, None, TEST_OBRAZ)
        if not duvod and w in chranene:
            duvod = "leží na stejném disku jako cíl nebo chráněný disk"
        if not duvod and (i.get("Internal") is True and wi.get("RemovableMedia") is not True):
            duvod = "je to interní disk"
        if duvod:
            odmitnute.append((c, duvod))
            continue
        if w in videne:      # dva oddíly na jedné kartě: číst jednou
            continue
        videne.add(w)
        karty.append((c, i, wi))
    return karty, odmitnute


def historie_nacti():
    out = []
    try:
        with open(HISTORIE, encoding="utf-8") as f:
            for r in f:
                r = r.strip()
                if r:
                    try:
                        out.append(json.loads(r))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def historie_zapis(zaznamy):
    os.makedirs(os.path.dirname(HISTORIE), exist_ok=True)
    with open(HISTORIE, "a", encoding="utf-8") as f:
        for z in zaznamy:
            f.write(json.dumps(z, ensure_ascii=False) + "\n")
    # zpětné čtení: poslední záznamy musí sedět
    posledni = historie_nacti()[-len(zaznamy):] if zaznamy else []
    if [p.get("kdy") for p in posledni] != [z["kdy"] for z in zaznamy]:
        print("Pozor: historie kontroly se nezapsala ({}).".format(HISTORIE))
        return False
    return True


def souhlas_s_kartou(cesta):
    """Výpis karty pod uživatelem. Nemá-li Import karty souhlas „Vyměnitelné svazky“, macOS tu ukáže
    svůj dialog „Povolit“ (s podpisem ad hoc po každém novém buildu). False = souhlas zamítnutý."""
    try:
        os.listdir(cesta)
        return True
    except PermissionError:
        return False
    except OSError:
        return True   # jiná chyba (karta vytažena ...) se ukáže u čtení


def zkontroluj():
    if bezi_kopie_nebo_plan():
        print("Kontrola karty neproběhla: běží kopie nebo plán. Pusť ji, až doběhnou.")
        return NEPROBEHLO
    karty, odmitnute = najdi_karty()
    for c, d in odmitnute:
        print("{}: nekontroluji, {}.".format(os.path.basename(c), d))
    if not karty:
        print("Kontrola karty neproběhla: žádná karta {}.".format(
            "ke kontrole (viz řádky výš)" if odmitnute else "není zasunutá"))
        return NEPROBEHLO
    chyby_test = set()
    if E.get("IMPORT_KARTY_TEST_CHYBA"):
        chyby_test = {int(x) for x in E["IMPORT_KARTY_TEST_CHYBA"].split(",") if x.strip()}
    for c, _i, _wi in karty:
        if not souhlas_s_kartou(c):
            print("Kontrola karty neproběhla: macOS nedovolil aplikaci Import karty číst kartu. "
                  "Klikni na „Otevřít Nastavení“, u Import karty zapni „Vyměnitelné svazky“ "
                  "a dej znovu „Zkontrolovat kartu“.")
            return BEZ_SOUHLASU
    vysledky = []
    for c, i, wi in karty:
        w = i["ParentWholeDisk"]
        k = {"disk": w, "velikost": wi.get("TotalSize") or wi.get("Size"),
             "sektor": wi.get("DeviceBlockSize"), "media": wi.get("MediaName") or ""}
        print("{} ({}, {}): čtu {} míst po celé kartě, jen čtení ...".format(
            os.path.basename(c), w, gb(wi.get("TotalSize") or 0), VZORKU))
        if not os.access("/dev/r" + w, os.R_OK):
            print("macOS se zeptá na heslo (nebo Touch ID) v okně „authopen“: to je systémový "
                  "nástroj, který kartu otevře jen pro čtení. Povolení platí jen pro tuto kontrolu.")
        sys.stdout.flush()
        vysledky.append(cti_kartu(k, TEST_OBRAZ, chyby_test))
    zruseno = [v for v in vysledky if v.get("errno") == errno.ECANCELED]
    if zruseno and len(zruseno) == len(vysledky):
        print("Kontrola karty neproběhla: heslo nebylo zadáno. Karta se nečetla.")
        return NEPROBEHLO

    hist = historie_nacti()
    zaznamy, vety, kody = [], [], []
    kdy = time.strftime("%Y-%m-%dT%H:%M:%S")
    for (c, i, wi), v in zip(karty, vysledky):
        jmeno = os.path.basename(c)
        ident = i.get("VolumeUUID") or i.get("DiskUUID") or jmeno
        minule = [h for h in hist if h.get("karta_id") == ident]
        z = {"kdy": kdy, "karta": jmeno, "karta_id": ident, "disk": v["disk"],
             "media": wi.get("MediaName") or "", "protokol": wi.get("BusProtocol") or "",
             "velikost": wi.get("TotalSize")}
        z.update({k: v[k] for k in v if k not in ("disk",)})
        zaznamy.append(z)
        nazev = "Karta {} ({})".format(jmeno, gb(wi.get("TotalSize") or 0))
        if v["stav"] == "ok":
            veta = "{}: všech {} míst čitelných, karta je v pořádku.".format(nazev, v["precteno"])
            kod = OK
        elif v["stav"] == "chyby":
            veta = "{}: {} z {} míst nejde přečíst. Kartu vyřaď, nefoť na ni zakázku.".format(
                nazev, v["spatnych"], v["precteno"])
            kod = VYRAD
        elif v["stav"] == "preruseno":
            veta = "{}: čte extrémně pomalu (za {} min jen {} z {} míst). Kartu vyřaď.".format(
                nazev, LIMIT_CTENI // 60, v["precteno"], v["vzorku"])
            kod = VYRAD
        else:
            veta = "{}: kontrola neproběhla, {}.".format(nazev, v.get("duvod") or "neznámý důvod")
            kod = NEPROBEHLO
        if "mapa" in v:
            print("{}: mapa čtení od začátku po konec karty (■ čitelné, ✗ nečitelné):".format(jmeno))
            print("  " + v["mapa"])
            print("  {} míst po {} KiB za {} s, nejpomalejší {} s.".format(
                v["precteno"], v["delka"] // 1024, v["trvani_s"], v["nejpomalejsi_s"]))
        if minule:
            m = minule[-1]
            print("  Minule ({}): {}.".format(m.get("kdy", "")[:10],
                  {"ok": "všechno čitelné", "chyby": "{} nečitelných míst".format(m.get("spatnych")),
                   "preruseno": "extrémně pomalá"}.get(m.get("stav"), "neproběhla")))
        vety.append(veta)
        kody.append(kod)
    historie_zapis(zaznamy)
    if len(vety) > 1:
        for v in vety[:-1]:
            print(v)
    kod = VYRAD if VYRAD in kody else (NEPROBEHLO if NEPROBEHLO in kody else OK)
    if any(v.get("errno") == errno.EPERM for v in vysledky) and kod != VYRAD:
        print("Kontrola karty neproběhla: macOS pořád nedovolí kartu otevřít. Klikni na „Otevřít "
              "Nastavení“, zapni u Import karty „Plný přístup k disku“ (není-li v seznamu, přidej "
              "ji tlačítkem +) a dej znovu „Zkontrolovat kartu“.")
        return BEZ_FDA
    if len(vety) > 1 and kod == VYRAD:
        print("Aspoň jednu kartu vyřaď: " + " ".join(v for v, k in zip(vety, kody) if k == VYRAD))
    else:
        print(vety[-1])
    return kod


def check():
    """Brána: čtecí kód nesmí obsahovat zápisový příznak ani zápis do souborového deskriptoru."""
    src = open(os.path.abspath(__file__), encoding="utf-8").read()
    cteci = src.split("# ---------------------------------------------------------------- čtecí část")[1]
    cteci = cteci.split("# ---------------------------------------------------------------- běh pod uživatelem")[0]
    zakazane = ["O_" + "WRONLY", "O_" + "RDWR", "O_" + "CREAT", "os." + "write", "os." + "pwrite",
                "os." + "ftruncate", "DKIOC" + "UNMAP", "DKIOC" + "SYNCHRONIZE"]
    nalez = [z for z in zakazane if z in cteci]
    # authopen smí dostat jen -stdoutpipe a cestu (bez -w/-a/-c/-o = jen čtení)
    volani = [r for r in cteci.splitlines() if "[AUTHOPEN" in r]
    if len(volani) != 1 or '[AUTHOPEN, "-stdoutpipe", rdev]' not in volani[0]:
        nalez.append("authopen jinak než jen pro čtení")
    if nalez or "os.open(rdev, os.O_RDONLY)" not in cteci or "!= os.O_RDONLY" not in cteci:
        print("BRÁNA kontrola-karty: čtecí část není jen pro čtení: {}".format(nalez or "chybí O_RDONLY"))
        return 1
    print("BRÁNA kontrola-karty: OK, čtecí část jen čte.")
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["zkontroluj"]:
        sys.exit(zkontroluj())
    elif a[:1] == ["--check"]:
        sys.exit(check())
    else:
        print(__doc__)
        sys.exit(2)
