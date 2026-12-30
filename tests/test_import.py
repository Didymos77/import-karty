#!/usr/bin/env python3
"""Testy importeru: čas pořízení, zámek kopie, návratový kód. Bez karty a bez Macu."""
import datetime as dt
import fcntl
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "import-karty.py")


def tiff_s_casem(dto=b"2026:12:24 15:04:05\x00"):
    buf = bytearray()
    buf += b"II" + struct.pack("<H", 42) + struct.pack("<I", 8)
    buf += struct.pack("<H", 1)
    buf += struct.pack("<HHI I", 0x8769, 4, 1, 26)
    buf += struct.pack("<I", 0)
    buf += struct.pack("<H", 1)
    buf += struct.pack("<HHI I", 0x9003, 2, len(dto), 44)
    buf += struct.pack("<I", 0)
    buf += dto
    return bytes(buf)


def jpeg_s_casem():
    exif = b"Exif\x00\x00" + tiff_s_casem()
    app1 = b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif
    return b"\xff\xd8" + app1 + b"\xff\xd9"


def raf_s_casem():
    jpeg = jpeg_s_casem()
    head = bytearray(0x94)
    head[0:16] = b"FUJIFILMCCD-RAW "
    struct.pack_into(">II", head, 0x54, 0x94, len(jpeg))
    return bytes(head) + jpeg


def box(typ, payload):
    return struct.pack(">I", 8 + len(payload)) + typ + payload


def heic_s_casem():
    tiff = tiff_s_casem()
    exif_item = struct.pack(">I", 0) + tiff
    infe = box(b"infe", b"\x02\x00\x00\x00" + struct.pack(">HH", 1, 0) + b"Exif" + b"\x00")
    iinf = box(b"iinf", b"\x00\x00\x00\x00" + struct.pack(">H", 1) + infe)
    # iloc version 0, offset size 4, length size 4, base size 0
    # item id 1, dref 0, extent count 1, offset placeholder, length
    iloc_payload = bytearray(b"\x00\x00\x00\x00" + bytes([0x44, 0x00]) + struct.pack(">H", 1))
    iloc_payload += struct.pack(">H", 1)  # item id
    iloc_payload += struct.pack(">H", 0)  # dref
    iloc_payload += struct.pack(">H", 1)  # extents
    offset_pos = len(iloc_payload)
    iloc_payload += struct.pack(">II", 0, len(exif_item))
    iloc = box(b"iloc", bytes(iloc_payload))
    meta_body = b"\x00\x00\x00\x00" + iinf + iloc
    meta = box(b"meta", meta_body)
    ftyp = box(b"ftyp", b"heic" + struct.pack(">I", 0) + b"heic")
    # offset položky = konec ftyp+meta
    item_off = len(ftyp) + len(meta)
    iloc_payload[offset_pos:offset_pos + 4] = struct.pack(">I", item_off)
    iloc = box(b"iloc", bytes(iloc_payload))
    meta = box(b"meta", b"\x00\x00\x00\x00" + iinf + iloc)
    return ftyp + meta + exif_item


def cr3_s_casem():
    tiff = tiff_s_casem()
    cmt2 = box(b"CMT2", tiff)
    uuid = b"\x85\xc0\xb6\x87\x82\x0f\x11\xe0\x81\x11\xf4\xce\x46\x2b\x6a\x48"
    inner = box(b"uuid", uuid + cmt2)
    # uuid box size must include uuid bytes; box() already wraps payload
    moov = box(b"moov", inner)
    ftyp = box(b"ftyp", b"crx " + struct.pack(">I", 0) + b"crx isom")
    return ftyp + moov


