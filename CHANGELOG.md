# Changelog

All dates are release dates of this public repository. Every new feature is **off by default**;
a 1.4.0 config keeps working unchanged.

## 2.1.0 (2027-01-01)

- **Card health check** (*Zkontrolovat kartu*, Cmd+T, new `app/kontrola-karty.py`): reads a
  sample of places (default 640 × 512 KiB) spread over the whole card, also in empty space,
  straight from the raw device, read-only. Green = all readable, red = unreadable places or
  extremely slow reading (retire the card), orange = did not run. Map of the card, previous result
  of the same card, history in `~/Library/Application Support/Import karty/kontrola-karty.jsonl`.
- The raw device is opened by the system tool `authopen` (administrator password in the macOS
  dialog) and handed over as a read-only descriptor; nothing runs as root, nothing is installed.
  Missing macOS permissions (*Removable Volumes*, fallback *Full Disk Access*) give an orange
  sentence and an *Otevřít Nastavení* button for the exact pane. The manual describes honestly
  what the password grants.
- Configurable under `kontrola_karty` (`tlacitko`, `vzorku`, `delka_kib`, `limit_cteni_s`,
  `max_karta_gb`). The button is on by default because it is manual and read-only.
- Which device may be checked: the same rules as ejecting (destination volume and
  `chranene_disky` never, no internal disk, no disk image, not on their physical disk).
- Never at the same time as a copy or plan: the buttons are greyed out and `spust-kopii.sh`
  refuses to start a copy while the check runs. It never starts by itself; the automatic import
  keeps a card with nothing new inserted so you can check it.
- Build gates: `kontrola-karty.py --check` (the reading part has no write flag, no write call, no
  TRIM/sync ioctl, authopen only read-only) and `auto-import.py --check` extended (a card with
  nothing new is not ejected, only the app starts the check, the copy refuses to run during a
  check, protected disks come from the config).

## 2.0.2 (2027-01-01)

From the first real card with 2.0.1.

- **The choice window comes to the front** when the count matches, once per run, also over a
  full-screen Lightroom on another Space (`moveToActiveSpace` + `fullScreenAuxiliary`).
- **"Zavřít Lightroom" stays available after "Prohlížet fotky"** (`nabidka=zavrit` in
  `auto-import.txt`), with the same guards: only the Lightroom the import started, same PID.
  "Prohlížet fotky" brings Lightroom to the front (activation only, no Apple Event).
- **Eject after the automatic import:** the *Vysunout kartu* button is greyed out while the
  automation works; a card that is already gone reports "už je vysunutá, můžeš ji vytáhnout"
  (already ejected) instead of an error; the window says so in green.
- **Lightroom starts in the background** (`open -g`) during the automatic import, so a starting
  Lightroom no longer receives keystrokes typed in another window.
- **Moved or deleted photos are not an import error.** If you sort the new photos in Lightroom
  before quitting it, the catalog check counts moved and deleted files separately; an error is
  only a file that is on disk but not in the catalog. A folder emptied in Lightroom gets state
  `slozka_zmizela` and no red label.
- **Stable local signing identity** (`app/vytvor-podpis.sh`, used by `build.sh`, ad hoc fallback
  with a warning), so macOS stops asking for *Removable Volumes* after every rebuild.
- Build gate extended: the choice must stay after *Prohlížet*, moved/deleted files must not count
  as missing.

## 2.0.1 (2027-01-01)

- **Lightroom is closed without Apple Events:** new helper `lr-zavri` (Swift,
  `NSRunningApplication.terminate()` = normal Quit with Lightroom's catalog backup dialog; checks
  the bundle id and the PID; never kills). No "Automation" permission needed.
- **Choice after import:** *Zavřít Lightroom* or *Prohlížet fotky*. Nothing is closed without an answer.
- **Catalog in WAL mode:** the independent count check runs only after Lightroom has quit, with
  `mode=ro` (never `immutable=1`, which ignores the WAL and saw 0 of 4 files in a test).
- Build gate: no Apple Event quit, `lr-zavri` only `terminate()`, quitting only in one place and
  only after the PID check, no `immutable` reads, no catalog read while Lightroom runs.

## 2.0.0 (2027-01-01)

- **Automatic import** (`"auto_import": true`): an inserted card is copied without a button
  (`spust-kopii.sh --auto`, SHA-256 of every file), then `app/auto-import.py` ejects the card,
  optionally starts Lightroom Classic, waits for the plugin, **verifies the count** (added + already
  there = queued = copied), optionally sets the red label and ends with one sentence and a
  notification. Without `lightroom.fronta`: copy, verify, eject.
- Guards: never closes a Lightroom it did not start; a card with nothing new is not ejected; the
  card is ejected only after the same checks as the *Eject* button.
- **Buttons Lr / Lr deep** (`"lightroom.tlacitka": true`, `app/lr-spust.py`): start Lightroom
  Classic and, until it quits, quit the apps from `lightroom.pozastavit` / `lightroom.pozastavit_deep`
  with a normal Quit (helper `zavri-aplikace`); after Lightroom quits, start them again hidden
  (`lightroom.obnovit`). Empty lists by default, no app hard-coded.
- **Plugin 2.0.2:** `.vysledek` carries numbers (`celkem`, `pridano`, `uz_bylo`, `chybi`, `chyby`),
  so the count is checked by machine, not by parsing a sentence. Reinstall the plugin.
- **Build gate** `app/auto-import.py --check` in `build.sh`: nothing deleted, eject only after the
  guards, no hard-coded app ids, every optional feature off by default.
- Sandbox hook `IMPORT_KARTY_VOLUMES` also in `import-karty.py` (test with a disk image outside `/Volumes`).

Versions 1.5 and 1.6 (a read-only card health check) exist only in the private build and are not
part of this repository.

## 1.4.0 (2026-12-30)

First public version: copy with SHA-256 into day and job folders, optional Google Calendar and
job notes, Mac app (*Ukaž plán*, *Kopírovat*, *Vysunout kartu*, auto-open on card insert),
optional Lightroom plugin queue and red folder label, all configuration in
`~/.config/import-karty/config.json`.
