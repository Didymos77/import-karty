#!/usr/bin/env python3
"""import-karty.py: zkopíruje paměťovou kartu z foťáku na cílový disk a fotky rozdělí podle dne.

Copies a camera memory card to a destination disk and sorts photos by day (and by job,
when a calendar or job folder says so). Copy only, SHA-256 verified, never deletes.

Model: žádný. Deterministický skript, žádné volání jazykového modelu ani sítě
(kromě volitelného čtení Google Calendar).

Kam co jde (<cil> = klíč "cil" v konfiguraci, viz ik_config.py):
  * časové okno se zakázkou (událost ve foto kalendáři, událost s klíčovým slovem
    v dalším kalendáři, karta zakázky nebo složka `<YYYY-MM-DD>_<název>` na disku):
        <cil>/<rok>/<YYYY-MM-DD>_<název události>/<stejný název>_TRASH/
    Fotky z karty jdou vždy do `_TRASH` (výběr se dělá až potom).
  * všechno ostatní je deníček:  <cil>/<rok>/<YYYY-MM-DD>/
  * Časové okno zakázky = začátek události minus 60 min až konec plus 90 min
    (nastavitelné). Mimo okno jde snímek do deníčku téhož dne.
    Zakázka bez času (celodenní, jen karta, jen složka) bere celý den.
  * Víc zakázek v okně: dělí začátek události, snímky do 2 min od hranice
    jdou do `_TRASH` obou.
  * Video jde podle svého času stejně jako fotky, jen do podsložky `VIDEO`.

Co už bylo importováno, se přeskočí:
  1. evidence (klíč jméno|velikost|čas pořízení),
  2. soubor kdekoli pod <cil>/<rok>/ se stejným jménem a velikostí,
     nebo (fotka přejmenovaná po výběru) se stejnou velikostí a časem z EXIF.
     Složky z "vynechat_slozky" se nečtou.
     Při ostré kopii se u takové shody porovná i SHA-256 karta proti disku;
     když obsah nesedí, soubor se kopíruje znovu.
  3. snímky starší než `--od YYYY-MM-DD`. Při PRVNÍM ostrém běhu (prázdná evidence)
     je `--od` povinné: hranici určí člověk, skript nehádá.
  Zásada: když si skript není jistý, radši zkopíruje víc. Duplikát stojí jen
  místo, chybějící fotka je jediná skutečná chyba.

ZLATÉ PRAVIDLO: jen kopírování. Žádné mazání, přesun ani přejmenování fotek,
žádný zápis na kartu. Skript jen zakládá nové složky a kopíruje do nich nové
soubory. Existující soubor nikdy nepřepíše. Každou kopii ověří SHA-256 proti kartě.

Použití:
    python3 import-karty.py                     # náhled, nic nekopíruje
    python3 import-karty.py --od 2026-12-10     # starší snímky brát za hotové
    python3 import-karty.py --den 2026-12-24    # jen vybrané dny (opakovatelné)
    python3 import-karty.py --karta "/Volumes/Untitled"
    python3 import-karty.py --kopirovat         # ostrá kopie
"""

import argparse
import collections
import datetime as dt
import errno
import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import ik_config  # noqa: E402

CFG = ik_config.nacti()
WIP_ROOT = CFG["cil"]
SVAZEK_CILE = ik_config.svazek_cile(WIP_ROOT)
EVIDENCE = CFG["evidence"]
ZAK_DIR = CFG["karty_zakazek"]
KAL = CFG["kalendar"] or {}
FOTO_KALENDARE = list(KAL.get("zakazky") or [])
KLICOVE_KALENDARE = list(KAL.get("s_klicovym_slovem") or [])
# IMPORT_KARTY_VOLUMES jen pro test: složka s falešnými kartami, stejný klíč jako v aplikaci.
VOLUMES = os.environ.get("IMPORT_KARTY_VOLUMES", "/Volumes")
CARD_GLOB = os.path.join(VOLUMES, "*", "DCIM", "*")
_ZAMEK_FD = None

RAW_EXT = {".arw", ".dng", ".cr2", ".cr3", ".nef", ".raf", ".orf", ".rw2"}
FOTO_EXT = RAW_EXT | {".jpg", ".jpeg", ".heic", ".hif"}
VIDEO_EXT = {".mp4", ".mov", ".mts", ".m2ts"}
MEDIA_EXT = FOTO_EXT | VIDEO_EXT

PRED_ZACATKEM = dt.timedelta(minutes=CFG["pred_zacatkem_min"])
PO_KONCI = dt.timedelta(minutes=CFG["po_konci_min"])
HRANICE = dt.timedelta(minutes=2)

# Schránky jiných importérů: při hledání „už importováno“ se nečtou.
VYNECHAT = {s.lower() for s in CFG["vynechat_slozky"]}
ZAKAZKOVA = re.compile(r"^(\d{4}-\d{2}-\d{2})_(.+)$")
DENNI = re.compile(r"^\d{4}-\d{2}-\d{2}$")
USPECH = "Všechno z karty je na cílovém disku"

CTI_UDALOSTI = """
import json, sys
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
s = build("calendar", "v3", credentials=Credentials.from_authorized_user_file(sys.argv[1]))
out = []
for cid in sys.argv[4:]:
    tok = None
    while True:
        r = s.events().list(calendarId=cid, timeMin=sys.argv[2], timeMax=sys.argv[3],
                            singleEvents=True, orderBy="startTime", pageToken=tok).execute()
        for e in r.get("items", []):
            out.append({"cal": cid, "id": e["id"], "summary": e.get("summary", ""),
                        "status": e.get("status", ""), "start": e["start"], "end": e["end"]})
        tok = r.get("nextPageToken")
        if not tok:
            break
print(json.dumps(out))
"""


