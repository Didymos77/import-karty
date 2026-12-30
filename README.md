# Import karty

**English** · [Česky](#česky)

A small macOS tool for photographers: it copies a camera memory card to your photo disk
and sorts the files into day folders, or into job folders when your calendar says a shoot
was happening at that time. Copy only: it never deletes, moves, renames or overwrites
anything, and never writes to the card. Every copied file is verified with SHA-256.

It has three parts:

| Part | What it is |
|---|---|
| `import-karty.py` | The importer itself (command line). All the logic and safety checks live here. |
| `app/` | A small SwiftUI Mac app wrapping the script: *Show plan*, *Copy*, *Eject card*, built-in help, optional auto-open when a card is inserted. |
| `lightroom-plugin/` | Optional Lightroom Classic plugin that adds the freshly copied files to your catalog in place. |

The user interface and messages are in Czech; this README and the config keys are documented in both languages.

## What goes where

With `"cil": "/Volumes/PHOTOS/Import"`:

- photos and videos from a shoot (calendar event, job folder or job note) go to
  `Import/<year>/<YYYY-MM-DD>_<event name>/<event name>_TRASH/` (culling happens later),
- everything else goes to a day folder `Import/<year>/<YYYY-MM-DD>/`,
- videos go into a `VIDEO` subfolder of the same day or job.

Files already imported are skipped (an evidence file, plus a scan of the destination by
name and size, or by size and EXIF time for renamed RAW files). On the very first run
you must say from which day the card is new (`--od YYYY-MM-DD`); the script does not guess.

## Requirements

- macOS 14 or newer
- Python 3.9+ (Homebrew `python3` or the Xcode Command Line Tools one)
- Xcode Command Line Tools (`xcode-select --install`) to build the app
- optional: `ffprobe` (ffmpeg) for video timestamps when the camera writes no XML sidecar
- optional: Google Calendar access (a virtualenv with `google-api-python-client` and
  `google-auth`, plus an OAuth `token.json`)
- optional: Adobe Lightroom Classic

## Install

```bash
git clone <this repository> import-karty
cd import-karty
mkdir -p ~/.config/import-karty
cp config.example.json ~/.config/import-karty/config.json   # then edit it
python3 import-karty.py                                     # dry run: shows the plan, copies nothing
app/build.sh                                                # builds /Applications/Import karty.app
```

Optional:

```bash
"/Applications/Import karty.app/Contents/Resources/auto-otevirani.sh" zapnout   # open the app when a card is inserted
lightroom-plugin/install.sh                                                      # Lightroom plugin, restart Lightroom
```

## Configuration

`~/.config/import-karty/config.json` (or the path in `$IMPORT_KARTY_CONFIG`). Without it the
defaults apply: destination `~/Pictures/Import karty`, no calendar, no Lightroom.

| Key | Meaning | Default |
|---|---|---|
| `cil` | destination root | `~/Pictures/Import karty` |
| `evidence` | JSON file remembering imported files | `~/Library/Application Support/Import karty/evidence.json` |
| `chranene_disky` | volume names that are never treated as a card and never ejected (the destination volume is always protected) | `["Macintosh HD", "Recovery"]` |
| `vynechat_slozky` | folders directly under `<cil>/<year>/` that are not scanned for duplicates | `[]` |
| `pred_zacatkem_min`, `po_konci_min` | job time window around a calendar event, minutes | `60`, `90` |
| `kalendar` | Google Calendar: `python` (venv interpreter), `token`, `zakazky` (calendar ids where every event is a job), `s_klicovym_slovem` (calendars where only events containing `klicove_slovo` count) | `null` (off) |
| `karty_zakazek` | folder with Markdown job notes (front matter `shoot_date`, `name`, `status`) | `null` (off) |
| `lightroom.fronta` | hand new files to the Lightroom plugin | `false` |
| `lightroom.katalog` | only this catalog receives files (empty = whichever is open) | `null` |
| `lightroom.cervena_slozka` | mark new folders red in the catalog (writes to the catalog SQLite while Lightroom is closed, after a backup; not an Adobe-supported method, enable consciously) | `false` |
| `lightroom.koren_v_katalogu` | the catalog root folder that contains `cil` | volume of `cil` |
| `lightroom.zalohy`, `lightroom.zalohy_nahradni` | where catalog backups go before the red label is written | next to the catalog, none |

If a calendar is configured but cannot be read, a real copy is refused (a job could end up in a
day folder); add `--bez-kalendare` to copy anyway.

## Safety

- copy only, `.part` file + SHA-256 compare before the final name appears,
- an existing file is never overwritten,
- two copies can never run at once (lock in the importer, also for a CLI copy),
- a copy that did not verify every file exits with a non-zero status,
- capture time comes from EXIF in TIFF RAW, JPEG, RAF, HEIC/HIF and CR3; file mtime is only the fallback,
- the app only runs the script; no network calls except the optional calendar read,
- no language model or telemetry.

## License

MIT, see `LICENSE`.

---

## Česky

Jednoduchý nástroj pro macOS: zkopíruje paměťovou kartu z foťáku na disk s fotkami a rozdělí
soubory do složek podle dne, nebo do složky zakázky, když kalendář říká, že v tu dobu bylo
focení. Jen kopíruje: nic nemaže, nepřesouvá, nepřejmenovává ani nepřepisuje a na kartu
nezapisuje. Každou kopii ověří SHA-256.

- `import-karty.py`: samotný import (příkazová řádka), veškerá logika a pojistky.
- `app/`: Mac aplikace (Ukaž plán, Kopírovat, Vysunout kartu, nápověda, volitelně otevření po zasunutí karty).
- `lightroom-plugin/`: volitelný plugin pro Lightroom Classic, který nové soubory přidá do katalogu na místě.

**Požadavky:** macOS 14+, Python 3.9+, Command Line Tools pro sestavení aplikace; volitelně
ffprobe, Google Calendar, Lightroom Classic.

**Instalace:** zkopíruj `config.example.json` do `~/.config/import-karty/config.json` a uprav
(hlavně `cil`), vyzkoušej `python3 import-karty.py` (jen náhled), pak `app/build.sh`.
Volitelně `auto-otevirani.sh zapnout` a `lightroom-plugin/install.sh`.

**Konfigurace:** viz tabulka výše. Bez konfigurace platí výchozí hodnoty: cíl
`~/Pictures/Import karty`, bez kalendáře, bez Lightroomu. Při prvním ostrém běhu je povinné
`--od` (od kterého dne je karta nová).
