# Import karty

**English** · [Česky](#česky) · [Changelog](CHANGELOG.md)

A small macOS tool for photographers: it copies a camera memory card to your photo disk and
sorts the files into day folders, or into job folders when your calendar says a shoot was
happening at that time. Copy only: it never deletes, moves, renames or overwrites anything,
and never writes to the card. Every copied file is verified with SHA-256.

Optionally (2.0) it does everything by itself when you insert a card: copy, verify, eject,
add the photos to Lightroom Classic, check the count and ask whether to close Lightroom.

New in 2.1: **card health check** (*Zkontrolovat kartu*, Cmd+T). It reads a sample of places
spread over the whole card, including empty space, and tells you early that a card is starting
to fail, before you shoot a job on it. Read-only, started only by you.

| Part | What it is |
|---|---|
| `import-karty.py` | The importer (command line). All copy logic and safety checks live here. |
| `app/` | A small SwiftUI Mac app around the scripts: *Show plan*, *Copy*, *Eject card*, *Check card*, optional *Lr* / *Lr deep* buttons, optional automatic import, built-in help. |
| `lightroom-plugin/` | Optional Lightroom Classic plugin that adds freshly copied files to your catalog in place. |

The user interface and messages are in Czech; this manual and all config keys are documented
in both languages.

**Why the app is called "Import karty" and not "Lightroom":** the private build this comes
from is named after Lightroom, because its owner starts Lightroom from it. For anyone else
that name would clash with Adobe's app (Dock, Spotlight, the macOS permission list, the
trademark), and the app works without Lightroom too. "Import karty" ("card import") says
what it does.

## Contents

