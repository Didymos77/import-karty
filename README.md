# Import karty

**English** · [Česky](#česky) · [Changelog](CHANGELOG.md)

A small macOS tool for photographers: it copies a camera memory card to your photo disk and
sorts the files into day folders, or into job folders when your calendar says a shoot was
happening at that time. Copy only: it never deletes, moves, renames or overwrites anything,
and never writes to the card. Every copied file is verified with SHA-256.

Optionally (2.0) it does everything by itself when you insert a card: copy, verify, eject,
add the photos to Lightroom Classic, check the count and ask whether to close Lightroom.

| Part | What it is |
|---|---|
| `import-karty.py` | The importer (command line). All copy logic and safety checks live here. |
| `app/` | A small SwiftUI Mac app around the scripts: *Show plan*, *Copy*, *Eject card*, optional *Lr* / *Lr deep* buttons, optional automatic import, built-in help. |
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
7. [Safety](#safety)
8. [Code signing (why it matters)](#code-signing)
9. [Known limitations](#known-limitations)
10. [Troubleshooting](#troubleshooting)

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
- the app only runs local scripts; no network calls except the optional calendar read; no
  language model, no telemetry;
- `build.sh` runs `app/auto-import.py --check` and refuses to build if any of the above is
  broken in the code, or if an optional feature defaults to on.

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

- `import-karty.py`: samotný import (příkazová řádka), veškerá logika a pojistky kopie.
- `app/`: Mac aplikace (Ukaž plán, Kopírovat, Vysunout kartu, volitelně Lr / Lr deep a automatický import, nápověda).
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

### Pojistky
- jen kopie, SHA-256, nic se nepřepíše, dvě kopie naráz nejdou;
- kartu vysune jen po stejných kontrolách jako tlačítko Vysunout; kartu bez nových fotek nevysouvá;
- **nezavře Lightroom, který nespustil import**; zavírá jen ten, který spustil, se stejným číslem procesu, po kliknutí *Zavřít Lightroom*, normálním Quit přes `lr-zavri` (s dialogem zálohy katalogu), bez Apple Events a bez kill;
- fotky přesunuté nebo smazané v Lightroomu mezi importem a zavřením nejsou chyba importu;
- katalog se čte jen po zavření Lightroomu a jen pro čtení;
- žádná síť kromě volitelného kalendáře, žádný jazykový model;
- `build.sh` spustí bránu `app/auto-import.py --check` a bez ní aplikaci nepostaví.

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
- Rozhraní aplikace je česky.

### Řešení problémů
Logy jsou v tabulce *Troubleshooting* výše, nejčastější:
- kopie: `~/Library/Logs/import-karty.log`;
- automatický import: `~/Library/Logs/import-karty-auto-import.log` a `~/Library/Application Support/Import karty/auto-import.txt`;
- „Lightroom se zatím nezavřel“: Lightroom čeká na dialog zálohy katalogu, potvrď ho, import se dokončí sám;
- „nešlo vysunout, disk je používán“: na kartě má něco otevřeného Finder nebo jiná aplikace;
- macOS se ptá po každém buildu: `app/vytvor-podpis.sh` a znovu `app/build.sh`.
