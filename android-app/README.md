# Job Tracker — Android version

The phone version of Job Tracker, with the same three sections as the
desktop app — **Jobs**, **Companies**, **Cover letter** — the same data
formats, and the same cover-letter output. Desktop and phone data are
independent (no account, no server, no sync); you move data between
them explicitly with CSV import/export and an all-data backup. For the
shared behaviour (validation rules, AI model selection, DOCX filling),
see the [root README](../README.md); this file covers everything
Android-specific.

There are two ways to run it on a phone, both serving the same
`www/` web app:

1. **Installable web app (PWA)** — serve `www/` over HTTPS (or
   `localhost` while testing on the PC) and choose *Add to Home screen /
   Install app* in Chrome. Works offline after the first load.
2. **APK (Capacitor)** — a sideloadable, signed-release Android app
   (`JobTracker-android.apk`, built by `build-apk.ps1`). No Google Play
   account or server needed.

## Contents

- [Quick start](#quick-start)
- [Preview on your LAN](#preview-on-your-lan)
- [Install as a PWA](#install-as-a-pwa)
- [Build the APK](#build-the-apk)
- [Using it day to day](#using-it-day-to-day)
- [Platform adaptations vs desktop](#platform-adaptations-vs-desktop)
- [Security notes](#security-notes)
- [Refreshing bundled assets](#refreshing-bundled-assets)
- [Tests](#tests)
- [Troubleshooting](#troubleshooting)
- [File map](#file-map)

## Quick start

Prerequisite: **Node.js 20+** (only for tests and APK building — the
PWA itself needs no build step).

```powershell
cd android-app
npm install            # Capacitor + PDF.js (see package.json)
npm run vendor:pdfjs   # copy PDF.js into www/vendor/ (already done in this repo copy)
npm test               # unit tests (see Tests below)
```

Then either preview it from your PC (next section) or build the APK.

## Preview on your LAN

```powershell
.\serve.ps1            # serves www/ on port 8000, prints the phone URL
```

Open the printed `http://<your-PC-LAN-IP>:8000/` address in the phone's
browser, with phone and PC on the same Wi-Fi. This is for **trying the
UI and data features only**: a plain-HTTP LAN origin cannot install
the PWA or run the offline service worker, and anything typed there —
above all a real API key — travels in cleartext to the PC serving it.
Use HTTPS or the APK for real data (see
[Security notes](#security-notes)).

## Install as a PWA

1. Put the contents of `www/` on any HTTPS static host (GitHub Pages,
   Netlify, any web server with TLS). `localhost` also qualifies as a
   secure origin for testing on the PC itself.
2. On the phone, open the URL in Chrome → menu ⋮ → **Install app**
   (or *Add to Home screen*).

The service worker (`www/sw.js`) caches the app shell and assets, so
the app opens offline after the first successful load. AI calls and
posting fetches still need internet, obviously. If you change shipped
assets, bump the version in the `CACHE` constant in `sw.js` (e.g.
`job-tracker-android-v2`) so installed copies pick up the new cache
instead of serving the old one.

## Build the APK

Prerequisites:

- **Node.js 20+**
- **JDK 21** (Capacitor 7 needs Java 21; JDK 17 fails with
  `invalid source release: 21`). `build-apk.ps1` finds one for you:
  it honours an existing JDK 21 in `JAVA_HOME`, otherwise searches
  `%TEMP%\jdk21\*` and the usual install locations (Eclipse Adoptium,
  Microsoft, Oracle `Java`, Amazon Corretto). A portable Temurin/
  Microsoft 21 zip works — e.g. extract
  <https://aka.ms/download-jdk/microsoft-jdk-21-windows-x64.zip> under
  `%TEMP%\jdk21`. (The script is Windows PowerShell 5.1-safe.)
- **Android SDK** with `platforms;android-35` and `build-tools;35.0.0`
  (default location `%LOCALAPPDATA%\Android\Sdk`, or set
  `ANDROID_HOME`), licenses accepted via `sdkmanager`.

Then, from `android-app\`:

```powershell
.\build-apk.ps1
```

The script runs `node tools/vendor_pdfjs.mjs`, `npx cap sync`, and a
Gradle release build, then copies the result to
**`JobTracker-android.apk`** next to the script. Gradle is
incremental: if nothing changed it reuses the previous package
(byte-identical output). For a guaranteed from-scratch build, run
`.\gradlew.bat clean assembleRelease` in `android\` (with the
`JAVA_HOME` / `ANDROID_HOME` / keystore environment variables the
script sets) and copy `app\build\outputs\apk\release\app-release.apk`
over `JobTracker-android.apk` yourself.

**Signing.** When the personal keystore exists at
`%LOCALAPPDATA%\JobTracker\jobtracker-release.keystore` (password in
`keystore-password.txt` beside it), the script builds a **signed
release** APK: non-debuggable, `allowBackup=false`, certificate
SHA-256
`0a:b0:a5:ad:b4:d6:9c:61:18:67:12:11:2b:66:e0:b5:ec:b8:68:f9:82:98:da:52:1d:1e:99:1d:42:dc:b1:02`.
Verify any build with
`apksigner verify --print-certs JobTracker-android.apk`
(SDK `build-tools\35.0.0`). Back up the keystore and password file
privately and never commit them — Android only installs updates over
the existing app when the signing key is identical, so losing them
means uninstalling/reinstalling (with data loss) for the next version.
If the keystore is absent the script falls back to a **debuggable
debug APK** (`JobTracker-android-debug.apk`) for development only —
don't rely on it for a phone you care about: debug builds can be
inspected over USB/adb, which would expose the on-device API key.

**Install:** copy `JobTracker-android.apk` to the phone (USB, e-mail to
yourself, cloud drive…) and open it. Android will ask to allow installs
from that source — that's normal for a personally-built app.

Runtime requirements of the resulting app: Android 6.0 (API 23) or
newer, target SDK 35, and a single permission — `INTERNET`.

## Using it day to day

- **Jobs** live in on-device storage (see [File map](#file-map) for
  the keys). There is no server and nothing is uploaded.
- **Moving data:**
  - *Jobs:* **Export CSV** downloads `job_tracker.csv` in the identical
    desktop format; **Import CSV** accepts a desktop file in either
    Add (skip duplicates) or Replace (backup download first) mode.
  - *Everything (details, AI settings, CV text, jobs):* **Backup (all
    data)** downloads one JSON file; **Restore backup** on another
    install/phone reads it back after confirmation. The backup
    contains your API key and CV text — treat it like a private file.
- **Companies:** sector accordions with search; tap a card to run the
  same `"<company> NL careers"` Google search as desktop. **Import CSV**
  asks whether to add to the current list or replace it (backup download
  first); imported lists are stored on-device and shadow the bundled
  CSV. **Export CSV** saves the active list to Downloads (the Android
  equivalent of desktop's *Reveal in Explorer*, since app storage has no
  explorer location).
- **Cover letter:**
  - *CV:* import a PDF (text extracted **on the phone** with PDF.js;
    scanned and password-protected PDFs are rejected with an
    explanation, as on desktop) or paste CV text as a fallback.
  - *Posting:* paste the description (recommended on phones — many job
    sites block browser fetches via CORS, and the app says so clearly
    when that happens). Workday URLs and ordinary pages are still
    attempted first, exactly like the desktop flow, with closed-posting
    detection before any AI call.
  - *AI settings* (provider name, base URL, `auto`/specific model, API
    key) are stored only on this device and sent only to the provider
    you configure. Some OpenAI-compatible providers allow browser
    calls and some don't (CORS); if generation says it could not reach
    the AI API from the browser version, use a CORS-friendly endpoint
    or the desktop app. **Check API key** shows whether your provider
    accepts calls from here.
  - *Result:* the same templated `.docx`
    (`<receiver>_<role>_CoverLetter.docx`) is saved to the device
    **Download** folder (likewise CSV exports and backups — a WebView
    blob download alone would silently do nothing in the APK, so the
    app routes saves through its small native Downloader plugin), and
    shareable via the Android share sheet where supported. Proofread
    before sending, same as desktop.

## Platform adaptations vs desktop

Underlying rules (validation, CSV, ranking, filenames) are identical;
only the interaction shape differs:

| Desktop | Android |
|---|---|
| Table with per-column filters + header sorting | Cards with search-all, status filter, sort select |
| Double-click cell editing (commits on leaving the cell) | **Edit** button per card (all fields, same validation) |
| Multi-select delete | Per-card delete + Undo |
| `Ctrl+Z/Y/F` shortcuts | Undo/Redo buttons |
| Companies re-read on disk change / **Reload CSV** / **Reveal in Explorer** | Bundled CSV or imported on-device list; **Import CSV** (add/replace) and **Export CSV** to Downloads |
| CV is exactly one PDF in `user_data\userCV\` (folder re-checked every 2 s) | One imported PDF's extracted text (or pasted text) stored on-device |
| *Open file / Open folder* for results | Download / Share of the generated `.docx` |
| `user_data/` folder | On-device storage keys (`jt.*.v1`); desktop folder untouched |

Seeds and look-and-feel keep the desktop Fluent light palette
(accent `#0F6CBD`, hairline borders) and status colours.

## Security notes

- **Manifest posture (APK):** `allowBackup=false`, release builds are
  non-debuggable, and the only user permission is `INTERNET`.
  Capacitor is configured with `allowMixedContent: false`
  (`capacitor.config.json`), and no cleartext-traffic override is set
  (target SDK 35 defaults it off). File saves go through the native
  Downloader plugin into Downloads via MediaStore — no storage
  permission on Android 10+. Only the launcher activity is
  exported; providers are not.
- **API key storage:** the key sits in plaintext browser/app storage
  (`jt.ai.v1`), as it does in the desktop `ai_settings.json`. The APK
  mitigations above prevent backup/adb extraction; the PWA relies on
  same-origin isolation — the UI renders all user data via
  `textContent` (no `innerHTML` sinks), so there is no known XSS path
  to the key. Prefer the APK, or an HTTPS PWA, for real keys; never
  enter one into the LAN-HTTP preview.
- **Backups:** the all-data JSON backup includes the API key and CV
  text. The app warns at download time; store backups like secrets.
- **Posting fetches:** unlike the desktop app (which refuses non-public
  IP literals and localhost targets for job fetches, including
  redirects), the web app relies on browser CORS and mixed-content
  rules. The posting URL is always one you supply, but the up-to-two
  employer-context links extracted from a fetched page are followed
  automatically — expect browsers to block reading private-network
  responses in practice.
- **Offline cache:** the service worker caches only the app shell and
  shipped assets, same-origin only; personal data is never put in the
  Cache Storage API.

## Refreshing bundled assets

`www/assets/` holds copies of the desktop originals. After changing
anything under the repo's `assets/` (or the country list in
`app_core.py`):

1. Copy `assets/NL_tech_foodtech_fintech_career_pages.csv` →
   `www/assets/companies.csv`, `assets/cover letter prompt.txt` →
   `www/assets/prompt.txt`, `assets/templatecoverletter.docx` →
   `www/assets/template.docx`.
2. Run `py tools/gen_countries.py` if `COUNTRIES`/`_ALIAS_SOURCE`
   changed, and `py tools/gen_icons.py` (needs Pillow) if the desktop
   icon changed.
3. Bump the version in `www/sw.js`'s `CACHE` constant, then
   reinstall/rebuild (PWA: redeploy + hard refresh; APK:
   `.\build-apk.ps1`).

Never edit `android/app/src/main/assets/public/` directly — `cap sync`
regenerates it from `www/`.

## Tests

```powershell
npm test
```

Node's built-in runner executes 37 tests in three files:
`tests/core.test.mjs` (the ported core: CSV, dates, countries,
validation, AI normalisation/ranking, mocked AI call),
`tests/docx.test.mjs` (fills the real template, round-trips through
the zip reader), and `tests/security.test.mjs` (formula guard,
encodings, duplicate detection, prompt-delimiter neutralisation,
HTTPS/loopback AI rules, URL and link hygiene, closed-posting
detection). Run the desktop suite too after shared-logic changes:
`py -m unittest discover -s tests -v` from the repo root.

## Troubleshooting

- **"Could not reach the AI API" / CORS errors:** the provider blocks
  browser calls. Switch to a CORS-friendly endpoint/provider, or use
  the desktop app (or the APK with such an endpoint). **Check API key**
  surfaces the same failure with the provider's response.
- **Posting URL won't fetch:** expected on many job sites from a
  browser. Open the posting in a browser tab and paste its text —
  generation then proceeds exactly as with a fetched posting.
- **`invalid source release: 21`:** `JAVA_HOME` points at JDK 17 (the
  common Windows install). Let `build-apk.ps1` auto-find JDK 21 (see
  [Build the APK](#build-the-apk)), or set `JAVA_HOME` to a JDK 21
  yourself before invoking it.
- **Android SDK not found:** install `platforms;android-35` +
  `build-tools;35.0.0` under `%LOCALAPPDATA%\Android\Sdk` (or set
  `ANDROID_HOME`) and accept the sdkmanager licenses.
- **Update won't install over the old APK:** signing key mismatch —
  the keystore changed or is missing (debug fallback). Restore the
  original keystore from your private backup, or uninstall first
  (losing on-device data; export a backup beforehand).
- **App looks stale after redeploying the PWA:** bump the `CACHE` version in
  `www/sw.js` (see [Refreshing bundled assets](#refreshing-bundled-assets));
  the worker deletes superseded caches on activation.

## File map

| File | Purpose |
|---|---|
| `www/index.html`, `www/styles.css`, `www/app.js` | Mobile UI: bottom tab bar, cards, dialogs, generation flow |
| `www/core.js` | Port of desktop `app_core.py` (CSV, dates, countries, validation, AI ranking, letter cleanup) |
| `www/docx.js` | DOCX template filling in pure JavaScript (zip read/write) |
| `www/countries.js` | Country list, generated from desktop `app_core.py` (`tools/gen_countries.py`) — do not edit by hand |
| `www/assets/companies.csv`, `prompt.txt`, `template.docx` | Copies of the desktop `assets/` originals |
| `www/vendor/pdf.min.mjs`, `pdf.worker.min.mjs` | PDF.js, vendored for on-device CV extraction (`tools/vendor_pdfjs.mjs`) |
| `www/sw.js`, `www/manifest.webmanifest` | Offline cache (bump `CACHE` to invalidate) + install metadata |
| `capacitor.config.json` | App id (`app.jobtracker.android`), web dir, `allowMixedContent: false` |
| `android/app/src/main/java/app/jobtracker/android/MainActivity.java` | Registers the Downloader plugin before bridge creation |
| `android/app/src/main/java/app/jobtracker/android/DownloaderPlugin.java` | Native save-to-Downloads (MediaStore API 29+; app folder fallback pre-29) |
| `build-apk.ps1` | One-command signed release build (JDK/SDK/keystore discovery inside) |
| `serve.ps1` | LAN preview server for `www/` (port 8000, HTTP — UI trials only) |
| `android/` | Generated Capacitor project (`npx cap add android`); `app/src/main/assets/public/` is synced output |
| `tools/` | `gen_countries.py`, `gen_icons.py`, `vendor_pdfjs.mjs` |
| `tests/` | Node tests (`core.test.mjs`, `docx.test.mjs`, `security.test.mjs`) |

Personal data keys in on-device storage: `jt.jobs.v1` (applications),
`jt.person.v1` (details + intro profile), `jt.ai.v1` (AI settings
including API key), `jt.cv.v1` (extracted CV text + file name),
`jt.companies.v1` (imported companies list; shadows the bundled CSV
until cleared).
