/*
 * Job Tracker sync orchestrator for Android (a port of
 * src/job_tracker_app/sync.py). Reads/writes the same store files
 * as app.js (jt.jobs.v1, jt.person.v1, jt.ai.v1, jt.cv.v1) plus a
 * localStorage base snapshot (jt.sync.base, see sync_core.js).
 * Exposes window.runSync for the "Sync" button.
 *
 * The CV is synced as the PDF bytes (cv.pdf in the store); on the
 * Android side the PDF text is extracted with the vendored pdf.js
 * and stored in jt.cv.v1.
 */
(function (global) {
  "use strict";

  const JT = global.JT;
  const JT_SYNC = global.JT_SYNC;
  const JT_SYNC_API = global.JT_SYNC_API;

  const STORE_KEYS = {
    jobs: "jt.jobs.v1",
    person: "jt.person.v1",
    ai: "jt.ai.v1",
    cv: "jt.cv.v1",
  };
  const CONFIG_KEY = "jt.sync.config";

  function loadConfig() {
    try {
      const raw = localStorage.getItem(CONFIG_KEY);
      if (raw) return JSON.parse(raw);
    } catch (e) { /* ignore */ }
    return { repo: "MREnriza/jobtrackerprivate", token: "" };
  }

  function saveConfig(config) {
    localStorage.setItem(CONFIG_KEY, JSON.stringify(config));
  }

  function normalizeRow(row) {
    if (!row || typeof row !== "object") return null;
    return {
      role: String(row.role || ""),
      company: String(row.company || ""),
      country: String(row.country || ""),
      status: String(row.status || "Applied"),
      date: String(row.date || ""),
    };
  }

  function readLocalState() {
    let jobs = [];
    try {
      const raw = localStorage.getItem(STORE_KEYS.jobs);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) jobs = parsed.map(normalizeRow).filter(Boolean);
      }
    } catch (e) { /* ignore */ }
    let personFlat = {};
    try {
      const raw = localStorage.getItem(STORE_KEYS.person);
      if (raw) {
        const p = JSON.parse(raw);
        personFlat = Object.assign(
          JT.normalizeUserDetails(p.details || {}),
          JT.normalizeIntroProfile(p.intro || {}),
        );
      }
    } catch (e) { /* ignore */ }
    let ai = Object.assign({}, JT.DEFAULT_AI_CONFIG);
    try {
      const raw = localStorage.getItem(STORE_KEYS.ai);
      if (raw) ai = Object.assign({}, ai, JSON.parse(raw));
    } catch (e) { /* ignore */ }
    return { jobs: jobs, person: personFlat, ai: ai, cv: null };
  }

  function applyStateToLocal(state) {
    // Jobs.
    try { localStorage.setItem(STORE_KEYS.jobs, JSON.stringify(state.jobs || [])); } catch (e) { /* ignore */ }
    // Person: back to { details, intro }.
    const person = state.person || {};
    const details = {};
    for (const [key] of JT.USER_DETAIL_FIELDS) details[key] = String(person[key] || "");
    const intro = {};
    for (const [key] of JT.INTRO_PROFILE_FIELDS) intro[key] = String(person[key] || "");
    try { localStorage.setItem(STORE_KEYS.person, JSON.stringify({ details: details, intro: intro })); } catch (e) { /* ignore */ }
    // AI.
    try { localStorage.setItem(STORE_KEYS.ai, JSON.stringify(state.ai || {})); } catch (e) { /* ignore */ }
    // CV: the canonical state carries the PDF bytes; extract the
    // text and store it in jt.cv.v1 (the app's CV representation).
    // (The Android keeps its CV text when the synced state has none.)
    if (state.cv != null) applyCv(state.cv);
  }
  function applyCv(cvBytes) {
    try { localStorage.removeItem(STORE_KEYS.cv); } catch (e) { /* ignore */ }
    if (!cvBytes) return;
    extractPdfText(cvBytes).then((text) => {
      if (!text) return;
      try {
        localStorage.setItem(STORE_KEYS.cv, JSON.stringify({ name: "cv.pdf", text: text }));
      } catch (e) { /* ignore */ }
      global.dispatchEvent(new CustomEvent("jt:sync-applied"));
    }).catch(() => {
      // CV text could not be extracted (scanned PDF etc.); leave the
      // device's CV as-is and let the user import the PDF again.
    });
  }

  // Extract selectable text from a PDF using the vendored pdf.js.
  async function extractPdfText(bytes) {
    const pdfjs = await import("./vendor/pdf.min.mjs");
    // sync.js is a module, but keep the base resolution simple and
    // portable (works for the PWA and the Capacitor web dir).
    pdfjs.GlobalWorkerOptions.workerSrc = new URL("./vendor/pdf.worker.min.mjs", document.baseURI).href;
    const data = bytes;
    let doc;
    try {
      doc = await pdfjs.getDocument({ data: data }).promise;
    } catch (err) {
      if (err && (err.name === "PasswordException" || /password/i.test(err.message || ""))) {
        throw new Error("This CV PDF is password-protected.");
      }
      throw err;
    }
    const pages = [];
    for (let p = 1; p <= doc.numPages; p++) {
      const page = await doc.getPage(p);
      const content = await page.getTextContent();
      let pageText = "";
      let lastY = null;
      for (const item of content.items) {
        if (typeof item.str !== "string") continue;
        const y = item.transform ? item.transform[5] : null;
        if (lastY !== null && y !== null && Math.abs(y - lastY) > 2) pageText += "\n";
        else if (pageText && !pageText.endsWith("\n") && !pageText.endsWith(" ")) pageText += " ";
        pageText += item.str;
        if (y !== null) lastY = y;
      }
      pages.push(pageText);
    }
    let text = pages.join("\n");
    // Collapse whitespace like the app's CV import does.
    text = String(text || "").replace(/\s+/g, " ").trim();
    return text;
  }

  async function fetchRemoteFiles(client) {
    const files = {};
    for (const name of JT_SYNC.SYNC_STORE_FILES) {
      const result = await client.getFile(name);
      if (result) files[name] = result.data;
    }
    return files;
  }

  async function pushFiles(client, files) {
    for (const name of JT_SYNC.SYNC_STORE_FILES) {
      const existing = await client.getFile(name);
      if (Object.prototype.hasOwnProperty.call(files, name)) {
        const data = files[name];
        if (existing) {
          // Skip identical files so a no-change sync makes no commits.
          if (sameBytes(existing.data, data)) continue;
          await client.putFile(name, data, existing.sha, "Sync " + name);
        } else {
          await client.putFile(name, data, undefined, "Sync " + name);
        }
      } else if (existing) {
        await client.deleteFile(name, existing.sha);
      }
    }
  }

  function sameBytes(a, b) {
    if (a === b) return true;
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
    return true;
  }

  // First-run configuration prompt (repo + token).
  function ensureConfig() {
    let config = loadConfig();
    if (config.token) return config;
    const repo = window.prompt(
      "Sync repository (e.g. MREnriza/jobtrackerprivate):",
      config.repo || "MREnriza/jobtrackerprivate",
    );
    if (repo == null) return null;
    const token = window.prompt(
      "Personal access token (fine-grained, Contents read/write on the private repo):",
    );
    if (token == null || !token) return null;
    config = { repo: repo.trim() || config.repo, token: token };
    saveConfig(config);
    return config;
  }

  let running = null;
  function runSync() {
    // Single-flight: an auto-sync and a button press share one run.
    if (running) return running;
    running = doRunSync().finally(() => { running = null; });
    return running;
  }

  async function doRunSync() {
    const config = ensureConfig();
    if (!config) throw new Error("Sync cancelled.");
    if (!config.token) {
      throw new Error("Sync is not configured. Set the repository and token.");
    }
    const client = new JT_SYNC_API.GitHubClient(config.repo, config.token);

    const base = JT_SYNC.loadBase() || JT_SYNC.emptyState();
    const local = readLocalState();
    // The phone keeps CV text, not the PDF bytes, so it has nothing to
    // compare: treat the CV as unchanged instead of a deletion (which
    // would remove the shared CV from the repo and other devices).
    if (local.cv == null && base.cv != null) local.cv = base.cv;

    const remoteFiles = await fetchRemoteFiles(client);
    const remote = Object.keys(remoteFiles).length
      ? JT_SYNC.storeFilesToState(remoteFiles)
      : JT_SYNC.emptyState();

    const { state: merged, report } = JT_SYNC.mergeStates(base, local, remote);
    const files = JT_SYNC.stateToStoreFiles(merged);
    await pushFiles(client, files);
    const applied = !JT_SYNC.statesEqual(merged, local);
    if (applied) {
      applyStateToLocal(merged);
      global.dispatchEvent(new CustomEvent("jt:sync-applied"));
    }
    if (!JT_SYNC.statesEqual(base, merged)) JT_SYNC.saveBase(merged);
    report.applied = applied;
    return report;
  }

  // Auto-sync: on return to the app and every minute while visible.
  // Never prompts for credentials, stays silent on failure, and skips
  // while a dialog is open so unsaved form input is not reloaded away.
  function autoSync() {
    if (typeof document !== "undefined" &&
        (document.hidden || document.querySelector("dialog[open]"))) {
      return Promise.resolve(null);
    }
    if (!loadConfig().token) return Promise.resolve(null);
    return runSync().catch(() => null);
  }

  if (typeof document !== "undefined") {
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) autoSync();
    });
    setInterval(autoSync, 60000);
  }
  global.autoSync = autoSync;

  // Exposed for the "Sync" button.
  global.runSync = runSync;

  const api = { loadConfig, saveConfig, readLocalState, applyStateToLocal, runSync, autoSync };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