def nfc(s):
    return unicodedata.normalize("NFC", s)


def dir_exists(parent, name):
    """Hledá i přes NFD/NFC rozdíl, který macOS do názvů zavádí."""
    target = nfc(name)
    if not os.path.isdir(parent):
        return None
    for entry in os.listdir(parent):
        if nfc(entry) == target and os.path.isdir(os.path.join(parent, entry)):
            return os.path.join(parent, entry)
    return None


def read_front_matter(path):
    """Plochá skalární pole z YAML hlavičky. Bez závislosti na pyyaml."""
    out = {}
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    if not lines or lines[0].strip() != "---":
        return out
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if not m:
            continue
        raw = re.sub(r"\s+#.*$", "", m.group(2).strip()).strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            raw = raw[1:-1]
        out[m.group(1)] = raw
    return out


def slova_nazvu(s):
    """Název na množinu slov bez diakritiky a interpunkce (jiné pořadí, & versus a, NFD/NFC)."""
    bez = unicodedata.normalize("NFKD", s)
    bez = "".join(c for c in bez if not unicodedata.combining(c))
    return frozenset(k for k in re.split(r"[^0-9a-zA-Z]+", bez.lower()) if k and k not in {"a", "and"})


# ---------------------------------------------------------------- čas pořízení

def _cas_z_textu(raw):
    if not raw:
        return None
    try:
        return dt.datetime.strptime(raw.strip()[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def exif_z_tiff(d):
    """DateTimeOriginal, jinak DateTime, z TIFF bufferu. Offsety jsou od začátku bufferu."""
    try:
        if len(d) < 8 or d[:2] not in (b"II", b"MM"):
            return None
        bo = "<" if d[:2] == b"II" else ">"

        def u16(o):
            return struct.unpack(bo + "H", d[o:o + 2])[0]

        def u32(o):
            return struct.unpack(bo + "I", d[o:o + 4])[0]

        def ifd(o):
            n = u16(o)
            if n > 512 or o + 2 + 12 * n > len(d):
                raise ValueError("IFD")
            return {u16(o + 2 + 12 * i): (u16(o + 2 + 12 * i + 2), u32(o + 2 + 12 * i + 4),
                                          o + 2 + 12 * i + 8)
                    for i in range(n)}

        def text(ent):
            typ, cnt, vo = ent
            if typ != 2 or cnt < 1 or cnt > 64:
                return None
            off = vo if cnt <= 4 else u32(vo)
            return d[off:off + cnt].rstrip(b"\0").decode("ascii", "replace")

        i0 = ifd(u32(4))
        raw = None
        if 0x8769 in i0:
            ex = ifd(u32(i0[0x8769][2]))
            if 0x9003 in ex:
                raw = text(ex[0x9003])
        if raw is None and 0x9003 in i0:
            raw = text(i0[0x9003])
        if raw is None and 0x132 in i0:
            raw = text(i0[0x132])
        return _cas_z_textu(raw)
    except (struct.error, ValueError, IndexError, KeyError):
        return None


def _jpeg_tiff(fh):
    """TIFF z APP1 Exif v JPEG. Čte markery až po SOS, i když je před Exif velký náhled."""
    if fh.read(2) != b"\xff\xd8":
        return None
    while True:
        b = fh.read(1)
        if not b:
            return None
        if b != b"\xff":
            continue
        marker = fh.read(1)
        while marker == b"\xff":
            marker = fh.read(1)
        if not marker or marker in (b"\xd9", b"\xda"):
            return None
        if marker in (b"\xd8", b"\x01") or b"\xd0" <= marker <= b"\xd7":
            continue
        ln = fh.read(2)
        if len(ln) < 2:
            return None
        seglen = struct.unpack(">H", ln)[0]
        if seglen < 2:
            return None
        data = fh.read(seglen - 2)
        if len(data) < seglen - 2:
            return None
        if marker == b"\xe1" and data.startswith(b"Exif\x00\x00"):
            return data[6:]
    return None


def _raf_tiff_nebo_cas(path):
    """RAF: čas je v Exifu vloženého JPEG, offset a délka jsou v hlavičce na 0x54."""
    with open(path, "rb") as fh:
        head = fh.read(92)
        if len(head) < 92 or not head.startswith(b"FUJIFILMCCD-RAW"):
            return None
        off, ln = struct.unpack(">II", head[0x54:0x5C])
        if off < 92 or ln < 4 or ln > 64 * 1024 * 1024:
            return None
        fh.seek(off)
        jpeg = fh.read(ln)
    if not jpeg.startswith(b"\xff\xd8"):
        return None
    import io
    return exif_z_tiff(_jpeg_tiff(io.BytesIO(jpeg)) or b"")


def _boxy(fh, start, end):
    """ISO BMFF boxy v rozsahu [start, end). Vrací (typ, obsah_od, obsah_do, uuid)."""
    pos = start
    while pos + 8 <= end:
        fh.seek(pos)
        hdr = fh.read(8)
        if len(hdr) < 8:
            return
        size, typ = struct.unpack(">I4s", hdr)
        hdrlen = 8
        if size == 1:
            ext = fh.read(8)
            if len(ext) < 8:
                return
            size = struct.unpack(">Q", ext)[0]
            hdrlen = 16
        elif size == 0:
            size = end - pos
        if size < hdrlen or pos + size > end:
            return
        uuid = None
        body = pos + hdrlen
        if typ == b"uuid":
            uuid = fh.read(16)
            if len(uuid) < 16:
                return
            body = pos + hdrlen + 16
        yield typ, body, pos + size, uuid
        pos += size


def _precti(fh, start, end, limit=8 * 1024 * 1024):
    n = end - start
    if n <= 0 or n > limit:
        return b""
    fh.seek(start)
    return fh.read(n)


def _heif_exif(path):
    """HEIC/HIF: položka Exif v meta/iinf+iloc, pak TIFF."""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        konec = fh.tell()
        meta = None
        for typ, body, box_end, _ in _boxy(fh, 0, konec):
            if typ == b"meta":
                meta = (body + 4, box_end)  # FullBox: verze a příznaky
                break
        if not meta:
            return None
        iinf = iloc = idat = None
        for typ, body, box_end, _ in _boxy(fh, meta[0], meta[1]):
            if typ == b"iinf":
                iinf = _precti(fh, body, box_end)
            elif typ == b"iloc":
                iloc = _precti(fh, body, box_end)
            elif typ == b"idat":
                idat = (body, box_end)
        if not iinf or not iloc:
            return None
        exif_id = _heif_exif_id(iinf)
        if exif_id is None:
            return None
        loc = _heif_iloc(iloc, exif_id)
        if not loc:
            return None
        method, offset, length = loc
        if length < 8 or length > 8 * 1024 * 1024:
            return None
        if method == 1 and idat:
            payload = _precti(fh, idat[0] + offset, idat[0] + offset + length)
        elif method == 0:
            payload = _precti(fh, offset, offset + length)
        else:
            return None
        if len(payload) < 8:
            return None
        skip = struct.unpack(">I", payload[:4])[0]
        tiff = payload[4 + skip:]
        return exif_z_tiff(tiff)


def _heif_exif_id(iinf):
    if len(iinf) < 6:
        return None
    version = iinf[0]
    pos = 4
    if version == 0:
        if pos + 2 > len(iinf):
            return None
        count = struct.unpack(">H", iinf[pos:pos + 2])[0]
        pos += 2
    else:
        if pos + 4 > len(iinf):
            return None
        count = struct.unpack(">I", iinf[pos:pos + 4])[0]
        pos += 4
    for _ in range(min(count, 256)):
        if pos + 8 > len(iinf):
            return None
        size, typ = struct.unpack(">I4s", iinf[pos:pos + 8])
        if size < 8 or pos + size > len(iinf) or typ != b"infe":
            return None
        body = iinf[pos + 8:pos + size]
        if len(body) >= 12 and body[0] >= 2:
            if body[0] == 2:
                item_id = struct.unpack(">H", body[4:6])[0]
                item_type = body[8:12]
            else:
                item_id = struct.unpack(">I", body[4:8])[0]
                item_type = body[10:14]
            if item_type == b"Exif":
                return item_id
        pos += size
    return None


def _heif_iloc(iloc, want_id):
    if len(iloc) < 8:
        return None
    version = iloc[0]
    offset_size = iloc[4] >> 4
    length_size = iloc[4] & 0x0F
    base_size = iloc[5] >> 4
    index_size = (iloc[5] & 0x0F) if version in (1, 2) else 0
    pos = 6
    if version < 2:
        if pos + 2 > len(iloc):
            return None
        count = struct.unpack(">H", iloc[pos:pos + 2])[0]
        pos += 2
    else:
        if pos + 4 > len(iloc):
            return None
        count = struct.unpack(">I", iloc[pos:pos + 4])[0]
        pos += 4

    def uint(p, n):
        if n == 0:
            return 0, p
        if p + n > len(iloc):
            raise ValueError("iloc")
        return int.from_bytes(iloc[p:p + n], "big"), p + n

    try:
        for _ in range(min(count, 256)):
            if version < 2:
                item_id, pos = uint(pos, 2)
            else:
                item_id, pos = uint(pos, 4)
            method = 0
            if version in (1, 2):
                raw, pos = uint(pos, 2)
                method = raw & 0x0F
            _dref, pos = uint(pos, 2)
            base, pos = uint(pos, base_size)
            extent_count, pos = uint(pos, 2)
            if extent_count < 1:
                continue
            # bereme první extent; Exif položka bývá v jednom kuse
            if index_size:
                _, pos = uint(pos, index_size)
            extent_off, pos = uint(pos, offset_size)
            extent_len, pos = uint(pos, length_size)
            for _e in range(extent_count - 1):
                if index_size:
                    _, pos = uint(pos, index_size)
                _, pos = uint(pos, offset_size)
                _, pos = uint(pos, length_size)
            if item_id == want_id:
                return method, base + extent_off, extent_len
    except ValueError:
        return None
    return None


def _cr3_exif(path):
    """CR3: DateTimeOriginal je v moov/uuid CMT2, záloha DateTime v CMT1."""
    canon = bytes.fromhex("85c0b687820f11e08111f4ce462b6a48")
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        konec = fh.tell()
        moov = None
        for typ, body, box_end, _ in _boxy(fh, 0, konec):
            if typ == b"moov":
                moov = (body, box_end)
                break
        if not moov:
            return None
        cmt = {}
        for typ, body, box_end, uuid in _boxy(fh, moov[0], moov[1]):
            if typ != b"uuid" or uuid != canon:
                continue
            for inner, ibody, iend, _ in _boxy(fh, body, box_end):
                if inner in (b"CMT1", b"CMT2"):
                    cmt[inner] = _precti(fh, ibody, iend, limit=1024 * 1024)
        for key in (b"CMT2", b"CMT1"):
            t = exif_z_tiff(cmt.get(key) or b"")
            if t:
                return t
    return None


def exif_datum(path):
    """DateTimeOriginal z fotky. TIFF RAW, JPEG, RAF, HEIC/HIF, CR3. Bez exiftoolu."""
    try:
        with open(path, "rb") as fh:
            magie = fh.read(16)
        if magie[:2] in (b"II", b"MM"):
            with open(path, "rb") as fh:
                return exif_z_tiff(fh.read(1024 * 1024))
        if magie[:2] == b"\xff\xd8":
            with open(path, "rb") as fh:
                return exif_z_tiff(_jpeg_tiff(fh) or b"")
        if magie.startswith(b"FUJIFILMCCD-RAW"):
            return _raf_tiff_nebo_cas(path)
        if magie[4:8] == b"ftyp":
            brand = magie[8:12]
            if brand in (b"crx ", b"CRX "):
                return _cr3_exif(path)
            return _heif_exif(path)
        return None
    except (OSError, struct.error, ValueError, IndexError, KeyError):
        return None


def video_datum(path):
    """Sony XML vedle videa (CreationDate), jinak ffprobe creation_time."""
    base = os.path.splitext(path)[0]
    for xml in glob.glob(base + "M01.XML") + glob.glob(base + "M01.xml"):
        try:
            for el in ET.parse(xml).getroot().iter():
                if el.tag.endswith("CreationDate") and el.get("value"):
                    t = dt.datetime.fromisoformat(el.get("value"))
                    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t
        except (ET.ParseError, ValueError, OSError):
            pass
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format_tags=creation_time",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, timeout=30)
        v = r.stdout.strip()
        if v:
            t = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
            return t.astimezone().replace(tzinfo=None)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    return None


def cas_porizeni(path):
    """Vrátí (datetime, zdroj). Zdroj: exif, video, mtime."""
    ext = os.path.splitext(path)[1].lower()
    t = video_datum(path) if ext in VIDEO_EXT else exif_datum(path)
    if t:
        return t, ("video" if ext in VIDEO_EXT else "exif")
    return dt.datetime.fromtimestamp(os.path.getmtime(path)), "mtime"


# ---------------------------------------------------------------- karta

def najdi_karty(omezit):
    """Kořeny karet: svazky, které mají DCIM. Nikdy svazek cíle ani chráněný disk."""
    roots = sorted({os.path.dirname(os.path.dirname(p)) for p in glob.glob(CARD_GLOB)})
    chranene = set(CFG["chranene_disky"])
    roots = [r for r in roots if r != SVAZEK_CILE and os.path.basename(r) not in chranene]
    if omezit:
        roots = [r for r in roots if os.path.realpath(r) in
                 {os.path.realpath(o.rstrip("/")) for o in omezit}]
    return roots


def soubory_na_karte(root):
    out = []
    kde = glob.glob(os.path.join(root, "DCIM", "*")) + [
        os.path.join(root, "PRIVATE", "M4ROOT", "CLIP"),
        os.path.join(root, "PRIVATE", "AVCHD", "BDMV", "STREAM")]
    for d in kde:
        if not os.path.isdir(d):
            continue
        for e in sorted(os.listdir(d)):
            p = os.path.join(d, e)
            if e.startswith("._") or not os.path.isfile(p):
                continue
            if os.path.splitext(e)[1].lower() in MEDIA_EXT:
                out.append(p)
    return out


# ---------------------------------------------------------------- disk

def projdi_disk(roky):
    """Index souborů pod <cil>/<rok>/ kromě složek z vynechat_slozky.

    Vrátí (podle_jmena {(jméno, velikost): cesta}, podle_velikosti {velikost: [cesty]}).
    """
    jmena, velikosti = {}, collections.defaultdict(list)
    for rok in roky:
        top = os.path.join(WIP_ROOT, rok)
        if not os.path.isdir(top):
            continue
        for cur, dirs, files in os.walk(top):
            if cur == top:
                dirs[:] = [d for d in dirs if nfc(d).lower() not in VYNECHAT]
            for f in files:
                if f.startswith("."):
                    continue
                ext = os.path.splitext(f)[1].lower()
                if ext not in MEDIA_EXT:
                    continue
                p = os.path.join(cur, f)
                try:
                    sz = os.path.getsize(p)
                except OSError:
                    continue
                jmena.setdefault((nfc(f).lower(), sz), p)
                velikosti[sz].append(p)
    return jmena, velikosti


# ---------------------------------------------------------------- zakázky

def _pulnoc(den):
    """Půlnoc v místním časovém pásmu jako RFC 3339 (pro Google Calendar)."""
    return dt.datetime.fromisoformat(den).astimezone().isoformat()


def cist_kalendar(od, do):
    """Události z nastavených kalendářů. [] = kalendář nenastaven, None = nejde přečíst.

    Google knihovny (google-api-python-client, google-auth) stačí mít v samostatném
    virtualenvu, cesta je v konfiguraci (kalendar.python), token v kalendar.token.
    """
    kalendare = FOTO_KALENDARE + KLICOVE_KALENDARE
    if not kalendare:
        return []
    if not (KAL.get("python") and KAL.get("token")):
        return None
    try:
        r = subprocess.run(
            [KAL["python"], "-c", CTI_UDALOSTI, KAL["token"],
             _pulnoc(od), _pulnoc(do)] + kalendare,
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def _cas(x):
    if "dateTime" in x:
        return dt.datetime.fromisoformat(x["dateTime"]).astimezone().replace(tzinfo=None), True
    return dt.datetime.fromisoformat(x["date"]), False


def bez_diakritiky(s):
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def cisty_nazev(summary):
    """Název události pro složku: bez emoji na začátku, bez / a :."""
    t = re.sub(r"^\W+", "", nfc(summary).strip())
    return re.sub(r"[/:]", "-", t).strip()


def karty_zakazek(od, do):
    out = []
    if not ZAK_DIR or not os.path.isdir(ZAK_DIR):
        return out
    for fn in sorted(os.listdir(ZAK_DIR)):
        if not (fn.startswith("zak-") and fn.endswith(".md")):
            continue
        fm = read_front_matter(os.path.join(ZAK_DIR, fn))
        d = (fm.get("shoot_date") or "").strip()
        if not d or not (od <= d < do):
            continue
        if (fm.get("status") or "").startswith("archived"):
            continue
        fm["_soubor"] = fn[:-3]
        out.append(fm)
    return out


class Zakazka:
    def __init__(self, datum, nazev, zdroj, start=None, konec=None, karta=None):
        self.datum, self.nazev, self.zdroj = datum, nazev, zdroj
        self.start, self.konec, self.karta = start, konec, karta
        self.slozka = None      # existující složka na disku (kořen roku)
        self.v_mesicni = None   # nalezena jen v měsíční složce (jen informace)

    @property
    def casovana(self):
        return self.start is not None

    def okno(self):
        return self.start - PRED_ZACATKEM, self.konec + PO_KONCI

    def cil_slozka(self):
        return self.slozka or os.path.join(WIP_ROOT, self.datum[:4],
                                           "{}_{}".format(self.datum, self.nazev))

    def cil_trash(self):
        s = self.cil_slozka()
        return os.path.join(s, os.path.basename(s) + "_TRASH")

    def popis(self):
        return "{} {}".format(self.start.strftime("%H:%M") if self.start else "celý den",
                              os.path.basename(self.cil_slozka()))


def sestav_zakazky(od, do, udalosti):
    """Zakázky v rozsahu ze čtyř zdrojů, sloučené, se složkou na disku."""
    zak = []
    ids_kalendare = set()
    for e in udalosti or []:
        if e["status"] == "cancelled":
            continue
        s = e["summary"] or ""
        if bez_diakritiky(s).lstrip().startswith("zruseno"):
            continue
        slovo = bez_diakritiky(KAL.get("klicove_slovo") or "foceni")
        if e["cal"] in KLICOVE_KALENDARE and e["cal"] not in FOTO_KALENDARE \
                and slovo not in bez_diakritiky(s):
            continue
        start, cas = _cas(e["start"])
        konec, _ = _cas(e["end"])
        z = Zakazka(start.date().isoformat(), cisty_nazev(s),
                    "foto kalendář" if e["cal"] in FOTO_KALENDARE else "kalendář (klíčové slovo)",
                    start if cas else None, konec if cas else None)
        z.event_id = e["id"]
        ids_kalendare.add(e["id"])
        zak.append(z)

    for fm in karty_zakazek(od, do):
        cal = (fm.get("shoot_date_cal") or "").strip()
        hit = [z for z in zak if getattr(z, "event_id", None) == cal]
        if hit:
            hit[0].karta = fm["_soubor"]
            continue
        z = Zakazka(fm["shoot_date"], re.sub(r"[/:]", "-", nfc(fm.get("name") or fm["_soubor"])),
                    "karta zakázky", karta=fm["_soubor"])
        zak.append(z)

    # složky na disku
    podle_dne = collections.defaultdict(list)
    for z in zak:
        podle_dne[z.datum].append(z)
    roky = sorted({od[:4], do[:4]})
    for rok in roky:
        top = os.path.join(WIP_ROOT, rok)
        if not os.path.isdir(top):
            continue
        for entry in sorted(os.listdir(top)):
            m = ZAKAZKOVA.match(nfc(entry))
            p = os.path.join(top, entry)
            if not m or not os.path.isdir(p) or entry.endswith("_TRASH"):
                continue
            datum = m.group(1)
            if not (od <= datum < do):
                continue
            dne = podle_dne[datum]
            presne = [z for z in dne if nfc("{}_{}".format(z.datum, z.nazev)) == nfc(entry)]
            slova = [z for z in dne if z.slozka is None and
                     slova_nazvu(z.nazev) == slova_nazvu(entry) - slova_nazvu(datum)]
            volne = [z for z in dne if z.slozka is None]
            if presne:
                presne[0].slozka = p
            elif len(slova) == 1:
                slova[0].slozka = p
            elif len(volne) == 1 and len([e for e in os.listdir(top)
                                          if e.startswith(datum + "_")
                                          and not e.endswith("_TRASH")]) == 1:
                volne[0].slozka = p   # název složky bývá zkrácený
            elif not dne:
                z = Zakazka(datum, m.group(2), "složka na disku")
                z.slozka = p
                zak.append(z)
                podle_dne[datum].append(z)
            else:
                print("⚠️  {}: složka {} nesedí na žádnou zakázku toho dne, "
                      "nechávám ji být.".format(datum, entry))

    # informace: zakázka už zpracovaná a přesunutá do měsíční složky (<rok>/<MM-název>/)
    for z in zak:
        if z.slozka:
            continue
        for mes in glob.glob(os.path.join(WIP_ROOT, z.datum[:4], "[0-9][0-9]-*")):
            for kand in glob.glob(os.path.join(mes, z.datum + "_*")):
                if os.path.isdir(kand):
                    z.v_mesicni = kand
    return zak


def prirad(t, zak):
    """Seznam zakázek pro snímek s časem t. Prázdný = deníček."""
    den = t.date().isoformat()
    casovane = [z for z in zak if z.casovana and z.okno()[0] <= t <= z.okno()[1]]
    if casovane:
        casovane.sort(key=lambda z: z.start)
        vybrana = casovane[0]
        for z in casovane:
            if z.start <= t + HRANICE:
                vybrana = z
        out = {vybrana}
        for z in casovane:
            if z is not vybrana and abs(t - z.start) <= HRANICE:
                out.add(z)
        return sorted(out, key=lambda z: z.start)
    celodenni = [z for z in zak if not z.casovana and z.datum == den]
    if celodenni:
        return celodenni
    return []


# ---------------------------------------------------------------- evidence

def nacti_evidenci():
    if not os.path.exists(EVIDENCE):
        return {"verze": 1, "soubory": {}}
    with open(EVIDENCE, encoding="utf-8") as fh:
        return json.load(fh)


def uloz_evidenci(ev):
    os.makedirs(os.path.dirname(EVIDENCE), exist_ok=True)
    tmp = EVIDENCE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(ev, fh, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, EVIDENCE)
    with open(EVIDENCE, encoding="utf-8") as fh:   # zpětné čtení
        if len(json.load(fh)["soubory"]) != len(ev["soubory"]):
            raise SystemExit("CHYBA: evidence se nezapsala celá ({})".format(EVIDENCE))


def klic(jmeno, velikost, t):
    return "{}|{}|{}".format(nfc(jmeno), velikost, t.strftime("%Y-%m-%dT%H:%M:%S"))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(8 * 1024 * 1024), b""):
            h.update(blk)
    return h.hexdigest()


# ---------------------------------------------------------------- kopie

def zaloz_slozky(cil_dir, je_trash):
    """Založí jen chybějící složky. Nic jiného na disku nemění."""
    if not cil_dir.startswith(WIP_ROOT + "/"):
        raise SystemExit("CHYBA: cíl {} není pod kořenem cíle".format(cil_dir))
    rodic = os.path.dirname(cil_dir) if je_trash else cil_dir
    # Rok (<cil>/2027) se založí sám, když ještě neexistuje (první import v lednu).
    rok_dir = os.path.join(WIP_ROOT, cil_dir[len(WIP_ROOT) + 1:].split("/")[0])
    for d in [rok_dir] + ([rodic, cil_dir] if je_trash else [cil_dir]):
        if dir_exists(os.path.dirname(d), os.path.basename(d)) is None:
            os.mkdir(d)
            if not os.path.isdir(d):
                raise SystemExit("CHYBA: složka {} se nezaložila".format(d))


def kopiruj(src, dest):
    """Kopie přes .part, SHA-256 karty proti cíli. Vrátí (ok, sha, chyba)."""
    if os.path.exists(dest):
        return False, None, "cíl už existuje"
    part = dest + ".part"
    h = hashlib.sha256()
    with open(src, "rb") as fi, open(part, "wb") as fo:
        for blk in iter(lambda: fi.read(8 * 1024 * 1024), b""):
            h.update(blk)
            fo.write(blk)
        fo.flush()
        os.fsync(fo.fileno())
    shutil.copystat(src, part)
    zdroj = h.hexdigest()
    if sha256(part) != zdroj:
        return False, None, "SHA-256 kopie nesedí (zůstal {}.part)".format(os.path.basename(dest))
    if os.path.exists(dest):
        return False, None, "cíl vznikl během kopie"
    os.replace(part, dest)
    return True, zdroj, ""


# ---------------------------------------------------------------- hlavní běh

def main():
    ap = argparse.ArgumentParser(description="Import paměťové karty na cílový disk.")
    ap.add_argument("--kopirovat", action="store_true", help="ostrá kopie (bez něj jen náhled)")
    ap.add_argument("--od", help="snímky před tímto dnem brát za zpracované (YYYY-MM-DD)")
    ap.add_argument("--den", action="append", default=[], help="jen tyto dny (opakovatelné)")
    ap.add_argument("--karta", action="append", default=[], help="jen tato karta (/Volumes/...)")
    ap.add_argument("--bez-kalendare", action="store_true",
                    help="kopírovat i když kalendář nejde přečíst (zakázky jen z karet a složek)")
    args = ap.parse_args()
    if args.od is not None:
        args.od = args.od.strip()
        if not args.od:
            args.od = None
        else:
            # přijme i „15.12.“ nebo „15. 12. 2026“, skript chce YYYY-MM-DD
            m = re.match(r"^(\d{1,2})\.\s*(\d{1,2})\.?\s*(\d{4})?$", args.od)
            if m:
                rok = int(m.group(3) or dt.date.today().year)
                args.od = dt.date(rok, int(m.group(2)), int(m.group(1))).isoformat()
            try:
                dt.date.fromisoformat(args.od)
            except ValueError:
                sys.exit("Datum „{}“ nerozumím. Napiš třeba 15.12. Nic jsem nekopíroval.".format(args.od))

    if args.kopirovat:
        vezmi_zamek_kopie()

    if not os.path.isdir(WIP_ROOT):
        sys.exit("CHYBA: cíl {} neexistuje. Je disk připojený? (konfigurace: {})".format(
            WIP_ROOT, CFG["_soubor"] or "výchozí, bez config.json"))
    karty = najdi_karty(args.karta)
    if not karty:
        sys.exit("CHYBA: žádná karta s DCIM v /Volumes. Je karta v čtečce?")

    print("Karty: {}".format(", ".join(karty)))
    print("Čtu čas pořízení ...", flush=True)
    soubory = []   # dict: src, jmeno, size, t, zdroj_casu, karta
    for k in karty:
        for p in soubory_na_karte(k):
            t, zc = cas_porizeni(p)
            soubory.append({"src": p, "jmeno": os.path.basename(p),
                            "size": os.path.getsize(p), "t": t, "zc": zc, "karta": k})
    if args.den:
        soubory = [s for s in soubory if s["t"].date().isoformat() in args.den]
    if not soubory:
        sys.exit("Na kartě nejsou žádné fotky ani videa{}.".format(
            " pro zadané dny" if args.den else ""))

    mtime = [s for s in soubory if s["zc"] == "mtime"]
    if mtime:
        print("⚠️  {} souborů nemá čas v metadatech, beru mtime (první: {})".format(
            len(mtime), mtime[0]["jmeno"]))

    od = min(s["t"] for s in soubory).date()
    do = max(s["t"] for s in soubory).date() + dt.timedelta(days=2)
    od_s, do_s = od.isoformat(), do.isoformat()

    udalosti = cist_kalendar(od_s, do_s)
    if udalosti is None:
        print("🔴 Kalendář nejde přečíst. Zakázky beru jen z karet zakázek a složek na disku.")
        if args.kopirovat and not args.bez_kalendare:
            sys.exit("Kopii bez kalendáře nepouštím (zakázka by mohla skončit v deníčku). "
                     "Oprav přístup ke kalendáři, nebo přidej --bez-kalendare.")
    zak = sestav_zakazky(od_s, do_s, udalosti)

    roky = sorted({s["t"].strftime("%Y") for s in soubory})
    print("Procházím {}/{} ...".format(WIP_ROOT, ", ".join(roky)), flush=True)
    jmena, velikosti = projdi_disk(roky)
    ev = nacti_evidenci()
    known = ev["soubory"]

    # rozhodnutí pro každý soubor
    exif_cache = {}
    plan = collections.OrderedDict()   # (den, cíl) -> dict
    hotovo_disk, nove_evidence = [], {}
    for s in sorted(soubory, key=lambda s: s["t"]):
        den = s["t"].date().isoformat()
        cile_z = prirad(s["t"], zak)
        if cile_z:
            cile = [(z.cil_trash(), z) for z in cile_z]
        else:
            cile = [(os.path.join(WIP_ROOT, den[:4], den), None)]
        k = klic(s["jmeno"], s["size"], s["t"])
        duvod = None
        if k in known:
            duvod = "evidence"
        elif args.od and den < args.od:
            duvod = "--od"
            nove_evidence[k] = {"zdroj": "od " + args.od, "kdy": dt.date.today().isoformat()}
        else:
            hit = jmena.get((nfc(s["jmeno"]).lower(), s["size"]))
            if hit is None and os.path.splitext(s["jmeno"])[1].lower() in FOTO_EXT:
                for p in velikosti.get(s["size"], []):
                    if p not in exif_cache:
                        exif_cache[p] = exif_datum(p)
                    if exif_cache[p] == s["t"]:
                        hit = p
                        break
            if hit and args.kopirovat and sha256(hit) != sha256(s["src"]):
                # Shoda jména a velikosti nestačí: při ostré kopii musí sedět i obsah.
                # Nesedí-li, bere se soubor jako nový (radši kopírovat víc).
                print("⚠️  {}: na disku je soubor se stejným jménem a velikostí, ale jiným "
                      "obsahem ({}), kopíruju z karty znovu.".format(s["jmeno"], hit), flush=True)
                hit = None
            if hit:
                duvod = "na disku"
                nove_evidence[k] = {"zdroj": "disk", "cil": hit, "overeno_sha256": bool(args.kopirovat),
                                    "kdy": dt.date.today().isoformat()}
        for cil, z in cile:
            row = plan.setdefault((den, cil), {"den": den, "cil": cil, "zak": z, "nove": [],
                                               "bytes": 0, "skip": collections.Counter()})
            if duvod:
                row["skip"][duvod] += 1
            else:
                row["nove"].append(s)
                row["bytes"] += s["size"]

    # ------------------------------------------------ výpis plánu
    print("\n{} · {} souborů z karty, {:.1f} GB".format(
        "KOPIE" if args.kopirovat else "NÁHLED (nic se nekopíruje, ostře --kopirovat)",
        len(soubory), sum(s["size"] for s in soubory) / 1e9))
    print("\nZakázky v rozsahu {} až {}:".format(od_s, (do - dt.timedelta(days=1)).isoformat()))
    pouzite = {id(r["zak"]) for r in plan.values() if r["zak"]}
    for z in sorted(zak, key=lambda z: (z.datum, z.start or dt.datetime.min)):
        cas = "{}-{}".format(z.start.strftime("%H:%M"), z.konec.strftime("%H:%M")) \
            if z.casovana else "celý den"
        stav = "složka je" if z.slozka else (
            "složka je jen v {}".format(os.path.relpath(z.v_mesicni, WIP_ROOT))
            if z.v_mesicni else "složka se založí")
        print("  {} {:11} {} [{}{}] {}; {}".format(
            z.datum, cas, z.nazev, z.zdroj, ", " + z.karta if z.karta else "", stav,
            "má snímky z karty" if id(z) in pouzite else "na kartě nic"))

    print("\n{:10}  {:58} {:>5} {:>7}  {}".format("den", "cíl", "nové", "GB", "přeskočeno"))
    celkem_nove, celkem_b, castecne = 0, 0, []
    for (den, cil), r in plan.items():
        skip = sum(r["skip"].values())
        skip_txt = ", ".join("{} {}".format(v, k) for k, v in r["skip"].items()) or "0"
        rel = os.path.relpath(cil, WIP_ROOT)
        if len(rel) > 58:
            rel = rel[:27] + "…" + rel[-30:]
        oznac = ""
        if r["nove"] and r["skip"].get("na disku"):
            oznac = "  ⚠️ část dne už je na disku"
            castecne.append(den)
        print("{:10}  {:58} {:>5} {:>7.2f}  {}{}".format(
            den, rel, len(r["nove"]), r["bytes"] / 1e9, skip_txt, oznac))
        celkem_nove += len(r["nove"])
        celkem_b += r["bytes"]
    print("{:10}  {:58} {:>5} {:>7.2f}".format("celkem", "", celkem_nove, celkem_b / 1e9))
    vynechano = collections.Counter()
    for r in plan.values():
        for d in ("--od",):
            vynechano[d] += r["skip"].get(d, 0)
    vynech_txt = ", ".join("{} {}".format(v, k) for k, v in vynechano.items() if v)
    if castecne:
        print("\n⚠️  Dny {}: část snímků už na disku je. Buď zbytek někdo "
              "smazal jako odpad (pak --od <první nezpracovaný den> nebo vynechat přes --den), "
              "nebo předchozí import nedoběhl (pak je kopie v pořádku).".format(
                  ", ".join(sorted(set(castecne)))))

    zak_s_fotkami = sorted({r["zak"].popis() for r in plan.values() if r["zak"] and r["nove"]})

    if not args.kopirovat:
        if celkem_nove:
            print("\nNáhled: zkopírovalo by se {} souborů ({:.1f} GB){}. Kartu ve foťáku zatím "
                  "NEmaž.".format(celkem_nove, celkem_b / 1e9,
                                  ", vynechal bych " + vynech_txt if vynech_txt else ""))
        else:
            print("\nNáhled: všechno z karty už na disku je, kopírovat není co.")
        return

    # ------------------------------------------------ ostrá kopie
    if not known and not args.od:
        sys.exit("\nPrvní import: evidence je prázdná, takže nevím, od kterého dne je karta nová. "
                 "Pusť to znovu s --od YYYY-MM-DD (první den, který ještě nemáš zpracovaný). "
                 "Nic jsem nekopíroval.")
    free = shutil.disk_usage(WIP_ROOT).free
    if free < celkem_b * 1.05:
        sys.exit("CHYBA: na disku je {:.1f} GB, potřebuju {:.1f} GB. Nic jsem nekopíroval.".format(
            free / 1e9, celkem_b / 1e9))

    known.update(nove_evidence)
    uloz_evidenci(ev)
    chyby, zkopirovano, n = [], 0, 0
    try:
        for (den, cil), r in plan.items():
            if not r["nove"]:
                continue
            zaloz_slozky(cil, r["zak"] is not None)
            for s in r["nove"]:
                cil_s = cil
                if os.path.splitext(s["jmeno"])[1].lower() in VIDEO_EXT:
                    cil_s = os.path.join(cil, "VIDEO")
                    if not os.path.isdir(cil_s):
                        os.mkdir(cil_s)
                dest = os.path.join(cil_s, s["jmeno"])
                k = klic(s["jmeno"], s["size"], s["t"])
                if os.path.exists(dest):
                    if os.path.getsize(dest) == s["size"] and sha256(dest) == sha256(s["src"]):
                        known.setdefault(k, {"zdroj": "disk", "cil": dest,
                                             "kdy": dt.date.today().isoformat()})
                        continue
                    chyby.append("{}: v cíli leží jiný soubor se stejným jménem, "
                                 "nekopíroval jsem ({})".format(s["jmeno"], cil))
                    continue
                ok, h, err = kopiruj(s["src"], dest)
                if not ok:
                    chyby.append("{}: {}".format(s["jmeno"], err))
                    continue
                zkopirovano += 1
                known[k] = {"zdroj": "kopie", "cil": dest, "sha256": h,
                            "kdy": dt.datetime.now().isoformat(timespec="seconds")}
                n += 1
                if n % 50 == 0:
                    uloz_evidenci(ev)
                    print("  ... {} zkopírováno".format(n), flush=True)
    finally:
        uloz_evidenci(ev)

    # zpětné čtení: každý soubor z karty (v rozsahu běhu) má záznam v evidenci
    chybi = [s for s in soubory if klic(s["jmeno"], s["size"], s["t"]) not in known]
    print("\nZkopírováno a ověřeno SHA-256: {} souborů.".format(zkopirovano))
    if zak_s_fotkami:
        print("Zakázky, které dostaly fotky:")
        for p in zak_s_fotkami:
            print("  · {}".format(p))
    for c in chyby:
        print("🔴 {}".format(c))
    if not chybi and not chyby and not args.den:
        print("\n{}, zkopírované a ověřené. Kartu smaž, až budeš mít i záložní kopii.{}".format(
            USPECH, " Vědomě jsem vynechal {} (starší než --od).".format(vynech_txt)
            if vynech_txt else ""))
    else:
        msg = "\nKartu zatím NEmaž: "
        if chybi:
            msg += "{} souborů z karty nemá ověřenou kopii (první: {}). ".format(
                len(chybi), chybi[0]["jmeno"])
        if chyby:
            msg += "{} souborů skončilo chybou, viz 🔴 výše. ".format(len(chyby))
        if args.den:
            msg += "Běh byl omezený na dny {}, zbytek karty jsem nekontroloval.".format(
                ", ".join(args.den))
        print(msg.strip())
        sys.exit(1)


def vezmi_zamek_kopie():
    """Výhradní zámek ostré kopie. Drží ho proces až do konce, i při pádu se uvolní."""
    global _ZAMEK_FD
    slozka = os.path.dirname(EVIDENCE) or "."
    os.makedirs(slozka, exist_ok=True)
    cesta = os.path.join(slozka, "kopie.lock")
    fd = open(cesta, "a+")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        fd.close()
        if e.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
            sys.exit("Kopie už běží, druhou nespouštím. Nic jsem nekopíroval.")
        raise
    fd.seek(0)
    fd.truncate()
    fd.write("{}\n".format(os.getpid()))
    fd.flush()
    _ZAMEK_FD = fd


if __name__ == "__main__":
    main()
