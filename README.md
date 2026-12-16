# Job Tracker

A Windows desktop app (Python + Tkinter, styled after Microsoft's Fluent Design System) with three tabs:

| Tab | Job | Main file |
|---|---|---|
| **Job Tracking** | Record, edit, filter and import job applications. Stored in a local CSV. | `src/job_tracker_app/job_tracker_tab.py` |
| **Companies** | Browse NL tech / foodtech / fintech companies by sector. Clicking a card opens a Google search for that company's careers page in a **new browser tab**. | `src/job_tracker_app/companies_tab.py` |
| **Cover Letter Creation** | Paste a job-posting URL and/or the job description text copied from the website; the app reads the posting and your CV, asks an AI to write a tailored letter, and fills it into a Word template. | `src/job_tracker_app/cover_letter_tab.py` |

Shared logic (paths, CSV handling, HTTP, AI, DOCX generation) lives in `src/job_tracker_app/app_core.py`. The app shell (top nav + styling) is in `main.py`. Unit tests for the non-GUI core live in `tests/` — run `py -m unittest discover -s tests -v` from the repo root.

## Just want to use it? (no development)

You need Windows 10/11. There is **no installer and nothing to uninstall** — the app is a single exe or a folder, and all your data lives in a `user_data` folder it creates on first run. Delete that folder to wipe your data; copy it to back up.

### Option A — the executable (easiest)

1. Get `job_tracker_app.exe`: download it from this repo's **Releases** page if one is attached, otherwise build it yourself with the 3 commands under [Build the executable](#build-the-executable) (the exe is deliberately not committed to git — it's a ~72 MB binary).
2. Put the exe in a folder you plan to keep, e.g. `Desktop\JobTracker\job_tracker_app.exe`, and double-click it. **Keep the exe in the same place afterwards:** on first run it creates `user_data` next to itself (or in the parent folder if the exe sits in a folder called `release`). Moving the exe later makes it start with a fresh, empty `user_data`.
3. Windows SmartScreen may warn about an unknown publisher (the exe is unsigned): click **More info → Run anyway**.

### Option B — run from source (no build)

1. Install **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/) and tick **"Add python.exe to PATH"** during setup.
2. Get the code: download the repo ZIP (green **Code** button on GitHub) and extract it anywhere, or `git clone <repo-url>`.
3. Double-click **`run_app.bat`** in the extracted folder. The first run creates a `.venv` folder, installs the runtime dependencies (PyMuPDF + certifi, needs internet), then starts the app. Later runs just start it.

> Customising note (exe users): the exe bundles its copy of `assets/` (Word template design, company list, AI prompt) at build time. Edit those files *before* building, or use Option B, for design/data changes to take effect — the exe does not re-read the `assets` folder on disk. From source, edits apply immediately (`Reload CSV` on the Companies tab). Your contact details need no template editing: the **Your Details** fields are inserted into the letterhead placeholders at generation time, in both the exe and source runs.

### First run & the three tabs

