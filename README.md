# Job Tracker

Track job applications, browse a Dutch company index, and generate
tailored cover letters with an AI provider — on Windows and on Android,
with the same data formats on both.

Job Tracker is a personal, local-first app. There is no account, no
server, and no telemetry: your applications, details, CV, and API key
stay on your own device, and the only network activity is the job
postings you ask it to fetch, the AI provider you configure, and a
Google search when you click a company card.

| | Windows desktop | Android phone |
|---|---|---|
| Form | Tkinter app (`job_tracker_app.exe`, or run from source) | Web app (PWA) in `android-app/www/`, plus a sideloadable APK |
| Tabs | Job Tracking · Companies · Cover Letter Creation | Jobs · Companies · Cover letter (same three) |
| Your data | `user_data/` folder next to the app | On-device browser/app storage (no folder) |
| Moving data | `job_tracker.csv` import/export | Same CSV format, plus an all-data JSON backup |

Android specifics (install, APK building, phone adaptations) live in
[`android-app/README.md`](android-app/README.md) — this file documents
what is shared. The Fluent light look (Segoe UI, `#F5F5F5` canvas,
accent `#0F6CBD`) is intentional on both platforms.

## Contents

- [Quick start](#quick-start)
- [The three tabs](#the-three-tabs)
- [Where your data lives](#where-your-data-lives)
- [Moving data between desktop and phone](#moving-data-between-desktop-and-phone)
- [Privacy and security](#privacy-and-security)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [For developers](#for-developers)

## Quick start

### Windows — executable (recommended)

1. Download `job_tracker_app.exe` (roughly 75 MB; exact size varies with
   dependency versions) from the
   [GitHub Releases page](https://github.com/MREnriza/jobsearchtoolthing/releases),
   or build it yourself (see [Build the executable](#build-the-executable)).
   The exe is never committed to git.
2. Put the exe in a folder you plan to keep and double-click it.
   **Keep it in the same place afterwards:** its `user_data` folder is
   resolved relative to the exe (see [Where your data lives](#where-your-data-lives)),
   so moving it later starts you with a fresh, empty data folder.
   Renaming the exe, or moving it into/out of a `release` subfolder of
   the same parent, does not change where its data lives.
3. Windows SmartScreen may warn about an unknown publisher (the exe is
   unsigned): click **More info → Run anyway**.

### Windows — run from source

1. Install **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/).
   `run_app.bat` uses the `py` launcher first, then `python`.
2. Double-click **`run_app.bat`**. The first run creates a local `.venv`,
   installs the two runtime dependencies (PyMuPDF + certifi — needs
   internet if anything is missing), and starts the app. Nothing is
   installed globally and no administrator rights are needed.

Source runs pick up `src/` and `assets/` edits immediately. The exe
bundles copies at build time — rebuild it after changing either.

### Android — phone

Either install the web app (serve `android-app/www/` over HTTPS, or
`localhost` for testing, then use Chrome's *Install app*) or sideload
the signed APK. See [`android-app/README.md`](android-app/README.md)
for full instructions, including a LAN preview mode for trying the UI
from your phone's browser. (Service-worker offline/install features
need HTTPS or localhost; the APK needs no server at all.)

## The three tabs

### Jobs — track applications

Record each application with **Job Role**, **Company**, and **Country**
(all required); status starts at `Applied` with the current
date/time. Company and Country suggest earlier entries as you type
(countries also come from a built-in list of 200, with aliases such as
`usa` → `United States`). Matching is case- and accent-insensitive and
typed values are normalised to your previous spelling, so
capitalisation never creates duplicates.

- **Desktop:** a sortable table (click a header; dates sort
  chronologically, newest first by default). Double-click a cell to
  edit it — leaving the cell saves, and double-clicking **Status**
  opens its drop-down immediately. Empty values and unparseable dates
  are rejected. Search-all plus per-column filters, `Ctrl+F` to jump
  to search, multi-select delete (button or Del/Backspace, with
  confirmation).
- **Android:** the same data as touch cards with an **Edit** button per
  card, search-all + status filter + sort select, and per-card delete
  with Undo.

Rows/cards are colour-coded by status — Applied (blue), Interviewing
(purple), Offer (amber), Accepted (green), Rejected (red), Withdrawn
(grey) — with fuzzy matching (`hired` counts as Accepted; `Pending`,
`Submitted`, `Sent`, `Screening` count as Applied). On desktop the
selected row is shown in bold rather than recoloured, so status
colours survive selection.

**Undo/redo:** every row change (add, cell/card edit, delete, import)
is one undoable activity — `Ctrl+Z` / `Ctrl+Y` on desktop, Undo/Redo
buttons on both. History holds the last 100 activities for the current
run only; sorting and filtering never create history. **Esc does not
cancel a desktop cell edit** (it only closes drop-downs) — use undo.

**Import CSV** (both platforms, identical rules): a header row is
required with Job Role and Company (aliases like Role/Employer/Stage
are recognised, in any order); comma, semicolon, tab, and pipe
delimiters are detected; UTF-8 (with/without BOM), UTF-16/32, and
Windows-1252 are handled. Blank status defaults to `Applied`, blank
date to the import moment, blank country is left for you to fill in,
and unrecognised dates are imported unchanged and reported so you can
fix them. *Add to existing* skips exact duplicates (same role,
company, and date); *Replace all* backs up the current list first
(a timestamped CSV on desktop, a download on Android).

Every change saves immediately and atomically on desktop (temp file +
replace, UTF-8-BOM encoding). If a save fails — typically because
`job_tracker.csv` is open in Excel — an error dialog appears instead
of a success message; the change survives in memory and saves with
the next successful change, so don't quit before one succeeds.

### Companies — Dutch company index

Browse the companies CSV: the shipped
`assets/NL_tech_foodtech_fintech_career_pages.csv`
(**3471 companies in 12 sectors**, including their city or cities) or
your own imported list. Companies
are grouped into collapsible sector accordions with a live count in
the status line. Each card shows the company name, its IND-sponsor
entity, its KVK number (`—` when blank) and, when the CSV has a City
column, the city or cities it is located in. **Clicking a card opens a
Google search for `"<company> NL careers"`** in a new browser tab — the
CSV holds no URLs.

Both platforms have live search across company name, sector, IND
entity, KVK and city. On desktop, **Filter by city** opens a searchable
multi-select list of every city found in the loaded CSV; companies with
several offices match when any of their cities is checked. Large result
sets show the matching sector headers with counts (expand one to browse)
so typing stays fast even with a multi-thousand-company list.

- **Import CSV** reads a companies CSV (same tolerant parser as the
  jobs import: header aliases, comma/semicolon/tab/pipe delimiters,
  UTF-8/16/32 and Windows-1252) and asks whether to **add** to the
  current list or **replace** it. *Add* skips companies already present
  (matched by name, ignoring case and accents); *Replace* backs up the
  current list first.
- **Reveal in Explorer** opens the folder containing the writable
  `user_data/companies.csv`. It is created from the shipped list on
  first use, so the button works in the exe too (whose bundled
  `assets/` lives in a temporary PyInstaller folder). On Android there
  is no explorer location for app data, so the same button slot is
  **Export CSV**, which saves the active list to Downloads for opening
  from the Files app.

Once `user_data/companies.csv` exists it shadows the bundled asset;
delete it on desktop to go back to the shipped list. To extend the
default list, edit the CSV (keep the header row) and reload/rebuild as
described under [Customising data](#customising-data).

- **Desktop:** cards build lazily on first expansion and reflow with
  the window; the tab re-reads the CSV only when it changes on disk,
  or when you click **Reload CSV**.
- **Android:** the same CSV is bundled with the app (searchable);
  imported lists are stored on-device and survive reloads. Refresh the
  bundled list by re-copying the asset and reinstalling/rebuilding.

### Cover letter — generate a tailored DOCX

Generation produces a real `.docx` from the shipped Word template
using your details, your CV, and a job posting, via your own
OpenAI-compatible API provider. The **Generate** button stays disabled
until all of these hold, and the status/checklist area names the first
problem:

1. **Your Details** are complete and valid (name, email, phone, and
   `City, Country` — the exact validation rules are enforced
   identically on both platforms and shown inline as you type).
2. **Exactly one CV** is available (desktop: one PDF in
   `user_data/userCV/`; Android: one imported PDF's extracted text, or
   pasted CV text).
3. A real **API key** is configured (desktop: `user_data/ai_settings.json`;
   Android: AI settings on the Cover letter tab).
4. A valid posting **URL and/or pasted description** is present. A
   filled-in URL must be valid even if text is also pasted — clear the
   URL to use the paste alone.

The optional **brief introduction** profile (current role, experience,
up to three strengths, employer context, up to three achievements —
every field may be blank) supplies the opening paragraph first;
anything blank is inferred from the CV. It is validated and saved the
same way on both platforms.

**How generation works:**

1. Read the CV text (capped at 12,000 characters; password-protected
   and scanned/image-only PDFs are rejected with an explanation).
2. Get the posting text. Workday URLs use Workday's public CXS JSON
   endpoint; other pages are fetched and stripped to text, with up to
   two employer-site links appended as context. Closed/expired
   postings are detected from the page text and reported *before* any
   AI call; if pasted text is also present, an unusable URL is ignored
   in favour of the paste. On Android, browsers often block these
   fetches (CORS) — pasting the posting text is the reliable path.
3. Call the AI with the shipped prompt (`assets/cover letter prompt.txt`),
   your CV, and the posting wrapped as untrusted data (delimiters
   inside your texts are neutralised so a posting cannot inject
   instructions). With `"model": "auto"`, the provider's text models
   are ranked and tried in order — at most five candidates — falling
   through on quota/not-found/5xx errors. The hard-coded fallback
   model applies **only to Groq endpoints**.
4. Fill the Word template (`assets/templatecoverletter.docx`): date,
   salutation (built locally, so it never doubles up), body, and your
   contact details (including the email hyperlink target).
5. Write `<receiver>_<role>_CoverLetter.docx` without overwriting an
   earlier letter (`_2`, `_3`, … suffixes instead). **Proofread before
   sending** — the apps remind you, and AI text can contain mistakes.

Generation runs in the background (desktop: worker thread reporting
via a queue; Android: async fetch). Leave the app open while it runs.
Desktop offers *Open file / Open folder*; Android offers Download and,
where supported, the share sheet.

**AI settings:** `provider` is informational only — the endpoint is
`base_url` (a trailing `/chat/completions` is normalised away). The
base URL must use HTTPS, except loopback hosts for local model
servers, so your key is never sent in cleartext to a remote endpoint.
A specific `model` name bypasses auto-selection entirely. Use
**Check API key** (🔄) on either platform to verify the key without
restarting or regenerating.

## Where your data lives

Everything personal stays on your device. There is no sync and no
account — desktop and phone data are independent until you move files
with the export/import features.

| Location | Desktop | Android |
|---|---|---|
| Runs from source / PWA | `<repo folder>\user_data` | Browser storage for the app's origin |
| Desktop exe in `release\` | Folder containing `release\` | — |
| Desktop exe copied elsewhere | Next to the exe | — |
| Android APK | — | App-private WebView storage (app id `app.jobtracker.android`) |

Delete the desktop `user_data` folder (or clear the browser/app
storage on Android) to wipe everything. Copy the folder / download the
backup to back up.

Desktop `user_data` contents:

| Path | What it is |
|---|---|
| `job_tracker.csv` | Your applications |
| `companies.csv` | Companies index after an import or edit (shadows the bundled list) |
| `companies_backup_*.csv` | Automatic backup made before replacing the companies list |
| `user_details.json` | Your Details + optional introduction profile |
| `ai_settings.json` | AI provider settings, including your API key |
| `userCV\*.pdf` | Your CV — exactly one PDF is used |
| `cover letters\*.docx` | Generated cover letters |

On successful desktop startup all three tabs are built eagerly, so
missing folders and default JSON files are created then, even if you
never open the Cover Letter tab. (Android equivalents are the
`jt.jobs.v1`, `jt.person.v1`, `jt.ai.v1`, and `jt.cv.v1` storage keys;
see `android-app/README.md`.)

> **Never commit `user_data/`, the exe, or the APK.** All are
> git-ignored; binaries are distributed as GitHub Release assets.

## Moving data between desktop and phone

- **Jobs:** use **Export CSV** on the phone to produce the identical
  `job_tracker.csv` format the desktop app reads, and **Import CSV**
  on either side to bring a file in (Add skips duplicates, Replace
  backs up first). This is the supported sync mechanism in both
  directions.
- **Companies:** the companies CSV uses the same format on both
  platforms. **Export CSV** on Android (or the file opened by
  **Reveal in Explorer** on desktop) can be imported on the other side
  with **Import CSV**, in Add or Replace mode.
- **Everything else (details, AI settings, CV text, jobs):** on
  Android, **Backup (all data)** downloads one JSON file and
  **Restore backup** reads it back on another install or phone. The
  backup contains your API key and CV text — treat it like a private
  file and store it somewhere safe.

## Privacy and security

- **Network activity is limited to:** job-posting pages you supply
  (plus best-effort employer links from those pages), your configured
  AI provider (receiving your CV text, posting text, details, and
  prompt), and Google searches for company cards you click. Nothing
  else leaves the device; there are no analytics or update checks.
- **API keys are stored in plaintext on-device** on both platforms
  (desktop JSON file; Android browser/app storage). Prefer the
  signed APK over the browser PWA for real keys on the phone, and
  never enter a real key into a PWA served over plain HTTP on your
  LAN — use HTTPS or `localhost` for anything beyond trying the UI.
  The APK mitigates key extraction with a non-debuggable release build
  and `allowBackup=false`; the desktop relies on your user-profile
  file permissions.
- **HTTP safety:** desktop job fetches refuse non-public IP literals
  and localhost targets (including via redirects), verify TLS against
  the certifi bundle, and cap responses at 2 MB. Only your own
  configured AI endpoint may use loopback. Android relies on the
  browser/WebView's CORS and mixed-content protections for posting
  fetches; pasted text avoids the issue entirely. (A DNS name that
  merely *resolves* to a private address is not re-checked — a
  documented residual on desktop.)
- **File safety:** desktop CSV and JSON writes are atomic (temp file +
  replace), and each generated DOCX goes to a fresh, collision-free
  filename so an existing letter is never overwritten; spreadsheet
  formula-leading cells are apostrophe-prefixed on write (both
  platforms), so a downloaded CSV is safe to open in Excel.
- **Signing:** the desktop exe is unsigned (expect the SmartScreen
  prompt). The Android APK is a personally signed release build —
  keep its keystore and password (stored *outside* this repo) backed
  up privately; updates only install over the existing app with the
  identical signing key. Details in `android-app/README.md`.

## Errors and troubleshooting

Most desktop failures pop up a modal dialog with a **Copy error**
button — use it when reporting a problem. Refresh-time failures
(companies CSV, AI config, CV folder) are shown inline in the relevant
tab instead. The checklist below is ordered by symptom.

- **"Could not open your data file" at startup (desktop):** your
  `job_tracker.csv` is non-empty but lacks the required headers (or has
  an unterminated quote). The file is left untouched — fix it or move
  it aside, then restart. A completely empty file just starts empty.
- **"Could not save" while the app is open (desktop):** the CSV is
  probably open in Excel. Close it; "not saved yet" flashes mean the
  last change is only in memory until a save succeeds.
- **My data disappeared (desktop):** `user_data` is relative to the
  exe's location — probably the exe moved (see
  [Where your data lives](#where-your-data-lives)).
- **Import flags blank countries / unrecognised dates:** fill in the
  country cells and fix the date cells (double-click on desktop, Edit
  on Android). Blank-country rows are also flagged on startup.
- **Posting URL fails:** the site may need login, block bots, or (on
  Android browsers) block CORS fetches. Open it in your browser and
  paste the description instead — that path always works. Closed or
  expired postings are reported as such before any AI call.
- **Generate stays disabled:** work through the checklist in
  [Cover letter](#cover-letter--generate-a-tailored-docx) — the status
  area names the first problem (details, CV, API key, or job input).
- **AI lookup/model errors:** check `base_url` and `api_key`, then
  click **Check API key**. For non-Groq providers there is no
  hard-coded fallback model — set a specific `model` or fix the
  endpoint.
- **CV problems:** exactly one CV may be present; password-protected
  and scanned/image-only PDFs are rejected (export a selectable-text
  copy). On desktop the CV folder is re-checked every 2 seconds.
- **Android build problems** (JDK 21, SDK, keystore, stale offline
  cache): see the Troubleshooting section of
  [`android-app/README.md`](android-app/README.md).

## For developers

### Project layout

```text
src/job_tracker_app/            Windows desktop app (Python/Tkinter)
  __main__.py                   Entry point: python -m job_tracker_app
  __init__.py                   Package overview
  main.py                       App shell: window, top nav, tab switching, ttk style
  app_core.py                   Non-GUI core shared by all tabs: paths, CSV/dates,
                                companies, details validation, posting/CV fetching,
                                AI calls + model ranking, DOCX filling, matching
  dialogs.py                    Shared modal error dialog (Copy error button)
  job_tracker_tab.py            Component 1: Job Tracking tab
  companies_tab.py              Component 2: Companies tab
  cover_letter_tab.py           Component 3: Cover Letter tab
android-app/                    Android app (PWA + Capacitor APK)
  www/                          The shipped web app (no build step)
    index.html                  Page structure: tabs, cards, dialogs
    app.js                      UI logic; all state in on-device storage
    core.js                     Port of app_core.py logic for the browser
    docx.js                     DOCX template filling (pure JS zip read/write)
    countries.js                GENERATED country data (tools/gen_countries.py)
    assets/                     Bundled companies.csv / prompt.txt / template.docx
    vendor/                     Vendored PDF.js (tools/vendor_pdfjs.mjs)
    sw.js, manifest.webmanifest Offline cache + install metadata
  android/                      Generated Capacitor project (cap sync output;
                                android/app/src/main/assets/public/ is generated —
                                never edit it directly, edit www/ instead)
  tests/                        Node tests: core.test.mjs, docx.test.mjs, security.test.mjs
  tools/                        gen_countries.py, gen_icons.py, vendor_pdfjs.mjs
  build-apk.ps1                 Build + sign the release APK
  serve.ps1                     LAN preview server for phone testing
tests/                          Desktop unit tests (test_app_core.py)
assets/                         Shipped read-only data: icons, company CSV, prompt, template
user_data/                      Local private data (git-ignored except .gitkeep)
release/                      Built exe (git-ignored, distributed via GitHub Releases)
build/                        PyInstaller intermediates (git-ignored)
run_app.bat                     Source launcher: venv + deps + run
requirements.txt                Runtime deps: PyMuPDF, certifi
requirements-build.txt          Runtime deps + PyInstaller
job_tracker_app.spec            PyInstaller spec (regenerated by the build command)
```

### Cross-platform parity rule

`www/core.js` and `www/docx.js` are ports of `app_core.py`. Any
behaviour change to shared logic (CSV rules, validation, ranking,
filenames, DOCX filling) must be made in **both** implementations and
covered by **both** test suites, and the shared assets in
`android-app/www/assets/` must be re-copied from `assets/` (see
[Customising data](#customising-data)). Platform-only adaptations are
UI-shaped (cards vs table, download/share vs open-file) — the
underlying rules stay identical.

### Tests

```powershell
py -m unittest discover -s tests -v   # desktop: 94 tests, non-GUI core, no network/display
cd android-app; npm test              # Android: 37 tests (core, DOCX, security)
```

The desktop suite covers dates, CSV read/write (delimiters, encodings,
quoting, formula guard), companies parsing/merging/writing, URL/Workday handling,
charset decoding, SSRF literal blocking, AI JSON/body normalisation,
model eligibility and the mocked chat call, details/intro validation,
filename helpers, HTML extraction, encrypted PDFs, and DOCX filling.
GUI behaviour is verified manually by running the app — if you drive
the tabs from a test script, patch the tab path constants to a temp
folder first so tests never touch real `user_data`. The Android suite
mirrors the core coverage and fills the real template end-to-end.

### Build the executable

```powershell
py -m pip install -r requirements-build.txt
pyinstaller --noconfirm --clean --onefile --windowed --icon=assets\job_tracker_icon.ico --name job_tracker_app --paths src --add-data "assets;assets" --distpath release --workpath build\pyinstaller --specpath . src\job_tracker_app\__main__.py
```

This produces `release/job_tracker_app.exe` and regenerates
`job_tracker_app.spec` (the command line above is the authoritative
recipe; the tracked spec alone does not encode the `release\` output
paths). Close any running instance first or Windows will not let the
build overwrite the exe. **Smoke-launch the result before shipping** —
ideally from a copy in a temp folder, so the test run creates its own
isolated `user_data` instead of touching your real data. Certifi's CA
bundle is picked up by PyInstaller's certifi hook.

### Build the Android APK

One command from `android-app\` (Node 20+, JDK 21, Android SDK 35
required; signs with the personal keystore outside the repo when
present): `.\build-apk.ps1`. For a guaranteed from-scratch rebuild,
run `gradlew clean assembleRelease` in `android\` (with the keystore
environment variables the script sets) and copy the output APK over
`JobTracker-android.apk`. Verify with `apksigner verify --print-certs`.
Full instructions: [`android-app/README.md`](android-app/README.md#build-the-apk).

### Customising data

- **Companies:** use **Import CSV** on either platform (add or replace),
  or edit `user_data/companies.csv` directly on desktop (**Reveal in
  Explorer** opens it). The shipped default stays in
  `assets/NL_tech_foodtech_fintech_career_pages.csv`; keep the header
  row (`Company`, `Sector`, `Entity in IND sponsor list`, `KVK` and
  optional `City` columns, common aliases recognised) and click
  **Reload CSV** on desktop, then re-copy it to
  `android-app/www/assets/companies.csv` for Android. A company with
  several offices can list them in one City cell separated by
  semicolons (`Nijverdal;Zwolle`). An
  imported list shadows the bundled one until the user copy is deleted
  (desktop) or app storage is cleared (Android).
- **Prompt / template:** edit `assets/cover letter prompt.txt` and
  `assets/templatecoverletter.docx`. Keep the template placeholders
  (`[Date in…`, `[Company/Hirer Name]`, `[Body here]`, plus the
  `[Your Name]` / `[your.email@example.com]` / `[Your Phone Number]` /
  `[City, Country]` letterhead markers in the body, not in a Word
  header part), and never hard-code personal details into the shipped
  template. Re-copy both into `android-app/www/assets/` afterwards.
- **Countries:** edit `COUNTRIES` / `_ALIAS_SOURCE` in `app_core.py`,
  then run `py android-app/tools/gen_countries.py`.
- Desktop exe users need a rebuild after any `src/` or `assets/`
  change; Android needs a `cap sync` + APK rebuild (or refreshed PWA
  assets served over HTTPS).

### Development notes

- **Desktop threading:** generation and CV-import validation run in
  daemon threads and report back through a `queue` polled with
  `after(100, …)` on the UI thread; never touch widgets from a worker.
- **Tab switching** (`main.show_tab`): re-clicking the active
  Companies/Cover Letter tab refreshes it. Showing those tabs binds
  global mouse-wheel scrolling (removed on hide/destroy); on the Cover
  Letter tab the pasted-text box scrolls itself first and chains to
  the tab at its limits. Job-tab shortcuts (`Ctrl+Z/Y/F`) are guarded
  by tab visibility and foreign modal grabs.
- **Style** mimics Microsoft Fluent (light): Segoe UI on `#F5F5F5`,
  white cards with hairline `#E0E0E0` strokes, accent `#0F6CBD`; ttk
  styles are set once in `main._setup_style` (clam is only the
  rendering engine). Job-table selection is bold text, not a
  recoloured row (`_sync_selection_tags`), so status tints survive
  selection. Android mirrors the same tokens in `www/styles.css`.
- **Undo/redo** is snapshot-based (`_push_history` before each row
  change; the last 100 activities). Cell edits commit on leaving the
  cell; rejected edits flag and abort undo/redo instead of undoing an
  older change.
- **Errors** from the core raise `RuntimeError` with user-facing
  messages (or `CsvFormatError` for bad application CSVs). Most tab
  errors surface via `dialogs.show_error` (Copy error); refresh-time
  failures are shown inline instead.
- **Path resolution** (`app_core.py`): from source, the project root is
  two levels above `app_core.py`. When frozen, `assets/` is read from
  PyInstaller's `_MEIPASS` bundle while `user_data/` is created
  relative to the exe.

### Cutting a release

Binaries are never committed (see `.gitignore`). To release: build and
smoke-launch the exe, build and verify the APK, commit code/docs and
push `main`, then create the GitHub release with the artifacts
attached, e.g.:

```powershell
gh release create vX.Y.Z release\job_tracker_app.exe android-app\JobTracker-android.apk --title "vX.Y.Z" --notes "Release notes here" --target main
```

Verify with `gh release view vX.Y.Z --json tagName,url,assets` that
the assets are uploaded.

## License

There is currently no `LICENSE` file, so default copyright applies —
ask the project owner before reusing or redistributing the code beyond
personal use.
