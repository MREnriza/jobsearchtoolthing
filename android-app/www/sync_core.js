/*
 * Job Tracker sync core for Android (a port of
 * src/job_tracker_app/sync_core.py). Pure merge logic plus the
 * conversions between the canonical sync state and the store file
 * set (jobs.csv, person.json, ai_settings.json, cv.pdf), and the
 * base snapshot (kept in localStorage under "jt.sync.base").
 *
 * Loaded in the browser (global JT_SYNC, after core.js) and in Node
 * tests (CommonJS export). Shared behaviour must stay in sync with
 * the Python implementation and be covered by both test suites.
 */
(function (global) {
  "use strict";

  const JT = global.JT;
  const JOB_FIELDS = ["role", "company", "country", "status", "date"];
  const SYNC_STORE_FILES = ["jobs.csv", "person.json", "ai_settings.json", "cv.pdf"];
  const BASE_VERSION = 1;
  const BASE_KEY = "jt.sync.base";
  const ID_SEP = "\u0001";

  function normalizeRow(row) {
    if (row == null || typeof row !== "object") throw new Error("A job row must be an object.");
    const out = {};
    for (const key of JOB_FIELDS) out[key] = String(row[key] == null ? "" : row[key]);
    return out;
  }

  function rowIdentity(row) {
    const r = normalizeRow(row);
    return [JT.foldLoose(r.role), JT.foldLoose(r.company), String(r.date || "").trim()];
  }

  function rowKey(row) {
    return rowIdentity(row).join(ID_SEP);
  }

  function indexRows(rows) {
    const index = new Map();
    for (const row of rows || []) {
      index.set(rowKey(row), normalizeRow(row));
    }
    return index;
  }

  function equalRow(a, b) {
    if (a === undefined || b === undefined) return a === b;
    for (const field of JOB_FIELDS) {
      if (a[field] !== b[field]) return false;
    }
    return true;
  }

  function mergeJobs(base, local, remote) {
    const baseIndex = indexRows(base);
    const localIndex = indexRows(local);
    const remoteIndex = indexRows(remote);

    // Deterministic order: base order first, then local-only, then
    // remote-only keys (first occurrence wins).
    const order = [];
    for (const key of baseIndex.keys()) order.push(key);
    for (const key of localIndex.keys()) if (!baseIndex.has(key) && !order.includes(key)) order.push(key);
    for (const key of remoteIndex.keys()) if (!baseIndex.has(key) && !order.includes(key)) order.push(key);

    const merged = new Map();
    const conflicts = [];

    for (const key of order) {
      const baseRow = baseIndex.has(key) ? baseIndex.get(key) : undefined;
      const localRow = localIndex.has(key) ? localIndex.get(key) : undefined;
      const remoteRow = remoteIndex.has(key) ? remoteIndex.get(key) : undefined;

      if (baseRow === undefined) {
        if (localRow !== undefined && remoteRow !== undefined) {
          if (equalRow(localRow, remoteRow)) {
            merged.set(key, localRow);
          } else {
            conflicts.push({ type: "job_conflict", identity: key, local: localRow, remote: remoteRow });
            merged.set(key, localRow);
          }
        } else if (localRow !== undefined) {
          merged.set(key, localRow);
        } else if (remoteRow !== undefined) {
          merged.set(key, remoteRow);
        }
        continue;
      }

      if (equalRow(localRow, baseRow) && equalRow(remoteRow, baseRow)) {
        merged.set(key, baseRow);
      } else if (equalRow(localRow, baseRow)) {
        // Local unchanged: remote's version (or deletion) applies.
        if (remoteRow !== undefined) merged.set(key, remoteRow);
      } else if (equalRow(remoteRow, baseRow)) {
        // Remote unchanged: local's version (or deletion) applies.
        if (localRow !== undefined) merged.set(key, localRow);
      } else {
        // Both sides changed the row (or one deleted it).
        if (localRow === undefined && remoteRow === undefined) continue; // deleted on both sides
        if (localRow === undefined || remoteRow === undefined) {
          // Delete on one side vs. modification on the other.
          conflicts.push({ type: "job_conflict", identity: key, local: localRow, remote: remoteRow });
          merged.set(key, localRow !== undefined ? localRow : remoteRow);
          continue;
        }
        const row = Object.assign({}, baseRow);
        for (const field of JOB_FIELDS) {
          const baseValue = baseRow[field];
          const localValue = localRow[field];
          const remoteValue = remoteRow[field];
          if (localValue === baseValue && remoteValue !== baseValue) {
            row[field] = remoteValue;
          } else if (remoteValue === baseValue && localValue !== baseValue) {
            row[field] = localValue;
          } else if (localValue === remoteValue) {
            row[field] = localValue;
          } else {
            conflicts.push({ type: "job_field_conflict", identity: key, field: field,
              base: baseValue, local: localValue, remote: remoteValue });
            row[field] = localValue; // local wins; recorded
          }
        }
        merged.set(key, row);
      }
    }

    const rows = [];
    for (const key of order) if (merged.has(key)) rows.push(merged.get(key));
    return { rows, conflicts };
  }

  function equalValue(a, b) {
    if (a === b) return true;
    if (a == null || b == null) return false;
    if (a instanceof Uint8Array || b instanceof Uint8Array) {
      if (!(a instanceof Uint8Array) || !(b instanceof Uint8Array)) return false;
      if (a.length !== b.length) return false;
      for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
      return true;
    }
    if (typeof a !== "object" || typeof b !== "object") return false;
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    if (Array.isArray(a)) {
      if (a.length !== b.length) return false;
      for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
      return true;
    }
    const ka = Object.keys(a), kb = Object.keys(b);
    if (ka.length !== kb.length) return false;
    for (const k of ka) {
      if (!(k in b) || a[k] !== b[k]) return false;
    }
    return true;
  }

  function mergeValue(base, local, remote) {
    if (equalValue(local, base)) return { value: remote, conflict: null };
    if (equalValue(remote, base)) return { value: local, conflict: null };
    if (equalValue(local, remote)) return { value: local, conflict: null };
    return { value: local, conflict: { type: "conflict", base: base, local: local, remote: remote } };
  }

  function mergeStates(base, local, remote) {
    const jobsResult = mergeJobs(base.jobs || [], local.jobs || [], remote.jobs || []);
    const personResult = mergeValue(base.person || {}, local.person || {}, remote.person || {});
    const aiResult = mergeValue(base.ai || {}, local.ai || {}, remote.ai || {});
    const cvResult = mergeValue(base.cv || null, local.cv || null, remote.cv || null);
    const state = {
      jobs: jobsResult.rows,
      person: personResult.value,
      ai: aiResult.value,
      cv: cvResult.value,
    };
    const report = {
      job_conflicts: jobsResult.conflicts,
      person_conflict: !!personResult.conflict,
      ai_conflict: !!aiResult.conflict,
      cv_conflict: !!cvResult.conflict,
    };
    return { state, report };
  }

  // ------------------------------------------------------- state <-> store files

  function jsonBytes(value) {
    return new TextEncoder().encode(JSON.stringify(value, null, 2) + "\n");
  }

  function stateToStoreFiles(state) {
    const files = {};
    files["jobs.csv"] = new TextEncoder().encode("\ufeff" + JT.applicationsToCsv(state.jobs || []));
    files["person.json"] = jsonBytes(state.person || {});
    files["ai_settings.json"] = jsonBytes(state.ai || {});
    if (state.cv != null) files["cv.pdf"] = state.cv;
    return files;
  }

  function storeFilesToState(files) {
    const state = { jobs: [], person: {}, ai: {}, cv: null };
    if (files["jobs.csv"]) {
      let text = new TextDecoder().decode(files["jobs.csv"]);
      if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
      const parsed = JT.readApplicationsText(text, "");
      state.jobs = parsed.rows || [];
    }
    if (files["person.json"]) {
      state.person = JSON.parse(new TextDecoder().decode(files["person.json"]));
    }
    if (files["ai_settings.json"]) {
      state.ai = JSON.parse(new TextDecoder().decode(files["ai_settings.json"]));
    }
    if (files["cv.pdf"]) {
      state.cv = files["cv.pdf"];
    }
    return state;
  }

  // ------------------------------------------------------- base snapshot (localStorage)

  function bytesToBase64(bytes) {
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, Array.from(bytes.subarray(i, i + chunk)));
    }
    return btoa(binary);
  }

  function base64ToBytes(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i) & 0xff;
    return bytes;
  }

  function emptyState() {
    return { jobs: [], person: {}, ai: {}, cv: null };
  }

  function saveBase(state) {
    const data = {
      version: BASE_VERSION,
      jobs: state.jobs || [],
      person: state.person || {},
      ai: state.ai || {},
      cv: state.cv != null ? bytesToBase64(state.cv) : null,
    };
    try {
      global.localStorage.setItem(BASE_KEY, JSON.stringify(data));
      return true;
    } catch (e) {
      return false;
    }
  }

  function loadBase() {
    try {
      const raw = global.localStorage.getItem(BASE_KEY);
      if (raw == null) return null;
      const data = JSON.parse(raw);
      if (!data || data.version !== BASE_VERSION) return null;
      return {
        jobs: data.jobs || [],
        person: data.person || {},
        ai: data.ai || {},
        cv: data.cv ? base64ToBytes(data.cv) : null,
      };
    } catch (e) {
      return null;
    }
  }

  const api = {
    JOB_FIELDS, SYNC_STORE_FILES, BASE_VERSION,
    normalizeRow, rowIdentity, rowKey, indexRows,
    mergeJobs, mergeValue, mergeStates,
    emptyState,
    stateToStoreFiles, storeFilesToState,
    saveBase, loadBase,
  };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else global.JT_SYNC = api;
})(typeof window !== "undefined" ? window : globalThis);