- **Job Tracking** — fill in Job Role, Company and Country, press **Submit** (status/date are automatic). Double-click any cell to edit it (leaving the cell saves; double-clicking Status opens its drop-down straight away), click headers to sort, use the filters to search, and **Import CSV…** to load a spreadsheet (the dialog explains the format and can save a sample template). Every change to a row can be undone/redone with **Ctrl+Z / Ctrl+Y** (or the ↩ Undo / ↪ Redo buttons above the table); sorting is not an undoable change. Everything saves instantly to `user_data/job_tracker.csv`.
- **Companies** — expand a sector, then click a company card. That opens a Google search for `"<company> NL careers"` in a **new browser tab**.
- **Cover Letter Creation** — setup: (1) in the **1. Your Details** card, fill in your Name, Email, Phone and City, Country — these are printed in every letter's letterhead/signature; they're validated as you type (the hint under the fields shows what's wrong) and saved automatically to `user_data/user_details.json` on this PC only, ready-filled next time you open the app; (2) import exactly **one** CV PDF via **Import CV PDF** (it must contain selectable text — scanned/image PDFs can't be read); (3) click **Open AI settings** and paste your own API key into `user_data/ai_settings.json` (default provider is Groq — create a free key with the provider and paste it after `"api_key":`; keep this file private, it's your credential), save the file, then click the 🔄 **Check API key** button next to **Open AI settings** (hover it for its name) to re-check the key straight away — the hint under the buttons and the Generate button update without switching tabs or restarting; (4) in the **2. Job Description** card — split by an **—— or ——** divider — paste a public job-posting URL (a full `http://` or `https://` URL) and/or paste the job description copied from the website into the open field (use the ⧉ **Paste from clipboard** button or Ctrl+V — the field has no character limit), then press **Generate cover letter**. At least one of the two must be filled in, and a URL, if given, must be valid (the status card says what to fix; a malformed URL blocks generation even if a description is also pasted — clear it to use the description alone). Letters land in `user_data/cover letters/` — **read and edit them before sending**; the AI can make mistakes. Generate stays greyed-out until the details, CV, API key and a valid URL and/or a pasted description are all in place.

Cover-letter generation sends your CV text and the posting to the AI provider you configured (and Companies searches go to Google); tracking data itself never leaves your PC.

### Troubleshooting

- **"Missing template/prompt/company CSV" errors (exe):** the exe is incomplete/corrupt, or was built without its bundled assets (moving or renaming a onefile exe does not lose its bundle — it only changes where `user_data/` is created) — re-download or rebuild it.
- **Generate button disabled:** check the status card and the hint under **Your Details** — all four detail fields valid (real email, 7–15-digit phone, location as “City, Country”), exactly one CV PDF in `user_data/userCV/`, a real key in `ai_settings.json`, and a valid job-posting URL and/or a pasted job description in **2. Job Description** (at least one filled in; a filled-in URL must be a full http/https URL).
- **Posting URL fails:** some sites need login or block bots; use the public careers-page URL, or copy the description text from the page and paste it into the **2. Job Description** field instead — the letter can then be generated from the pasted text alone (if both are given, both are used). Workday links are handled specially. HTTPS fetches verify certificates against the bundled `certifi` CA store (Python's default Windows OpenSSL store can be a stale/minimal bundle that rejects sites such as `careers.dhl.com`); if a site's certificate chain is genuinely incomplete the error says so — open the posting in your browser and paste its text instead. Closed/expired posting pages (e.g. “the vacancy is no longer open”) are detected from the fetched text and reported as such before the AI is called, since they contain no job description to work from — unless pasted text is also present, in which case the closed URL is ignored and the pasted text is used on its own.
- **My data disappeared:** `user_data` is created relative to the exe's location (see Option A) — your old data is in the previous location's `user_data` folder.

## Quick start (developers)

```powershell
py -m pip install -r requirements.txt   # PyMuPDF + certifi (CA bundle for HTTPS); everything else is stdlib
$env:PYTHONPATH = (Resolve-Path .\src).Path
py -m job_tracker_app
# optional, no display needed: py -m unittest discover -s tests -v
```

On first run the app creates `user_data/` and an empty `job_tracker.csv`; because all three tabs are built at startup, the Cover Letter tab also creates `ai_settings.json` and `user_details.json` with defaults at that point (not only when the tab is first shown). To generate a cover letter you also need: valid **Your Details** fields, exactly **one** CV PDF in `user_data/userCV/`, and an API key in `user_data/ai_settings.json` (see [Cover letters](#3-cover-letter-creation)).

## Project layout

```text
src/job_tracker_app/
  __main__.py        Entry point: python -m job_tracker_app -> main.main()
  main.py            App shell: window, top nav, tab switching, ttk style
  app_core.py        Non-GUI core: paths, CSV/dates, company index data,
                     posting/CV reading, AI call, DOCX writing, autocomplete ranking
  job_tracker_tab.py Component 1: Job Tracking tab (+ autocomplete entry, import dialog)
  companies_tab.py   Component 2: Companies tab (sector accordions + cards)
  cover_letter_tab.py Component 3: Cover Letter tab (CV check, job description URL/paste, background generation)
  dialogs.py         Shared modal error dialog (with a Copy error button)
tests/               Unit tests for app_core (py -m unittest discover -s tests -v)
assets/              Shipped read-only data: icons, company CSV, AI prompt, DOCX template
user_data/           Local, private: applications CSV, CV, AI settings, your details, generated letters
                     (.gitkeep placeholders are tracked so the folder structure exists in a clone;
                     everything else in here is git-ignored — never commit it, see below)
release/             Built job_tracker_app.exe (exe git-ignored, distributed via GitHub Releases;
                     .gitkeep tracked so the folder exists in a clone)
build/               PyInstaller intermediates (git-ignored)
run_app.bat          Double-click launcher for end users: venv + deps + run from source
requirements.txt     Runtime deps (PyMuPDF, certifi for TLS verification)
requirements-build.txt  Runtime + PyInstaller
job_tracker_app.spec PyInstaller spec (tracked), regenerated by the build command below
.gitignore           Keeps user_data/, the exe and build output out of git — do not weaken it
```

Paths are resolved in `app_core.py`: from source, the project root is two levels above `app_core.py`. When frozen, `assets/` is read from PyInstaller's `_MEIPASS` bundle (so exe users don't need the `assets/` folder), while `user_data/` is created relative to the exe — in the parent of `release/` when the exe sits there, otherwise next to the exe.

## 1. Job Tracking

File: `job_tracker_tab.py`; data helpers in `app_core.py` (`read_applications` / `write_applications`).

**Data.** Applications live in `user_data/job_tracker.csv` with columns `Job Role, Company, Country, Status, Date Applied` (`role, company, country, status, date`). Every change is saved immediately and atomically (temp file + replace, UTF-8-BOM so Excel reads accents correctly). If the file exists, is non-empty, but lacks the required `Job Role`/`Company` headers, startup shows an error and exits without touching the file (a completely empty file simply starts with no applications).

**Adding.** Role, company and country are all required; status defaults to `Applied` and the date to now (`YYYY-MM-DD HH:MM:SS`). Company/country fields autocomplete from earlier entries (countries also from a built-in list, with aliases like "usa" → "United States"); typed values are normalised to the previously used spelling so capitalisation doesn't create duplicates.

**Table.** Colour-coded rows by status (subtle Fluent tints: Applied = blue, Interviewing = purple, Offer = amber, Accepted = green, Rejected = red, Withdrawn = grey italic; statuses the fuzzy matcher doesn't recognise fall back to alternating white/near-white row shading). The selected row is shown in **bold** rather than recoloured, so it keeps its status colour and a status change stays visible while the row is selected. Click a header to sort (dates newest-first by default); sorting is a view change only. Double-click a cell to edit inline — double-clicking Status opens its drop-down immediately, and leaving the cell (clicking away, scrolling, picking a drop-down value, starting another edit) saves the change; empty values are rejected and dates must parse. There is no save/cancel key pair any more: every change to a row — adding, editing a cell, deleting, or importing a CSV (an append that adds at least one new row, or a replace) — is one undoable activity, unwound/redone with Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y or the ↩ Undo / ↪ Redo buttons above the table, with the result saved back to the CSV each time. Delete removes the selection (Del/Backspace work too) after confirmation, and can likewise be undone.

**Filtering.** Case-insensitive substring filters per column plus a search-all box and a status dropdown (`All` + the default statuses + any custom ones seen in the data). `Ctrl+F` focuses search.

**Import CSV.** The import dialog explains the format and can save a sample template. Headers are matched fuzzily (case/ punctuation ignored, aliases like `Employer`/`Position` accepted), comma/semicolon/tab delimiters and UTF-8/Excel encodings are handled, and missing country/status/date get sensible defaults (blank country is flagged so you can fill it in). *Append* mode skips exact duplicates (same role + company + date) — an append whose rows are all duplicates changes nothing and is not an undo step; *Replace* mode backs up the current file to `job_tracker_backup_<timestamp>.csv` first. Bad dates on rows actually imported are kept unchanged and reported.

## 2. Companies

File: `companies_tab.py`; data from `assets/NL_tech_foodtech_fintech_career_pages.csv` via `app_core.read_companies()`.

The CSV has columns `Company, Sector, Entity in IND sponsor list, KVK` (header aliases and `,`/`;`/tab delimiters are tolerated; rows without a company are skipped). The tab groups companies by sector into collapsible sections (collapsed by default, remembered only for the session), laid out as a responsive card grid that reflows with the window width. Each card shows the company name plus its IND-sponsor entity and KVK number. Cards are built lazily the first time a sector is expanded, and switching to the tab reuses the rendered list unless the CSV changed on disk (mtime/size); `Reload CSV` forces a re-read either way. `Expand all` / `Collapse all` toggle sections.

**Clicking a card does not open a stored URL** (the CSV has none) — it calls `webbrowser.open_new_tab()` with a Google search for `"<company> NL careers"` in your default browser. Mouse-wheel scrolling is bound globally only while this tab is active.

To add companies, edit the CSV in `assets/` (keep the header row) and click `Reload CSV` — no code change needed. (When running the built exe instead of source, the exe uses its bundled copy of the CSV, so rebuild the exe for edits to appear.)

## 3. Cover Letter Creation

Files: `cover_letter_tab.py` (UI) and the pipeline in `app_core.py` (`generate_cover_letter_docx`).

**Prerequisites** — the Generate button stays disabled until all of these hold:

1. **Your Details** fields are all valid (see [Your Details](#your-details-fields) below).
2. Exactly one PDF in `user_data/userCV/` (the tab watches this folder every 2 s; importing via the tab checks the PDF has selectable text, while a scanned/image PDF copied in by hand is only rejected when generation tries to read it).
3. A real API key in `user_data/ai_settings.json` (below).
4. A valid job-posting URL and/or a pasted job description (at least one of the two, in **2. Job Description**; a filled-in URL must be a full `http://`/`https://` URL — see `is_valid_url()` in `app_core.py`).

#### Your Details fields

Card 1 was renamed from “Your CV” to **Your Details**; the CV import/check now sits underneath the new fields in the same card. The fields are Name, Email, Phone and City, Country (`app_core.USER_DETAIL_FIELDS`). Validation lives in `app_core.validate_user_details()` and runs both live in the tab and again inside `generate_cover_letter_docx()` (fail-fast, before any CV/network work):

- every field required, single-line, no `[`/`]` leftovers from placeholders;
- Name: 2–80 characters, letters/spaces/hyphens/apostrophes/dots, no digits;
- Email: valid address shape (max 254 chars, no `..`), and not an `@example.com/.org/.net` placeholder;
- Phone: digits/spaces/`+ - ( ) .` only (single leading `+`), 7–15 digits;
- City, Country: both parts present (2+ letters each) in `City, Country` form.

The first problem is shown under the fields (and in the status card) in real time. Once all fields are valid they are auto-saved (500 ms debounce, atomic write) to `user_data/user_details.json` and reloaded on the next start — that file is private local data like the rest of `user_data/`, never committed. `read_user_details()` / `save_user_details()` mirror the `ai_settings.json` helpers.

**Pipeline** (runs on a background thread so the UI stays responsive; progress is shown in the status card):

1. `extract_pdf_text()` reads the CV with PyMuPDF (first 12,000 chars).
2. `fetch_job_posting()` reads the posting: Workday URLs are converted to Workday's public CXS JSON endpoint; other URLs are fetched as HTML and stripped to text, then up to two linked employer-site pages (about/careers/company) are appended as context. Browser-like headers, retries with backoff, 2 MB cap, 12,000-char cap. `resolve_job_text()` combines that fetched text with any pasted description (the pasted field itself has no character limit and is sent in full); if both are given, both are used, and if the URL cannot be read but pasted text is present, the pasted text is used on its own.
3. `assets/cover letter prompt.txt` + CV + posting are sent to an OpenAI-compatible `/chat/completions` endpoint (`call_ai_for_letter`). With `"model": "auto"` the best available text model is picked from the provider's `/models` list (cached 10 min, keyed by endpoint + API key; preferred list and scoring in `app_core`; on Groq endpoints only, the fallback when lookup fails is `openai/gpt-oss-120b` — other providers report the lookup failure instead, and a ranked candidate that is quota-blocked/not-found falls through to the next candidate). HTTPS is required for the base URL (plain http only for localhost), and the CV/job text is delimiter-wrapped as untrusted data in the prompt. The AI must return JSON (`company_name`, `recipient_name/type`, `body`, `strongest_connections`, `factuality_check`); the body is cleaned so it contains no salutation/sign-off.
4. `write_filled_docx()` fills `assets/templatecoverletter.docx`: it replaces the paragraphs containing `[Date in…`, `[Company/Hirer Name]` and `[Body here]` in `word/document.xml` (matching visible text, since Word splits placeholders across runs), cloning paragraph/run formatting and copying every other part unchanged. The salutation is built locally (`cover_salutation`) — e.g. `Dear ASML Hiring Team,` — to avoid doubling like "Recruitment Team Hiring Team". It then swaps the entered **Your Details** values into every `[Your Name]` (letterhead *and* signature), `[your.email@example.com]`, `[Your Phone Number]` and `[City, Country]` placeholder (`_replace_docx_detail` — only the placeholder substring is replaced inside its existing run, preserving surrounding runs and the email hyperlink; a placeholder split across runs falls back to rebuilding the paragraph as one run, and a template with a detail hard-coded instead of a placeholder is left untouched), and rewrites the email link target (`mailto:`) in `word/_rels/document.xml.rels` to match.
5. Output is written atomically to `user_data/cover letters/<Company>_Cover_Letter_<timestamp>.docx` (timestamp includes microseconds, so rapid successive generations cannot overwrite each other), then offered via *Open file* / *Open folder location*. A yellow disclaimer above the success message (directly beneath the card's header row) reminds the user to proofread and edit the output and ensure the information is correct before sending.

The shipped template is intentionally generic (`[Your Name]`, `[your.email@example.com]`, `[Your Phone Number]`, `[City, Country]`) — never hard-code personal details into it or commit a personalised copy. Enter your details in the **Your Details** fields instead (see above); they are inserted at generation time. If you customise the template *design* in Word, keep those placeholders intact.

**AI settings** (`user_data/ai_settings.json`, created with defaults on first use — never commit your key):

```json
{
  "provider": "groq",
  "base_url": "https://api.groq.com/openai/v1",
  "model": "auto",
  "api_key": ""
}
```

Any OpenAI-compatible provider works: change `base_url`/`model`/`api_key`. `provider` is currently informational only. If you edit this file while the app is open, click the 🔄 button next to **Open AI settings** on the Cover Letter tab to re-check the key (the tab otherwise only re-reads it when you switch to the tab or restart).

## Build the executable

```powershell
py -m pip install -r requirements-build.txt
pyinstaller --noconfirm --clean --onefile --windowed --icon=assets\job_tracker_icon.ico --name job_tracker_app --paths src --add-data "assets;assets" --distpath release --workpath build\pyinstaller --specpath . src\job_tracker_app\__main__.py
```

This produces `release/job_tracker_app.exe` and regenerates `job_tracker_app.spec`. The exe bundles `assets/` (see [Project layout](#project-layout)) and creates `user_data/` next to the project on first run. The exe itself is **not committed to git** (see `.gitignore`): attach `release/job_tracker_app.exe` to a GitHub Release so users can download it without building, e.g. `gh release create v1.0 release/job_tracker_app.exe`.

## Local data — do not commit

`.gitignore` excludes everything in `user_data/` except `.gitkeep` placeholders, plus `release/*.exe`, `build/` and `dist/`. Before pushing, run `git status` and confirm no `user_data/` file, CV, letter or exe is staged — never `git add -f` past these rules. `user_data/` contains personal data and secrets:

| Path | What it is |
|---|---|
| `user_data/job_tracker.csv` | Your tracked applications (Component 1) |
| `user_data/userCV/*.pdf` | Your CV — exactly one PDF is used |
| `user_data/ai_settings.json` | AI provider + API key |
| `user_data/user_details.json` | Your saved Your Details contact fields (letterhead) |
| `user_data/cover letters/*.docx` | Generated cover letters |

Shipped files under `assets/` are the opposite — tracked files a clone needs, so commit their generic versions: `NL_tech_foodtech_fintech_career_pages.csv` (company index source, Component 2), `cover letter prompt.txt` (system prompt for cover-letter generation), and `templatecoverletter.docx` (Word template: date/salutation/body markers + generic detail placeholders — never personalise or commit a copy with real details).

### Sharing via git (project owner)

A fresh clone has the full code/`assets` tree, builds and runs, and starts with empty tracked data (no CV, API key or application history). (Before pushing, commit any local changes first — see Step 2.)

**Step 1 — create the GitHub repo.** On [github.com/new](https://github.com/new) (sign up first if needed): name it e.g. `job-tracker-app`, choose **Private** if it's just for a friend (you'll invite them in step 4) or **Public** if anyone may use it, and create it **completely empty** — do *not* tick “Add a README”, “.gitignore” or “license” initialisers, as that creates a conflicting first commit this local history can't fast-forward onto.

**Step 2 — commit, connect and push** (from this folder):

```powershell
git status                          # review changes first; user_data/ and the exe are git-ignored
git add -A                          # stage code/docs/assets/tests (never commit -a alone:
                                    # untracked files such as new modules must be included)
git commit -m "Initial commit"      # skip if everything is already committed
git remote add origin https://github.com/<your-username>/job-tracker-app.git
                                    # (if origin already exists: git remote set-url origin <url>)
git push -u origin main
```

On first push Windows' Git Credential Manager opens a browser sign-in — your GitHub **password will not work** as a git password over HTTPS; use the browser login, or a personal access token if prompted for one.

**Step 3 — verify on GitHub.** The repo file list should show the 25 tracked files (`src/`, `assets/`, `tests/`, `README.md`, `run_app.bat`, …) with `user_data/` containing only the three `.gitkeep` files and no `job_tracker_app.exe`. If anything else appears, stop and fix the local commits before sharing further.

**Step 4 — publish the exe and invite your friend.** Build the exe (above), then on the repo's **Releases** page create a release (tag e.g. `v1.0.0`, target `main`) and attach `release/job_tracker_app.exe` — that's the download for Option A users; never commit the exe itself. If the repo is private, invite your friend via **Settings → Collaborators** (they need a GitHub account and to accept the invite), then send them the repo/Release link and point them at “Just want to use it?” above. (With the GitHub CLI, `gh release create v1.0.0 release/job_tracker_app.exe` does step 4 in one command.)

Notes: there is currently no `LICENSE` file, so default copyright applies — add one (e.g. MIT) via GitHub's *Add file → Create new file → LICENSE* if you want others to reuse the code beyond personal use. If an API key or personalised template is ever committed by accident, rotate the key and purge it from history — deleting the file in a later commit is not enough.

## Development notes

- **Tkinter threading:** generation runs in a daemon thread and reports back through a `queue` polled with `after(100, …)`; never touch widgets from the worker thread.
- **Tab switching** (`main.show_tab`): re-clicking the active Companies/Cover Letter tab refreshes it (Companies reuses its rendered cards unless the CSV changed; **Reload CSV** forces a re-read). Showing Companies or Cover Letter binds that tab's global mouse-wheel scrolling and leaving it unbinds it — on the Cover Letter tab the pasted-text box scrolls itself first and chains to the tab at its limits.
- **Style** mimics the Microsoft Fluent Design System (light theme): Segoe UI on a `#F5F5F5` canvas, white cards with hairline `#E0E0E0` strokes, flat controls with 1px borders, and communication-blue accent `#0F6CBD`. The ttk styles are set once in `main._setup_style` (ttk `clam` theme used only as the rendering engine, with every token overridden); the header/nav live in `main._build_nav`, the Job Tracking and Cover Letter section cards are built by those tabs' `_card` helpers (Companies builds its sector cards inline in `_render`/`_make_company_card`), and palette/font/status-colour constants live in `app_core.py` / `job_tracker_tab.py`. Tk has no rounded corners, blur/acrylic or shadows, so Fluent's radii/elevation are suggested with layered fills and 1px strokes instead. In the Job Tracking table, selection is shown by bold text rather than a recoloured row: the Treeview selected-state style map is cleared in `main._setup_style` so selected rows keep their status tints (see `_sync_selection_tags` in `job_tracker_tab.py`).
- **Errors** from the core raise `RuntimeError` with user-facing messages (or `CsvFormatError` for bad application CSVs); tabs catch these and show most of them via `dialogs.show_error` (the shared modal error dialog, whose **Copy error** button puts the exact message on the clipboard) — refresh-time failures (the Companies CSV, the AI config) are instead shown inline in the tab, since they re-check on every tab switch. Keep new failures in that style.
