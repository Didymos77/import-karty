"""ik_config.py: shared configuration for Import karty (all Python parts read it).

Config file (JSON), first one found wins:
  1. $IMPORT_KARTY_CONFIG
  2. ~/.config/import-karty/config.json
Without a config file the defaults below apply. Template: config.example.json.

Every optional integration (Google Calendar, job notes, Lightroom, automatic import,
Lr / Lr deep buttons) is OFF by default (the manual, read-only card check button is on), so the importer works as a plain "copy card into
day folders" tool out of the box. Nothing here names a particular app, disk or person:
lists of apps to pause and disks to protect come only from the user's config file.
"""
import json
import os

KONFIG_CESTY = [
    os.environ.get("IMPORT_KARTY_CONFIG", ""),
    os.path.expanduser("~/.config/import-karty/config.json"),
]
APP_SUPPORT = os.path.expanduser("~/Library/Application Support/Import karty")

VYCHOZI = {
    # Kořen cíle. Pod ním <rok>/<YYYY-MM-DD>/ (deníček) a <rok>/<YYYY-MM-DD>_<zakázka>/.
    "cil": "~/Pictures/Import karty",
    # Evidence už importovaných souborů (jméno|velikost|čas pořízení).
    "evidence": APP_SUPPORT + "/evidence.json",
    # Svazky, které nejsou kartou nikdy (vedle svazku, na kterém leží cíl).
    "chranene_disky": ["Macintosh HD", "Recovery"],
    # Složky přímo v <cil>/<rok>/, které se při hledání „už importováno“ nečtou.
    "vynechat_slozky": [],
    # 2.0: zasunutá karta = kopie bez tlačítka, ověření, (volitelně) Lightroom, vysunutí.
    # false = po zasunutí karty jen plán (jako 1.x), kopii pouští člověk tlačítkem.
    "auto_import": False,
    # Časové okno zakázky z kalendáře v minutách.
    "pred_zacatkem_min": 60,
    "po_konci_min": 90,
    # Volitelné: Google Calendar (null = bez kalendáře, zakázky jen ze složek a karet).
    "kalendar": None,
    # Volitelné: složka s Markdown kartami zakázek (front matter shoot_date, name, status).
    "karty_zakazek": None,
    # 2.1: kontrola zdraví karty (tlačítko „Zkontrolovat kartu“, Cmd+T). Jen čte, spouští se
    # jen ručně. Vzorek úseků rozesetých po celé kartě, ne čtení celé karty.
    "kontrola_karty": {
        "tlacitko": True,        # false = tlačítko v aplikaci skryté
        "vzorku": 640,           # kolik míst přečíst
        "delka_kib": 512,        # délka jednoho místa (640 x 512 KiB = 320 MiB)
        "limit_cteni_s": 300,    # karta, která vzorek nepřečte za tuto dobu, se hlásí k vyřazení
        "max_karta_gb": 2200,    # větší zařízení se za kartu nepovažuje
    },
    # Volitelné: Lightroom Classic (fronta pro plugin, červená složka).
    "lightroom": {
        "fronta": False,
        "katalog": None,
        "cervena_slozka": False,
        "koren_v_katalogu": None,
        "zalohy": None,
        "zalohy_nahradni": None,
        # 2.0: tlačítka „Lr“ a „Lr deep“ nahoře v aplikaci (spustí Lightroom Classic).
        "tlacitka": False,
        # Bundle id aplikací, které se při „Lr“ (a při automatickém importu) slušně zavřou
        # (Quit, žádný kill) a po zavření Lightroomu se zase spustí. Výchozí: nic.
        "pozastavit": [],
        # Navíc k „pozastavit“ jen u tlačítka „Lr deep“. Výchozí: nic.
        "pozastavit_deep": [],
        # Které zavřené aplikace po zavření Lightroomu znovu spustit (skrytě).
        # None = všechny, které se zavřely; [] = žádnou.
        "obnovit": None,
    },
}


def _rozbal(v):
    return os.path.expanduser(v) if isinstance(v, str) else v


def nacti():
    cfg = json.loads(json.dumps(VYCHOZI))
    cfg["_soubor"] = None
    for p in KONFIG_CESTY:
        if p and os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                uziv = json.load(fh)
            for k, v in uziv.items():
                if k.startswith("_"):
                    continue
                if k in ("lightroom", "kontrola_karty") and isinstance(v, dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
            cfg["_soubor"] = p
            break
    cfg["cil"] = os.path.abspath(_rozbal(cfg["cil"])).rstrip("/")
    cfg["evidence"] = _rozbal(cfg["evidence"])
    cfg["karty_zakazek"] = _rozbal(cfg["karty_zakazek"])
    if cfg["kalendar"]:
        for k in ("python", "token"):
            cfg["kalendar"][k] = _rozbal(cfg["kalendar"].get(k))
    lr = cfg["lightroom"]
    for k in ("katalog", "koren_v_katalogu", "zalohy", "zalohy_nahradni"):
        lr[k] = _rozbal(lr.get(k))
    return cfg


def svazek_cile(cil):
    """/Volumes/<jméno> cíle, nebo None (cíl je na systémovém disku)."""
    casti = cil.split("/")
    if len(casti) >= 3 and casti[1] == "Volumes":
        return "/Volumes/" + casti[2]
    return None