def nacti_modul(cfg_path, volumes):
    env = os.environ.copy()
    env["IMPORT_KARTY_CONFIG"] = cfg_path
    env["IMPORT_KARTY_VOLUMES"] = volumes
    # modul se načítá v procesu testu jen jednou; časové funkce na configu nezávisí
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    if "import_karty" in sys.modules:
        return sys.modules["import_karty"]
    spec = importlib.util.spec_from_file_location("import_karty", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    # načtení čte config; připravíme ho předem v setUpClass přes env procesu
    spec.loader.exec_module(mod)
    return mod


class CasPorzeni(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cil = os.path.join(cls.tmp.name, "cil")
        os.makedirs(cls.cil)
        cls.volumes = os.path.join(cls.tmp.name, "Volumes")
        os.makedirs(cls.volumes)
        cls.cfg = os.path.join(cls.tmp.name, "config.json")
        with open(cls.cfg, "w", encoding="utf-8") as fh:
            json.dump({
                "cil": cls.cil,
                "evidence": os.path.join(cls.tmp.name, "evidence.json"),
                "chranene_disky": [],
            }, fh)
        os.environ["IMPORT_KARTY_CONFIG"] = cls.cfg
        os.environ["IMPORT_KARTY_VOLUMES"] = cls.volumes
        cls.ik = nacti_modul(cls.cfg, cls.volumes)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _soubor(self, name, data):
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def test_tiff_jpeg_raf_heic_cr3(self):
        ocek = dt.datetime(2026, 12, 24, 15, 4, 5)
        self.assertEqual(self.ik.exif_datum(self._soubor("a.arw", tiff_s_casem())), ocek)
        self.assertEqual(self.ik.exif_datum(self._soubor("a.jpg", jpeg_s_casem())), ocek)
        self.assertEqual(self.ik.exif_datum(self._soubor("a.raf", raf_s_casem())), ocek)
        self.assertEqual(self.ik.exif_datum(self._soubor("a.heic", heic_s_casem())), ocek)
        self.assertEqual(self.ik.exif_datum(self._soubor("a.cr3", cr3_s_casem())), ocek)

    def test_jpeg_bez_exifu_neni_cas(self):
        path = self._soubor("prazdny.jpg", b"\xff\xd8\xff\xd9")
        self.assertIsNone(self.ik.exif_datum(path))
        _, zdroj = self.ik.cas_porizeni(path)
        self.assertEqual(zdroj, "mtime")


class KopieCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cil = os.path.join(self.tmp.name, "cil")
        os.makedirs(self.cil)
        self.volumes = os.path.join(self.tmp.name, "Volumes")
        card = os.path.join(self.volumes, "CARD", "DCIM", "100TEST")
        os.makedirs(card)
        self.jpeg = os.path.join(card, "IMG_0001.JPG")
        with open(self.jpeg, "wb") as fh:
            fh.write(jpeg_s_casem())
        self.evidence = os.path.join(self.tmp.name, "support", "evidence.json")
        self.cfg = os.path.join(self.tmp.name, "config.json")
        with open(self.cfg, "w", encoding="utf-8") as fh:
            json.dump({
                "cil": self.cil,
                "evidence": self.evidence,
                "chranene_disky": [],
            }, fh)
        self.env = os.environ.copy()
        self.env["IMPORT_KARTY_CONFIG"] = self.cfg
        self.env["IMPORT_KARTY_VOLUMES"] = self.volumes

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            env=self.env, capture_output=True, text=True)

    def test_nahled_cte_exif_jpeg(self):
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2026-12-24", r.stdout)
        self.assertNotIn("nemá čas v metadatech", r.stdout)

    def test_kopie_a_zamceni(self):
        r = self.run_cli("--kopirovat", "--od", "2026-01-01")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        dest = os.path.join(self.cil, "2026", "2026-12-24", "IMG_0001.JPG")
        self.assertTrue(os.path.isfile(dest))
        self.assertIn("Všechno z karty je na cílovém disku", r.stdout)

        lock = os.path.join(os.path.dirname(self.evidence), "kopie.lock")
        fd = open(lock, "a+")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            r2 = self.run_cli("--kopirovat", "--od", "2026-01-01")
            self.assertNotEqual(r2.returncode, 0)
            self.assertIn("Kopie už běží", r2.stdout + r2.stderr)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            fd.close()

    def test_kolize_jmena_vrati_chybu(self):
        dest_dir = os.path.join(self.cil, "2026", "2026-12-24")
        os.makedirs(dest_dir)
        with open(os.path.join(dest_dir, "IMG_0001.JPG"), "wb") as fh:
            fh.write(b"jiny obsah nez na karte")
        r = self.run_cli("--kopirovat", "--od", "2026-01-01")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("NEmaž", r.stdout)


if __name__ == "__main__":
    unittest.main()
