# Job Tracker

A Windows desktop app for tracking job applications, browsing a Dutch
company index, and generating tailored cover letters with an
OpenAI-compatible AI provider. It is a Python/Tkinter app styled after
Microsoft's Fluent design system, with a light theme and Segoe UI
throughout. All personal data stays on your PC in a local `user_data`
folder; the only network activity is fetching job postings you supply,
calling your configured AI provider for cover letters, and opening a
Google search when you click a company card.

The three tabs are **Job Tracking**, **Companies**, and **Cover Letter
Creation**. The latest release is **v1.1.4**.

## Contents

- [Running the app](#running-the-app)
- [Where your data lives](#where-your-data-lives)
- [Job Tracking](#job-tracking)
- [Companies](#companies)
- [Cover Letter Creation](#cover-letter-creation)
- [Errors and troubleshooting](#errors-and-troubleshooting)
- [For developers](#for-developers)

## Running the app

### Option A — the executable (recommended)

1. Download `job_tracker_app.exe` from the
   [latest GitHub release](https://github.com/MREnriza/jobsearchtoolthing/releases),
   or build it yourself (see [Build the executable](#build-the-executable)).
   The exe is not committed to git — it is a ~75 MB single file.
2. Put the exe in a folder you plan to keep and double-click it.
   **Keep it in the same place afterwards:** `user_data` is created
   relative to the exe (see below), so moving it to a different folder
   later starts you with a fresh, empty data folder. (Merely renaming
   the exe, or moving it into/out of a `release` subfolder of the same
   parent, does not change where its data lives.)
3. Windows SmartScreen may warn about an unknown publisher (the exe is
   unsigned): click **More info → Run anyway**.

### Option B — run from source (no build)

1. Install **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/)
   (`run_app.bat` tries the `py` launcher first, then `python`).
2. Get the code (download the repo ZIP or `git clone <repo-url>`) and
   double-click **`run_app.bat`**. The first run creates a `.venv`
   folder; every run then checks/installs the runtime dependencies
   (PyMuPDF + certifi; needs internet if anything is missing) and
   starts the app.

Source runs pick up code and `assets/` edits immediately. The exe
bundles copies at build time, so rebuild it after changing either.

## Where your data lives

Everything personal is in a `user_data` folder created on first run.
Delete that folder to wipe your data; copy it to back up.

| Location | `user_data` folder |
|---|---|
| Run from source | `<repo folder>\user_data` |
| Exe inside a `release\` folder | the folder containing `release\` (the repo folder, for a repo build) |
| Exe copied anywhere else | next to the exe |

Files inside `user_data`:

| Path | What it is |
|---|---|
| `job_tracker.csv` | Your applications (created with headers only on first run) |
| `user_details.json` | Your Details contact fields and optional introduction profile |
| `ai_settings.json` | AI provider settings, including your API key |
| `userCV\*.pdf` | Your CV — exactly one PDF is used |
| `cover letters\*.docx` | Generated cover letters |

On a successful startup all three tabs are built eagerly, so missing
folders and default JSON files (`ai_settings.json`,
`user_details.json`) are created then, even if you never open the
Cover Letter tab. (If the Job Tracking data file itself fails to load,
startup stops with an error dialog before the Cover Letter tab is
built.)

> **Never commit `user_data/` or the exe.** Both are git-ignored; the
> exe is distributed as a GitHub Release asset instead.

## Job Tracking

Record applications, then search, sort, edit, import, and undo your way
around the table. Every change saves immediately and atomically (temp
file + replace, UTF-8-BOM so Excel reads accents correctly). If a save
fails — for example the CSV is open in Excel — an error dialog appears
instead of a success message; the change stays in the app’s memory and
is written on the next successful save, so close the file lock (or make
another change) before quitting.

### Adding applications

Fill in **Job Role**, **Company**, and **Country** (all required), then
press **Submit** or Enter in a field. Status is set to `Applied` and
the current date/time is recorded automatically.

Company and Country fields suggest earlier entries as you type
(countries also come from a built-in list, with aliases such as
`usa` → `United States` and `nederland` → `Netherlands`). Matching is
case- and accent-insensitive, and typed values are normalised to the
spelling you used before, so capitalisation never creates duplicates.

### The table

Rows are colour-coded by status with subtle Fluent tints:

| Status | Colour |
|---|---|
| Applied | Blue |
| Interviewing | Purple |
| Offer | Amber |
| Accepted | Green |
| Rejected | Red |
| Withdrawn | Grey italic |

The mapping is fuzzy: statuses containing e.g. *accept*, *offer*,
*interview*, *reject*, *withdraw*, or *appl* — and exact values such as
`Pending`, `Submitted`, `Sent`, or `Screening` — get the matching
colour. Anything else falls back to alternating white/near-white
shading.

The **selected row is shown in bold**, not recoloured, so it keeps its
status colour and a status change is visible immediately, selected or
not.

- **Sort:** click a column header (click again to reverse). Dates sort
  chronologically, newest first by default; blank/unparseable dates
  sort as earliest.
- **Edit:** double-click any cell. Leaving the cell saves the change —
  click away, Tab away, scroll, start another edit, or pick from a
  drop-down. Double-clicking **Status** opens its drop-down
  immediately (no second click on the arrow needed); picking a value
  there saves at once, and free text is also accepted. Enter on a text
  cell simply leaves the cell. There is no cancel key: **Esc does not
  discard an edit** (it only closes an open drop-down/suggestion list) —
  use undo instead. Empty values are rejected, and dates must parse
  (e.g. `YYYY-MM-DD HH:MM:SS`); invalid edits are not saved. Company
  and Country edits are normalised like new entries.
- **Delete:** select one or more rows and use **Delete selected**, or
  press Del/Backspace with the table focused. Deletion asks for
  confirmation and can be undone.

### Search & filter

A search-all box plus per-column filters (Job Role, Company, Country,
Status, Date Applied). Text filters match any part of the value and
ignore capitals; the Status filter is an exact match against `All`,
the built-in statuses, or any custom status present in your data.
For dates, try a year, a month such as `2026-12`, or a full day.
`Ctrl+F` focuses the search box (while this tab is shown);
**Clear filters** resets everything.
Filters and sorting are view-only — they are never undoable activities.

### Import CSV

**Import CSV…** opens a dialog explaining the format (and can save a
sample template). In short:

- A header row is required with **Job Role** and **Company**; Country,
  Status, and Date Applied are optional. Header names are matched
  loosely (case/punctuation ignored; aliases such as Role, Job Title,
  Position, Employer, and Stage work), in any order.
- Comma, semicolon, tab, and pipe delimiters are detected; leading
  blank lines are skipped; UTF-8 (with or without BOM), UTF-16/32,
  and Excel/Windows-1252 encodings are handled. Properly quoted fields
  (including commas inside quotes) work; an unterminated quote is a
  format error.
- Blank status defaults to `Applied`; a blank date defaults to the
  import moment; a blank country is left for you to fill in (the app
  flags how many rows have none). Recognised dates are normalised to
  `YYYY-MM-DD HH:MM:SS`; unrecognised dates are imported unchanged
  and reported, so you can fix them by double-clicking the cell.
  Rows where both Job Role and Company are empty are ignored.
- **Add to existing** skips exact duplicates (same role, company, and
  date, case-insensitive for role/company). An append that adds only
  duplicates changes nothing. **Replace all** backs up the current
  file to `job_tracker_backup_<timestamp>.csv` in `user_data` first.

### Undo / redo

Every change to a row is one undoable activity: adding an application,
editing a cell, deleting rows, and importing (an append that adds at
least one new row, or a replace). Use **Ctrl+Z** to undo,
**Ctrl+Y** / **Ctrl+Shift+Z** to redo, or the **↩ Undo / ↪ Redo**
buttons above the table (they enable/disable with history state). A
new change clears the redo stack. History holds the last 100
activities and lives only for the current run. Pressing Ctrl+Z while
editing a cell first finishes that edit, then undoes it; if the edit
is invalid it is rejected and the undo aborts instead of undoing an
older change. Sorting and filtering never create or clear history.

## Companies

Browse Dutch tech, foodtech, and fintech companies from the shipped
`assets/NL_tech_foodtech_fintech_career_pages.csv` — currently
**338 companies in 12 sectors** (the status line always shows the live
count).

Companies are grouped into sector accordions (collapsed by default;
open state is remembered for the session only, survives transient
read errors, and is pruned when a successful re-read no longer lists
the sector). Cards are built lazily the first time a sector is
expanded and reflow with the window width.
Each card shows the company name, its IND-sponsor entity, and its KVK
number (`—` when blank). **Clicking a card opens a Google search for
`"<company> NL careers"` in a new browser tab** — the CSV holds no
URLs. **Expand all** / **Collapse all** toggle every sector, and
**Reload CSV** forces a re-read; otherwise the tab re-reads only when
the file changes on disk (mtime/size), keeping your scroll position.
Mouse-wheel scrolling is active only while this tab is shown.

To add companies, edit the CSV in `assets/` (keep the header row;
`Company`, `Sector`, `Entity in IND sponsor list`, and `KVK` columns,
with common aliases recognised) and click **Reload CSV**. From the
exe, rebuild first — it uses its bundled copy.

## Cover Letter Creation

Generate a tailored DOCX cover letter from your details, your CV, and
a job posting — by URL, pasted text, or both — using your own
OpenAI-compatible API key. Generation runs in the background; progress
appears in the **3. Status and output** card. Leave the app open
while it runs.

### Before you generate

The **Generate cover letter** button stays disabled until all of these
hold:

1. **Your Details** are complete and valid (see below).
2. Exactly **one** CV PDF is in `user_data\userCV`.
3. A real API key is set in `user_data\ai_settings.json`.
4. A valid posting URL and/or pasted description is present (an
   invalid URL blocks generation even if text is pasted — clear the
   URL to use the paste alone).

#### Your Details

Name, Email, Phone, and City/Country are printed into the letterhead
of every letter. They are validated as you type (the first problem is
shown under the fields) and auto-saved to
`user_data\user_details.json` 500 ms after the last valid edit (a
pending save is flushed if the window closes sooner):

- **Name:** 2–80 characters, letters/spaces/hyphens/apostrophes/dots,
  at least one letter, no digits.
- **Email:** plausible address shape, no leading/trailing-dot local
  part or malformed domain labels, and not an `@example.*` placeholder.
- **Phone:** digits, spaces, and `+ - ( ) .` only (single leading `+`),
  7–15 digits including country code.
- **City, Country:** both parts required (2+ characters each, at
  least one letter each), exactly in `City, Country` form.

Accented names (including decomposed accents and curly apostrophes)
are fine. If the saved file is corrupt, the fields start blank and
the load error is shown inline; filling in valid details overwrites
it on the next auto-save.

**Brief introduction (optional).** Below the CV panel in the same card
are optional fields for the letter’s opening self-introduction:
current/recent role, experience/graduation status, up to three key
strengths, previous employer/context, and up to three achievements
(one sentence each). Every field may be left blank — supplied values
take precedence in the opening paragraph, and anything blank is
inferred from your CV. Length limits are generous (60–280 characters
per field), invalid entries are flagged inline and block generation
until fixed, and values auto-save to `user_details.json` (500 ms
debounce, flushed on close) independently of the required details.

#### CV

Put exactly one PDF in `user_data\userCV`, or use **Import CV PDF** in
the card. While no CV is present the card shows the import button and
folder; with one CV it shows the file name and an **Open CV folder**
button (remove the file there to import a different one); with
several PDFs it lists them and asks you to remove all but one.
Importing validates that the PDF has selectable text (extracted in
the background, so a large file won’t freeze the window) and re-checks
that no CV appeared in the meantime before copying. The folder is
re-checked every 2 seconds. Password-protected PDFs and scanned
image-only PDFs are rejected with an explanation — for the latter,
export a text-selectable copy.

#### AI settings and models

`user_data\ai_settings.json` is created with defaults on first use:

```json
{
  "provider": "groq",
  "base_url": "https://api.groq.com/openai/v1",
  "model": "auto",
  "api_key": ""
}
```

Paste your key into `api_key`, save the file, then click the 🔄
**Check API key** button (next to **Open AI settings**; hover it for
its tooltip) to re-check without restarting. The `provider` field is
informational only — the endpoint is determined by `base_url`. A
trailing `/chat/completions` on `base_url` is normalised away.

- **`"model": "auto"`** fetches the provider’s `/models` list (cached
  10 minutes, keyed by endpoint + API key), filters out
  non-text-generation models, and ranks the rest (a preferred-model
  list first, then family/size scoring). If the top candidate fails
  with quota/not-found/forbidden/5xx errors, the next candidate is
  tried. The hard-coded fallback `openai/gpt-oss-120b` is used
  **only for Groq endpoints**; other providers surface the lookup
  failure instead. At most five ranked candidates are actually tried,
  so a provider listing many dead models cannot stall generation.
  The scoring rules are documented in `app_core._model_score`.
- **A specific model** name bypasses lookup entirely.
- The base URL must use **HTTPS**, except loopback hosts
  (`localhost`, `*.localhost`, loopback IPs) for local model servers,
  so your key is never sent in cleartext to a remote endpoint.

#### Job URL and/or pasted description

Give a full `http://` or `https://` posting URL and/or paste the job
description copied from the website (the **Paste from clipboard**
button or Ctrl+V works; the pasted field has no character limit and
is sent in full, while fetched text is capped at 12,000 characters).
A filled-in URL must be valid even when a description is also pasted.

### How generation works

1. **Read the CV** with PyMuPDF (up to 12,000 cleaned characters).
2. **Get the posting text.** Workday URLs are converted to Workday’s
   public CXS JSON endpoint; other pages are fetched as HTML and
   stripped to text, with up to two relevant employer-site links
   appended as context (single attempt each). Fetches verify TLS
   against the certifi CA bundle, refuse non-public IP-literal and
   localhost targets (including via redirects), decode using the
   response charset or a `<meta>` sniff, and retry transient failures
   with backoff. **Closed/expired posting pages are detected from the
   fetched text and reported before the AI is called** — if pasted
   text is also present, the unusable URL is ignored and the paste is
   used on its own. Any fetches are capped at 2 MB per response.
3. **Call the AI** with the prompt from
   `assets/cover letter prompt.txt`, your CV, and the posting text
   (delimiter-wrapped as untrusted data). If you filled in the optional
   introduction profile, it is included as its own delimited section
   and used first for the opening self-introduction. The reply must be JSON with
   `company_name`, `recipient_name`/`recipient_type`, `job_title`, and
   `body` (alternate body keys and paragraph lists are tolerated). The body
   is cleaned of any salutation/sign-off the model added.
4. **Fill the Word template** (`assets/templatecoverletter.docx`):
   date, salutation (built locally, so it never doubles up like
   “Dear Recruitment Team Hiring Team”), and body paragraphs replace
   the `[Date in…`, `[Company/Hirer Name]`, and `[Body here]`
   paragraphs; Your Details replace `[Your Name]`,
   `[your.email@example.com]`, `[Your Phone Number]`, and
   `[City, Country]` in place (preserving runs and the email
   hyperlink, including placeholders Word split across runs), and the
   `mailto:` link target is rewritten to match. Only
   `word/document.xml` is processed — keep placeholders in the letter
   body, not in a separate Word header part.
5. **Write the output** atomically to
   `user_data\cover letters\<receiver>_<role>_CoverLetter.docx`.
   The receiver ranks named person + company first, then the person
   alone, then the company alone; the role comes from the AI reply’s
   `job_title`, else the posting’s Workday title or URL slug. There is
   deliberately no timestamp — if that name already exists, a `_2`,
   `_3`, … suffix is added instead of overwriting an earlier letter. The status card shows the file name, who the salutation was
   prepared for, and the model used; **Open file** and
   **Open folder location** in the card header open the result
   (Open file enables only after a generation in this session). A
   yellow disclaimer directly beneath the header — above the green
   result text — reminds you to proofread before sending.

### Customising the prompt and template

Generation reads `assets/cover letter prompt.txt` and
`assets/templatecoverletter.docx` from disk in source runs, and from
the bundled copy in the exe. From source, edits apply on the next
generation; in the exe, rebuild after editing. Keep the template placeholders intact if you restyle it in
Word, and never hard-code personal details into the shipped template —
Your Details are inserted at generation time.

AI generation sends your CV, the posting text, and the prompt to your
configured provider. Job-page fetches send only browser-like headers
(no app credentials); Companies clicks open Google searches in your
browser. Nothing else leaves the PC.

## Errors and troubleshooting

Most failures pop up a modal error dialog with a **Copy error**
button that copies the exact message to the clipboard — use it when
reporting a problem. Refresh-time failures (Companies CSV, AI config,
CV folder) are instead shown inline in the relevant tab.

- **“Could not open your data file” at startup:** your
  `job_tracker.csv` is non-empty but lacks the required Job Role/
  Company headers (or has an unterminated quote). The file is left
  untouched — fix it or move it aside, then restart. A completely
  empty file simply starts with no applications.
- **“Could not save” while the app is open:** the CSV is probably
  open in Excel. Close it; changes stay in the app and save with the
  next successful change (success flashes say “not saved yet” until
  then — closing the app without another successful save can lose
  them).
- **My data disappeared:** `user_data` is relative to the exe’s
  location (see [Where your data lives](#where-your-data-lives)) —
  probably the exe moved, or you launched a copy from a different
  folder.
- **Import flags blank countries / unrecognised dates:** fill in the
  country cells and fix the date cells by double-clicking them
  (blank-country rows are also flagged on startup).
- **Missing template/prompt/company CSV (exe):** the exe is
  incomplete/corrupt, or was built without its bundled assets —
  re-download or rebuild. (Moving or renaming a onefile exe does not
  lose its bundle; it can only change where `user_data` resolves —
  see [Where your data lives](#where-your-data-lives).)
- **Posting URL fails:** the site may need login or block bots. Use a
  public careers-page URL, or paste the description instead. TLS
  failures now say so explicitly (the app verifies against the
  certifi bundle); a genuinely broken certificate chain means
  “open it in your browser and paste the text.” Closed/expired
  postings are reported as such before any AI call.
- **Generate stays disabled:** work through the checklist in
  [Before you generate](#before-you-generate) — the status card names
  the first problem (details, CV count, API key, or job input).
- **AI lookup/model errors:** check `base_url` and `api_key` in
  `ai_settings.json`, then click 🔄 to re-check. For non-Groq
  providers there is no hard-coded fallback model — set a specific
  `model` or fix the endpoint. A specific model name skips lookup.
- **CV problems:** exactly one PDF may be present; password-protected
  and scanned/image-only PDFs are rejected (export a selectable-text
  copy). The folder is re-checked every 2 seconds.

## For developers

### Project layout

```text
src/job_tracker_app/
  __main__.py        Entry point: python -m job_tracker_app -> main.main()
                     (also the PyInstaller entry point)
  main.py            App shell: window, top nav, tab switching, ttk style
  app_core.py        Non-GUI core: paths, CSV/dates, company data,
                     posting/CV reading, AI call, DOCX writing,
                     autocomplete ranking
  dialogs.py         Shared modal error dialog (Copy error button)
  job_tracker_tab.py Component 1: Job Tracking tab (+ autocomplete
                     entry, import dialog)
  companies_tab.py   Component 2: Companies tab (sector accordions + cards)
  cover_letter_tab.py Component 3: Cover Letter tab (CV check, job
                     description URL/paste, background generation)
tests/
  test_app_core.py   Unit tests for app_core (no display/network needed)
assets/              Shipped read-only data: icons, company CSV, AI
                     prompt, DOCX template
user_data/           Local, private: applications CSV, CV, AI settings,
                     your details, generated letters (git-ignored except
                     .gitkeep placeholders)
release/             Built job_tracker_app.exe (git-ignored, distributed
                     via GitHub Releases; .gitkeep tracked)
build/               PyInstaller intermediates (git-ignored)
run_app.bat          Source launcher: venv + deps + run from source
requirements.txt     Runtime deps: PyMuPDF, certifi
requirements-build.txt  Runtime deps + PyInstaller
job_tracker_app.spec PyInstaller spec (tracked), regenerated by the
                     build command below
.gitignore           Keeps user_data/, release/*.exe and build output
                     out of git — do not weaken it
```

Paths are resolved in `app_core.py`: from source, the project root is
two levels above `app_core.py`. When frozen, `assets/` is read from
PyInstaller’s `_MEIPASS` bundle, while `user_data/` is created
relative to the exe (parent of `release/` when the exe sits there,
otherwise next to the exe).

### Tests

```powershell
py -m unittest discover -s tests -v
```

The shipped suite (91 tests) covers the non-GUI core: date parsing,
CSV read/write (delimiters, encodings, quoting, formula guard),
companies CSV parsing, URL/Workday handling, charset decoding,
SSRF literal blocking, AI JSON/body normalisation, model
eligibility/candidates and the mocked chat call, user-details
validation (including the optional introduction profile), filename/matching helpers, HTML extraction, encrypted-PDF
handling, and DOCX filling (including hyperlink preservation). GUI
behaviour is verified manually by running the app — if you drive the
tabs from a test script, patch `job_tracker_tab.DATA_FILE` (and the
cover tab’s path constants) to a temp folder first so tests never
touch real `user_data`.

### Build the executable

```powershell
py -m pip install -r requirements-build.txt
pyinstaller --noconfirm --clean --onefile --windowed --icon=assets\job_tracker_icon.ico --name job_tracker_app --paths src --add-data "assets;assets" --distpath release --workpath build\pyinstaller --specpath . src\job_tracker_app\__main__.py
```

This produces `release/job_tracker_app.exe` and regenerates
`job_tracker_app.spec` (the command-line options above are the
authoritative build recipe; the tracked spec is the generated output
and does not by itself encode the `release\` output paths). The exe bundles code and `assets/` at build
time — rebuild after any `src/` or `assets/` change for exe users to
see it. Certifi’s CA bundle is picked up by PyInstaller’s certifi
hook. Close any running instance first or Windows will not let the
build overwrite the exe. Smoke-launch the result before shipping.

### Cutting a release

The exe is never committed (see `.gitignore`). To release:

1. Build the exe (above) and smoke-launch it.
2. Commit code/docs changes and push `main`.
3. Create the GitHub release with the exe attached, e.g.:

   ```powershell
   gh release create vX.Y.Z release\job_tracker_app.exe --title "vX.Y.Z" --notes "Release notes here" --target main
   ```

4. Verify with `gh release view vX.Y.Z --json tagName,url,assets`
   that the asset is uploaded.

### Development notes

- **Tkinter threading:** generation (and CV import validation) run in
  daemon threads and report back through a `queue` polled with
  `after(100, …)` on the UI thread; never touch widgets from a worker.
- **Tab switching** (`main.show_tab`): re-clicking the active
  Companies/Cover Letter tab refreshes it (Companies reuses its
  rendered cards unless the CSV changed; **Reload CSV** forces a
  re-read). Showing Companies or Cover Letter binds that tab’s
  global mouse-wheel scrolling (per-handler funcids, removed on hide
  and on destroy) and leaving unbinds it — on the Cover Letter tab
  the pasted-text box scrolls itself first and chains to the tab at
  its limits. The Job Tracking tab’s Ctrl+Z/Ctrl+Y/Ctrl+F are likewise
  `bind_all`/root-bound, guarded by tab visibility and by foreign
  modal grabs (the status popdown’s own grab is exempt for undo/redo).
- **Style** mimics Microsoft Fluent (light): Segoe UI on a `#F5F5F5`
  canvas, white cards with hairline `#E0E0E0` strokes, flat controls
  with 1px borders, accent `#0F6CBD`; ttk styles are set once in
  `main._setup_style` (clam is only the rendering engine). Tk has no
  rounded corners/blur/shadows, so elevation is suggested with
  layered fills and 1px strokes. Job-table selection is bold text,
  not a recoloured row: the Treeview selected-state style map is
  cleared so status tints survive selection (`_sync_selection_tags`).
- **Undo/redo** is snapshot-based (`_push_history` before each row
  change; sorts/filters never push). Cell edits commit on leaving the
  cell (`focus_tree=False` where focus deliberately moved, e.g. into
  a filter field); rejected edits set a flag that aborts undo/redo.
- **Errors** from the core raise `RuntimeError` with user-facing
  messages (or `CsvFormatError` for bad application CSVs). Most tab
  errors surface via `dialogs.show_error` (Copy error button);
  refresh-time failures are shown inline in the tab instead.
- **HTTP safety:** literal non-public IPs and localhost names are
  refused for job fetches (including redirects), with loopback
  allowed only for the user-configured AI endpoint (its `/models`
  lookup and chat call — your own endpoint configuration is trusted,
  including an HTTPS LAN address); DNS names that merely *resolve* to
  private addresses are not re-checked. Responses are capped at 2 MB;
  the AI response likewise.
- **Data safety:** CSV/JSON/DOCX writes are atomic (temp file +
  replace, hard-link creation for first-time JSON); spreadsheet
  formula-leading cells are apostrophe-prefixed on write.

## License

There is currently no `LICENSE` file, so default copyright applies —
ask the project owner before reusing or redistributing the code
beyond personal use.