1. [Requirements](#requirements)
2. [Install](#install)
3. [Configuration](#configuration)
4. [Manual mode](#manual-mode)
5. [Automatic import: what happens after you insert a card](#automatic-import)
6. [Buttons Lr / Lr deep](#buttons-lr--lr-deep)
7. [Card health check](#card-health-check)
8. [Safety](#safety)
9. [Code signing (why it matters)](#code-signing)
10. [Known limitations](#known-limitations)
11. [Troubleshooting](#troubleshooting)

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
git clone https://github.com/Didymos77/import-karty.git
cd import-karty
mkdir -p ~/.config/import-karty
cp config.example.json ~/.config/import-karty/config.json   # then edit it (at least "cil")
python3 import-karty.py                                     # dry run: shows the plan, copies nothing
app/vytvor-podpis.sh                                        # once: local signing identity (recommended)
app/build.sh                                                # builds /Applications/Import karty.app
```

Optional:

```bash
"/Applications/Import karty.app/Contents/Resources/auto-otevirani.sh" zapnout   # react to card insert
lightroom-plugin/install.sh                                                      # Lightroom plugin, then restart Lightroom
```

`build.sh` refuses to build when its safety gate fails (`auto-import.py --check`, see
[Safety](#safety)). A previous build is moved to `~/Library/Caches/import-karty-app/`, never deleted.

**Updating from 1.4.0:** `git pull`, `app/build.sh`, `lightroom-plugin/install.sh` and restart
Lightroom (plugin 2.0.2 reports numbers the automatic import needs). Your config keeps working;
every new key is off by default.

## Configuration

`~/.config/import-karty/config.json` (or the path in `$IMPORT_KARTY_CONFIG`). Without it the
defaults apply: destination `~/Pictures/Import karty`, no calendar, no Lightroom, no automatic
import, no buttons. Template: `config.example.json` (its app ids are placeholders).
After changing the config, quit and reopen the app.

| Key | Meaning | Default |
|---|---|---|
| `cil` | destination root | `~/Pictures/Import karty` |
| `evidence` | JSON file remembering imported files | `~/Library/Application Support/Import karty/evidence.json` |
| `chranene_disky` | volume names that are never treated as a card and never ejected (the destination volume is always protected) | `["Macintosh HD", "Recovery"]` |
| `vynechat_slozky` | folders directly under `<cil>/<year>/` that are not scanned for duplicates | `[]` |
| `pred_zacatkem_min`, `po_konci_min` | job time window around a calendar event, minutes | `60`, `90` |
| `auto_import` | **2.0.** `true`: an inserted card is copied, verified and ejected without a click (and added to Lightroom when `lightroom.fronta` is on). `false`: an inserted card only opens the app with the plan. Needs `auto-otevirani.sh zapnout` once. | `false` |
| `kalendar` | Google Calendar: `python` (venv interpreter), `token`, `zakazky` (calendar ids where every event is a job), `s_klicovym_slovem` (calendars where only events containing `klicove_slovo` count) | `null` (off) |
| `karty_zakazek` | folder with Markdown job notes (front matter `shoot_date`, `name`, `status`) | `null` (off) |
| `lightroom.fronta` | hand new files to the Lightroom plugin | `false` |
| `lightroom.katalog` | only this catalog receives files; the automatic import opens Lightroom with it and checks it independently after Lightroom quits (empty = whichever catalog is open, no independent check) | `null` |
| `lightroom.cervena_slozka` | mark new folders red in the catalog (writes to the catalog SQLite while Lightroom is closed, after a backup; not an Adobe-supported method, enable consciously) | `false` |
| `lightroom.koren_v_katalogu` | the catalog root folder that contains `cil` | volume of `cil` |
| `lightroom.zalohy`, `lightroom.zalohy_nahradni` | where catalog backups go before the red label is written | next to the catalog, none |
| `lightroom.tlacitka` | **2.0.** show the *Lr* and *Lr deep* buttons | `false` |
| `lightroom.pozastavit` | **2.0.** bundle ids of apps to quit (normal Quit) while Lightroom runs, for *Lr*, *Lr deep* and the automatic import | `[]` |
| `lightroom.pozastavit_deep` | **2.0.** extra bundle ids quit only by *Lr deep* | `[]` |
| `lightroom.obnovit` | **2.0.** which of the quit apps to start again (hidden) after Lightroom quits; `null` = all of them, `[]` = none | `null` |
| `kontrola_karty.tlacitko` | **2.1.** show the *Zkontrolovat kartu* (check card) button | `true` |
| `kontrola_karty.vzorku` | **2.1.** how many places to read per check | `640` |
| `kontrola_karty.delka_kib` | **2.1.** size of one place, KiB (640 × 512 KiB = 320 MiB per check) | `512` |
| `kontrola_karty.limit_cteni_s` | **2.1.** a card that cannot read the whole sample within this many seconds is reported as failing | `300` |
| `kontrola_karty.max_karta_gb` | **2.1.** a larger device is never treated as a card | `2200` |

Find an app's bundle id with `osascript -e 'id of app "AppName"'`.

If a calendar is configured but cannot be read, a real copy is refused (a job could end up in a
day folder); add `--bez-kalendare` to copy anyway.

## Manual mode

This is the default (`"auto_import": false`).

1. Insert the card. With auto-open on, the app opens by itself and shows the plan; otherwise
   open it and click *Ukaž plán* (Show plan). The plan copies nothing.
2. Click *Kopírovat* (Copy). The copy runs detached: you can close the window.
3. One sentence at the bottom: green "Všechno z karty je na cílovém disku" (everything from the
   card is on the destination disk), or red with what is missing.
4. After a successful copy the app asks *Vysunout kartu?* (eject the card?).

On the very first run enter the *od dne* field (from which day the card is new, e.g. `15.12.`);
the script does not guess.

## Automatic import

Switch on: `"auto_import": true` in the config, `auto-otevirani.sh zapnout` once, and the
checkbox *Po zasunutí karty všechno samo* in the app. Make the first copy manually (it needs
the *od dne* field); after that every inserted card goes like this:

1. A launchd agent notices a new volume with a `DCIM` folder (never the destination volume, a
   protected disk, a fixed internal disk or a network volume) and opens the app.
2. The app starts the copy by itself, no button. Every file is compared with the card (SHA-256).
3. Copy failed: red sentence, the card stays inserted, nothing else happens.
4. Nothing new on the card: green "nic nového" (nothing new), the card stays inserted (you
   inserted a known card for a reason; eject it with the button), Lightroom is not started.
5. Otherwise the card is ejected right away: the photos are verified on the destination disk.
6. Without `lightroom.fronta` the import ends here: "Hotovo: N zkopírováno a ověřeno proti kartě,
   karta vysunuta" (done: copied, verified, card ejected).
7. With Lightroom: if Lightroom Classic is not running, it is started **in the background**
   (with `lightroom.katalog` when set), so it does not steal your keystrokes; if it is running,
   that one is used. Apps from `lightroom.pozastavit` are quit (see below).
8. The plugin adds the files to the catalog in place (no copying) and reports numbers. The app
   checks: added + already in catalog = queued = copied.
9. If the import started Lightroom, the window comes to the front (also over a full-screen
   Lightroom) and asks: **Zavřít Lightroom** (close Lightroom) or **Prohlížet fotky** (browse
   the photos). Without an answer nothing is closed. *Prohlížet fotky* brings Lightroom forward
   and keeps *Zavřít Lightroom* in the window for later.
10. After Lightroom has quit (by the button or by you): optional red folder label, and an
    independent catalog check (only with `lightroom.katalog`): every copied file that is still
    where it was copied must be in the catalog.
11. One final sentence: green "Hotovo …", or red "Nesedí: …" (something does not match), plus a
    macOS notification.

## Buttons Lr / Lr deep

With `"lightroom.tlacitka": true` two buttons appear at the top:

- **Lr** starts Lightroom Classic and, until it quits, quits the apps in `lightroom.pozastavit`.
- **Lr deep** does the same plus `lightroom.pozastavit_deep`. Clicking it while Lightroom already
  runs as *Lr* quits the extra apps once.
- After Lightroom quits, a small watcher starts the quit apps again, hidden (`open -g -j`):
  all of them, or only those in `lightroom.obnovit`.
- With empty lists both buttons only start Lightroom (*Lr deep* is greyed out).

Apps are quit with a normal Quit (`NSRunningApplication.terminate`, the helper
`zavri-aplikace`): an app may ask to save, and an app that refuses keeps running. Nothing is
force-quit. Lightroom itself, this app, Finder, Dock and core macOS processes are never quit.
No app is hard-coded; the build gate fails if a bundle id other than Lightroom's appears in the code.

## Card health check

**What it is for.** The copy verifies every copied file with SHA-256, but it says nothing
about the rest of the card. A card that is starting to fail often shows it first as unreadable
places in areas that hold no photos yet. *Zkontrolovat kartu* (Cmd+T) reads such places on
purpose, so you can retire the card before it loses a job.

**How to use it.**
1. Insert the card. With the automatic import on, a card that holds nothing new stays inserted
   exactly for this; a card with new photos is ejected after the copy, so insert it again.
2. Click *Zkontrolovat kartu*. macOS shows its own dialog from `authopen` asking for an
   administrator password (or Touch ID). See [Permissions and password](#permissions-and-password).
3. With 640 places of 512 KiB (320 MiB) a healthy card in a USB 3 reader usually finishes
   within a minute.
4. Result, one sentence at the bottom:
   - green: *všech 640 míst čitelných, karta je v pořádku* (all places readable);
   - red: *N z 640 míst nejde přečíst. Kartu vyřaď* (N places unreadable, retire the card), or the
     card read extremely slowly (the whole sample not read within `limit_cteni_s`);
   - orange: the check did not run (no card, password dialog cancelled, a copy or plan is running,
     card removed during the check, missing macOS permission). With a missing permission the
     window shows *Otevřít Nastavení*, which opens exactly the right pane.
5. Above the sentence a map of the card from start to end: `■` readable, `✗` unreadable, `·`
   not read (time limit). The previous result of the same card is shown too.

**How it works.** The card is split into as many equal bands as there are places; in each band
one random, sector-aligned place is read, so every check hits different places. It reads the raw
device `/dev/rdiskN` read-only with the cache off (`F_NOCACHE`), checks sector size and capacity
before reading and that the device is still the same afterwards. History (results and offsets of
errors only, never card data) goes to `~/Library/Application Support/Import karty/kontrola-karty.jsonl`.

**What it is not.** It is a sample, not a full surface scan: green means "no error in this
sample", not a guarantee. It does not test writing, does not detect counterfeit cards with a
faked capacity (that needs writing the card full, which this tool never does), does not read the
card's internal wear counters (SD cards do not expose them to macOS) and does not repair anything.

**Which device is read.** The same rules as ejecting: a volume in `/Volumes` with `DCIM`, a whole
disk marked removable, physical (not an APFS container, not a disk image), not the destination
volume and not a volume from `chranene_disky`, not on the same physical disk as either of them,
at most `max_karta_gb`. The reading part checks this again right before opening the device. The
check never runs at the same time as a copy or a plan, and a copy does not start while the check
runs (`spust-kopii.sh` refuses). It never starts by itself.

### Permissions and password

Be aware of what you grant here:

- `/dev/rdiskN` belongs to `root:operator` with mode `640`, so a normal user cannot open it. The
  check asks the system tool `/usr/libexec/authopen` to open it. authopen shows the macOS
  authorization dialog (right `sys.openfile.readonly./dev/rdiskN`, administrator required by the
  default macOS rule `sys.openfile.`). **The password goes to macOS, not to this app or script.**
- authopen is called only as `authopen -stdoutpipe /dev/rdiskN`, without `-w`, `-a`, `-c` or
  `-o`, so it opens the device read-only and hands the open file descriptor to the script. The
  script verifies that the descriptor really is read-only and closes it otherwise. Nothing runs
  as root, nothing is installed, no helper tool or privileged daemon remains.
- While the check runs, the script can read **the whole raw card**, including deleted files. It
  only measures whether reads succeed; the data is discarded and not stored anywhere.
- How long the authorization lasts is decided by macOS. On the authors' Mac the rule
  `sys.openfile.` is `shared: false` with `timeout: 300`: the authorization is not shared with
  other processes, so expect a password prompt for every check (not verified on every macOS version). Check your own Mac with `security authorizationdb read sys.openfile.`.
- Why not `sudo` or "administrator privileges" via AppleScript: macOS protects removable media
  even from root (privacy permission *Removable Volumes*, the responsible app is Import karty).
  A process running as root cannot get the user's consent and gets `EPERM` even after the
  password. authopen asks for the app's consent as your user instead.
- Permissions: the app needs *Privacy & Security > Files and Folders > Import karty > Removable
  Volumes*. The check lists the card first, so macOS shows its normal *Allow* dialog. If it still
  refuses to open the device (exit code 4), it asks for *Full Disk Access* for Import karty; that
  is a fallback and normally not needed. Full Disk Access is a broad permission; grant it only if
  you need the check and remove it when you do not.
- Guard: `build.sh` runs `app/kontrola-karty.py --check` and refuses to build if the reading part
  contains a write flag (`O_WRONLY`, `O_RDWR`, `O_CREAT`), a write call, a TRIM/sync ioctl or an
  authopen call other than read-only.

Exit codes of `kontrola-karty.py zkontroluj` (also usable from Terminal): `0` healthy, `1` retire
the card, `2` did not run, `3` missing *Removable Volumes* consent, `4` macOS still refuses to open
the device (Full Disk Access).

## Safety

- copy only, `.part` file + SHA-256 compare before the final name appears; an existing file is
  never overwritten; two copies can never run at once (lock);
- the card is ejected only if it passes the same checks as the *Eject* button (volume with
  `DCIM`, not the destination, not a protected or internal disk, not on the destination's
  physical disk); a card with nothing new is not ejected;
- **never closes a Lightroom it did not start.** A Lightroom that was running before the card
  was inserted (or that you started during the copy) is left alone; the check waits until you quit it;
- only the Lightroom the import started, with the same process id, and only after you click
  *Zavřít Lightroom*; through the helper `lr-zavri` (normal Quit, Lightroom shows its own catalog
  backup dialog). No Apple Events (so no "Automation" permission), no kill;
- photos you move or delete in Lightroom between import and quitting are your work, not an
  import error; an error is only a file that is on the disk but not in the catalog;
- the catalog is read only after Lightroom has quit, read-only (`mode=ro`; the catalog runs in
  WAL mode and `immutable=1` would miss fresh writes);
- the card check only reads the card (see [Card health check](#card-health-check)) and only starts
  when you click it; a card with nothing new is not ejected so you can check it;
- the app only runs local scripts; no network calls except the optional calendar read; no
  language model, no telemetry;
- `build.sh` runs `app/auto-import.py --check` and `app/kontrola-karty.py --check` and refuses to
  build if any of the above is broken in the code, or if an optional feature defaults to on.

## Code signing

macOS remembers permissions (here: access to *Removable Volumes*, i.e. the card) per code
signature. An ad hoc signature (`codesign -s -`) changes with every build, so macOS asks again
after every rebuild, often in the middle of a copy.

`app/vytvor-podpis.sh` creates, once, a self-signed identity "Import karty local signing" in
your login keychain, usable only for code signing and only by `/usr/bin/codesign`. `build.sh`
uses it when it exists (check: `codesign -d -r- "/Applications/Import karty.app"` shows
`certificate leaf`). macOS then asks once more after the first signed build, and no more.
Without the identity `build.sh` falls back to ad hoc and prints a warning. The identity is not an
Apple Developer ID and means nothing outside your Mac; delete it any time in Keychain Access.
Another name: set `IMPORT_KARTY_PODPIS` for both scripts.

## Known limitations

- **A second card inserted while the first one is still copying is not copied by itself yet.**
  When the first copy is done, eject the second card and insert it again. (Two cards inserted
  within about 5 seconds of each other are copied together in one run.)
- **macOS "Removable Volumes" dialog:** after the first build (and after every build with an ad
  hoc signature) macOS asks for access to removable volumes, sometimes during the copy. Allow it.
  With the signing identity it asks only once.
- **Sound or beeps in Lightroom after the import:** that is Lightroom. *Preferences > General >
  Completion Sounds > When finished importing photos play* set to *No Sound*. If Lightroom opens its own import dialog when a card
  is inserted, switch off *Show import dialog when a memory card is detected* in the same tab.
- *Prohlížet fotky* leaves Lightroom open but does not select the imported folder in it.
- The first copy ever must be manual (the *od dne* field); the automatic import refuses it.
- The independent catalog check and the red label need `lightroom.katalog`.
- Lightroom started from the Adobe icon does not pause any apps; only the buttons and the
  automatic import do.
- The card check asks for an administrator password, normally for every check (macOS rule, see
  above), and needs an administrator account; a standard user cannot run it without an admin's password.
- The card check is a sample, not a full read, and tests no writing (no counterfeit detection).
- The card check reads the raw device of a card in an external or built-in reader; a camera
  connected by USB cable (no mounted volume with `DCIM`) cannot be checked.
- The user interface is in Czech.

## Troubleshooting

| Symptom | Look at |
|---|---|
| Copy failed or did not start | `~/Library/Logs/import-karty.log` (one block per run) |
| The app did (not) open after inserting a card | `~/Library/Logs/import-karty-auto.log`; `auto-otevirani.sh stav` |
| Automatic import stopped, wrong sentence | `~/Library/Logs/import-karty-auto-import.log`, state `~/Library/Application Support/Import karty/auto-import.txt` |
| Lightroom did not get the files | `~/Library/Application Support/Import karty/lr-fronta/plugin.log`; is the plugin installed and Lightroom restarted? Is `lightroom.katalog` the open catalog? |
| Red label, job notes | `~/Library/Logs/import-karty-po-kopii.log` |
| Lr / Lr deep, paused apps | `~/Library/Logs/import-karty-lr.log`, state `~/Library/Application Support/Import karty/lr-pauza.json` |
| "Lightroom se zatím nezavřel" | Lightroom waits for its catalog backup dialog; confirm it, the import finishes by itself |
| "nešlo vysunout, disk je používán" | Finder or another app has something open on the card; close it and use *Vysunout kartu* |
| macOS asks for permission after every build | create the signing identity (`app/vytvor-podpis.sh`) and rebuild |
| The automatic import copies nothing on the first card | expected: the first copy needs *od dne*, do it manually |
| Card check: orange with *Otevřít Nastavení* | click it, switch on the permission the sentence names for Import karty, check again |
| Card check: "heslo nebylo zadáno" | the authopen dialog was cancelled or timed out (10 min); nothing was read |
| Card check: "nekontroluji, …" | the volume is the destination, protected, internal or a disk image; see the reason in the line |
| Card check history | `~/Library/Application Support/Import karty/kontrola-karty.jsonl` |

## License

MIT, see `LICENSE`.

---

## Česky

Jednoduchý nástroj pro macOS: zkopíruje paměťovou kartu z foťáku na disk s fotkami a rozdělí
soubory do složek podle dne, nebo do složky zakázky, když kalendář říká, že v tu dobu bylo
focení. Jen kopíruje: nic nemaže, nepřesouvá, nepřejmenovává ani nepřepisuje a na kartu
nezapisuje. Každou kopii ověří SHA-256.

Volitelně (2.0) udělá po zasunutí karty všechno samo: kopii, ověření, vysunutí, přidání do
Lightroomu Classic, kontrolu počtu a otázku, jestli Lightroom zavřít.

Nové ve 2.1: **kontrola zdraví karty** (*Zkontrolovat kartu*, Cmd+T). Přečte vzorek míst po celé
kartě, i v prázdném místě, a včas řekne, že karta začíná odcházet, dřív než na ni nafotíš
zakázku. Jen čte a spouští se jen tlačítkem.

- `import-karty.py`: samotný import (příkazová řádka), veškerá logika a pojistky kopie.
- `app/`: Mac aplikace (Ukaž plán, Kopírovat, Vysunout kartu, Zkontrolovat kartu, volitelně Lr / Lr deep a automatický import, nápověda).
- `lightroom-plugin/`: volitelný plugin pro Lightroom Classic, který nové soubory přidá do katalogu na místě.

**Proč se aplikace jmenuje „Import karty“, a ne „Lightroom“:** soukromá verze, ze které tohle
vzniklo, se jmenuje podle Lightroomu, protože z ní její majitel Lightroom spouští. Pro kohokoli
jiného by se název pletl s aplikací Adobe (Dock, Spotlight, seznam souhlasů macOS, ochranná
známka) a aplikace funguje i bez Lightroomu. „Import karty“ říká, co dělá.

### Požadavky
macOS 14+, Python 3.9+, Command Line Tools pro sestavení aplikace; volitelně ffprobe, Google
Calendar, Lightroom Classic.

### Instalace
1. `cp config.example.json ~/.config/import-karty/config.json` a uprav (hlavně `cil`).
2. `python3 import-karty.py`: jen náhled, nic nekopíruje.
3. Jednou `app/vytvor-podpis.sh` (stálý lokální podpis, doporučeno), pak `app/build.sh`.
4. Volitelně `auto-otevirani.sh zapnout` (reakce na zasunutí karty) a `lightroom-plugin/install.sh` (pak restart Lightroomu).

Přechod z 1.4.0: `git pull`, `app/build.sh`, `lightroom-plugin/install.sh`, restart Lightroomu.
Konfigurace funguje dál, každý nový klíč je výchozí vypnutý.

### Konfigurace
Všechny klíče jsou v tabulce v anglické části. Nové ve 2.0:
- `auto_import` (výchozí `false`): `true` = zasunutá karta se zkopíruje, ověří a vysune bez kliknutí (a přidá do Lightroomu, když je zapnutá `lightroom.fronta`); `false` = zasunutá karta jen otevře aplikaci s plánem.
- `lightroom.tlacitka` (výchozí `false`): tlačítka Lr a Lr deep.
- `lightroom.pozastavit`, `lightroom.pozastavit_deep` (výchozí prázdné): bundle id aplikací, které se při Lr (a automatickém importu), resp. navíc při Lr deep, slušně zavřou.
- `lightroom.obnovit` (výchozí `null` = všechny): které zavřené aplikace se po zavření Lightroomu spustí znovu.
- `lightroom.katalog`: automatický import s ním Lightroom otevře a po zavření ho nezávisle zkontroluje.

Nové ve 2.1 (klíč `kontrola_karty`): `tlacitko` (výchozí `true`, `false` tlačítko skryje),
`vzorku` (640 míst), `delka_kib` (512 KiB na místo), `limit_cteni_s` (300 s, pomalejší karta
se hlásí k vyřazení), `max_karta_gb` (2200, větší zařízení není karta).

Po změně konfigurace aplikaci zavři a otevři.

### Ruční režim (výchozí)
Zasuň kartu, *Ukaž plán* (nic nekopíruje), *Kopírovat* (běží na pozadí, okno můžeš zavřít),
na konci jedna věta zeleně nebo červeně, pak dotaz *Vysunout kartu?*. Poprvé vyplň *od dne*.

### Automatický import krok za krokem
Zapnutí: `"auto_import": true`, jednou `auto-otevirani.sh zapnout`, v aplikaci zaškrtnuté
*Po zasunutí karty všechno samo*. První kopii udělej ručně (potřebuje *od dne*).
1. Agent launchd pozná nový svazek se složkou `DCIM` (nikdy cílový, chráněný, vnitřní ani síťový disk) a otevře aplikaci.
2. Aplikace sama kopíruje, bez tlačítka; každý soubor porovná s kartou (SHA-256).
3. Kopie nesedí: červená věta, karta zůstane zasunutá, dál nic.
4. Na kartě nic nového: zelená věta, karta zůstane zasunutá, Lightroom se nespouští.
5. Jinak se karta hned vysune.
6. Bez `lightroom.fronta` import tady končí („Hotovo: … zkopírováno a ověřeno proti kartě, karta vysunuta“).
7. S Lightroomem: když neběží, spustí se na pozadí (s `lightroom.katalog`), ať nebere klávesnici; když běží, použije se. Aplikace z `lightroom.pozastavit` se zavřou.
8. Plugin přidá soubory do katalogu na místě a nahlásí čísla; aplikace ověří přidané = zkopírované.
9. Když Lightroom spustil import, okno vyskočí dopředu (i nad Lightroom na celé obrazovce) s volbou **Zavřít Lightroom** / **Prohlížet fotky**. Bez odpovědi se nic nezavírá. Po *Prohlížet fotky* zůstane v okně *Zavřít Lightroom* na později.
10. Po zavření Lightroomu: volitelně červená složka a nezávislá kontrola katalogu.
11. Jedna věta: zeleně „Hotovo …“, nebo červeně „Nesedí: …“ a oznámení.

### Tlačítka Lr / Lr deep
*Lr* spustí Lightroom Classic a do jeho zavření slušně zavře aplikace z `lightroom.pozastavit`,
*Lr deep* navíc `lightroom.pozastavit_deep`. Po zavření Lightroomu se spustí znovu skrytě (všechny,
nebo jen z `lightroom.obnovit`). Zavírá se normálním Quit (pomocník `zavri-aplikace`), nic
násilně; aplikace, která odmítne, běží dál. Lightroom, tahle aplikace, Finder ani Dock se nezavřou
nikdy. Žádná aplikace není v kódu natvrdo (hlídá to brána v `build.sh`).

### Kontrola zdraví karty
**K čemu.** Kopie ověří SHA-256 každý zkopírovaný soubor, o zbytku karty ale nic neřekne.
Karta, která začíná odcházet, to často ukáže nejdřív nečitelnými místy tam, kde ještě nejsou
fotky. *Zkontrolovat kartu* (Cmd+T) čte právě taková místa, abys kartu vyřadil dřív, než přijdeš
o zakázku.

**Postup.**
1. Zasuň kartu. S automatickým importem zůstane karta bez nového obsahu zasunutá právě kvůli
   kontrole; kartu s novými fotkami automat po kopii vysune, zasuň ji znovu.
2. Klikni na *Zkontrolovat kartu*. macOS ukáže svůj dialog `authopen` s heslem správce (nebo
   Touch ID), viz [Práva a heslo](#práva-a-heslo).
3. 640 míst po 512 KiB (320 MiB) zdravá karta ve čtečce USB 3 obvykle přečte do minuty.
4. Výsledek jednou větou: zeleně „karta je v pořádku“; červeně „N z 640 míst nejde přečíst.
   Kartu vyřaď“ nebo karta čte extrémně pomalu; oranžově kontrola neproběhla (žádná karta,
   zrušený dialog, běží kopie nebo plán, karta vytažená během kontroly, chybí souhlas macOS;
   u souhlasu tlačítko *Otevřít Nastavení* na přesný panel).
5. Nad větou mapa karty od začátku po konec: `■` čitelné, `✗` nečitelné, `·` nepřečteno
   (limit času), a minulý výsledek téže karty.

**Jak funguje.** Karta se rozdělí na tolik stejných pásem, kolik je míst; v každém se přečte
jedno náhodné místo zarovnané na sektor, takže každá kontrola trefí jiná místa. Čte surové
zařízení `/dev/rdiskN` jen pro čtení a bez mezipaměti, před čtením ověří sektor a kapacitu, po
něm, že zařízení je pořád totéž. Historie (jen výsledky a offsety chyb, žádná data z karty):
`~/Library/Application Support/Import karty/kontrola-karty.jsonl`.

**Co to není.** Je to vzorek, ne čtení celé karty: zelená znamená „ve vzorku žádná chyba“, ne
záruku. Netestuje zápis, nepozná padělanou kartu s falešnou kapacitou (na to by se musela celá
zapsat, a to tenhle nástroj nedělá nikdy), nečte vnitřní počítadla opotřebení (SD karty je macOS
neukazují) a nic neopravuje.

**Co se čte.** Stejná pravidla jako vysouvání: svazek v `/Volumes` se složkou `DCIM`, celý
vyměnitelný disk, fyzický (ne APFS kontejner, ne obraz disku), ne svazek cíle ani z
`chranene_disky`, ne na stejném fyzickém disku jako ony, nejvýš `max_karta_gb`. Čtecí část to
těsně před otevřením ověří znovu. Kontrola neběží souběžně s kopií ani s plánem a kopie se
během kontroly nespustí (`spust-kopii.sh` odmítne). Sama se nespouští nikdy.

### Práva a heslo
Co tu povoluješ:
- `/dev/rdiskN` patří `root:operator` s právy `640`, běžný uživatel ho neotevře. Kontrola proto
  požádá systémový nástroj `/usr/libexec/authopen`. Ten ukáže autorizační dialog macOS (právo
  `sys.openfile.readonly./dev/rdiskN`, výchozí pravidlo macOS `sys.openfile.` chce správce).
  **Heslo dostane macOS, ne tahle aplikace ani skript.**
- authopen se volá jen jako `authopen -stdoutpipe /dev/rdiskN`, bez `-w`, `-a`, `-c` a `-o`, takže
  zařízení otevře jen pro čtení a předá skriptu otevřený deskriptor. Skript ověří, že je opravdu
  jen pro čtení, jinak ho zavře. Nic neběží jako root, nic se neinstaluje, žádný pomocník ani
  démon s vyššími právy nezůstává.
- Během kontroly skript smí číst **celou surovou kartu**, i smazané soubory. Měří jen, jestli
  čtení projde; data zahodí a nikam je neukládá.
- Jak dlouho povolení platí, rozhoduje macOS. Na Macu autorů má pravidlo `sys.openfile.`
  `shared: false` a `timeout: 300`: povolení se s jinými procesy nesdílí, počítej
  s heslem u každé kontroly (neověřeno na všech verzích macOS). Na svém Macu to
  ověříš příkazem `security authorizationdb read sys.openfile.`.
- Proč ne `sudo` ani „práva správce“ přes AppleScript: macOS chrání vyměnitelná média i před
  rootem (souhlas *Vyměnitelné svazky*, odpovědná aplikace je Import karty). Proces běžící jako
  root se uživatelského souhlasu nedoptá a dostane `EPERM` i po zadání hesla. authopen se ptá na
  souhlas aplikace pod tvým uživatelem.
- Souhlasy: aplikace potřebuje *Soukromí a zabezpečení > Soubory a složky > Import karty >
  Vyměnitelné svazky*. Kontrola nejdřív kartu vypíše, takže macOS ukáže běžný dialog *Povolit*.
  Když otevření zařízení pořád odmítá (kód 4), chce *Plný přístup k disku* pro Import karty; to je
  jen záloha, běžně není potřeba. Plný přístup k disku je široké právo: dej ho jen kvůli kontrole
  a zase ho odeber, když ji nepotřebuješ.
- Brána: `build.sh` pouští `app/kontrola-karty.py --check` a aplikaci nepostaví, když čtecí část
  obsahuje zápisový příznak, zápis, TRIM nebo synchronizační ioctl, nebo authopen jinak než jen
  pro čtení.

Kódy `kontrola-karty.py zkontroluj` (jde pustit i z Terminálu): `0` v pořádku, `1` kartu vyřaď,
`2` neproběhla, `3` chybí souhlas *Vyměnitelné svazky*, `4` macOS pořád odmítá (Plný přístup k disku).

### Pojistky
- jen kopie, SHA-256, nic se nepřepíše, dvě kopie naráz nejdou;
- kartu vysune jen po stejných kontrolách jako tlačítko Vysunout; kartu bez nových fotek nevysouvá;
- **nezavře Lightroom, který nespustil import**; zavírá jen ten, který spustil, se stejným číslem procesu, po kliknutí *Zavřít Lightroom*, normálním Quit přes `lr-zavri` (s dialogem zálohy katalogu), bez Apple Events a bez kill;
- fotky přesunuté nebo smazané v Lightroomu mezi importem a zavřením nejsou chyba importu;
- katalog se čte jen po zavření Lightroomu a jen pro čtení;
- kontrola karty kartu jen čte a spouští se jen tlačítkem; kartu bez nového obsahu automat nevysouvá, aby šla zkontrolovat;
- žádná síť kromě volitelného kalendáře, žádný jazykový model;
- `build.sh` spustí brány `app/auto-import.py --check` a `app/kontrola-karty.py --check` a bez nich aplikaci nepostaví.

### Podpis aplikace
Ad hoc podpis se mění s každým buildem a macOS se pak po každém novém buildu znovu ptá na přístup
ke kartě. `app/vytvor-podpis.sh` jednou založí lokální identitu „Import karty local signing“
(jen pro podpis kódu, jen pro `/usr/bin/codesign`, v login klíčence); `build.sh` ji použije a macOS
se zeptá už jen jednou. Bez ní `build.sh` podepíše ad hoc a varuje. Identita nic neznamená mimo
tvůj Mac, smazat ji jde kdykoli v aplikaci Klíčenka.

### Známá omezení
- **Druhá karta zasunutá během kopie první se zatím sama nezkopíruje.** Po doběhnutí ji vysuň a zasuň znovu. (Dvě karty zasunuté do zhruba 5 s od sebe se zkopírují spolu.)
- **Dialog macOS „Vyměnitelné svazky“:** po prvním buildu (a po každém buildu s ad hoc podpisem) se macOS zeptá na přístup k vyměnitelným svazkům, někdy uprostřed kopie. Povol. S podpisovou identitou jen jednou.
- **Zvuk nebo pípání Lightroomu po importu:** to je Lightroom. V *Předvolbách > Obecné* nastav zvuk po dokončení importu fotografií na *Žádný zvuk* (anglicky *Completion Sounds*); když Lightroom po zasunutí karty otevírá svůj dialog importu, vypni ve stejné záložce *Zobrazit dialog importu po rozpoznání paměťové karty*.
- *Prohlížet fotky* nechá Lightroom otevřený, importovanou složku v něm ale sám nevybere.
- První kopie vůbec musí být ruční (*od dne*).
- Nezávislá kontrola katalogu a červená složka potřebují `lightroom.katalog`.
- Lightroom spuštěný ikonou Adobe žádné aplikace nepozastaví.
- Kontrola karty chce heslo správce, běžně u každé kontroly (pravidlo macOS, viz výš), a účet správce; běžný uživatel ji bez hesla správce nepustí.
- Kontrola karty je vzorek, ne čtení celé karty, a netestuje zápis (padělek nepozná).
- Kontrola čte kartu ve čtečce (vnější nebo vestavěné); foťák připojený kabelem bez svazku s `DCIM` zkontrolovat nejde.
- Rozhraní aplikace je česky.

### Řešení problémů
Logy jsou v tabulce *Troubleshooting* výše, nejčastější:
- kopie: `~/Library/Logs/import-karty.log`;
- automatický import: `~/Library/Logs/import-karty-auto-import.log` a `~/Library/Application Support/Import karty/auto-import.txt`;
- „Lightroom se zatím nezavřel“: Lightroom čeká na dialog zálohy katalogu, potvrď ho, import se dokončí sám;
- „nešlo vysunout, disk je používán“: na kartě má něco otevřeného Finder nebo jiná aplikace;
- macOS se ptá po každém buildu: `app/vytvor-podpis.sh` a znovu `app/build.sh`;
- kontrola karty oranžově s *Otevřít Nastavení*: klikni, zapni u Import karty přepínač, který věta jmenuje, a kontrolu pusť znovu;
- „heslo nebylo zadáno“: dialog authopen byl zrušen nebo vypršel (10 min), nic se nečetlo;
- „nekontroluji, …“: svazek je cíl, chráněný, vnitřní disk nebo obraz disku, důvod je na řádku.
