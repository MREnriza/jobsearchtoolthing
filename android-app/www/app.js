/* Job Tracker Android app logic (module script; JT + JT_DOCX are globals
 * from core.js/docx.js, loaded by index.html before this file).
 *
 * All personal data stays on-device in localStorage:
 *   jt.jobs.v1    applications (array of row objects)
 *   jt.person.v1  { details, intro } contact + introduction profile
 *   jt.ai.v1      AI settings incl. API key (sent only to that provider)
 *   jt.cv.v1      { name, text } extracted CV text
 *   jt.companies.v1  imported companies list (shadows assets/companies.csv)
 * There is no server or sync; files move only via explicit
 * Export/Import CSV and Backup/Restore user actions. All user-derived
 * text is rendered with textContent/createElement (no innerHTML sinks).
 */
const JT = window.JT;
const JT_DOCX = window.JT_DOCX;
const el = (id) => document.getElementById(id);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July",
  "August", "September", "October", "November", "December"];
const DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

// ------------------------------------------------------------------ storage
const store = {
  get(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw == null ? fallback : JSON.parse(raw);
    } catch (e) { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); return true; }
    catch (e) {
      toast("Could not save on this device (storage full or blocked). Changes stay in memory for now.", true);
      return false;
    }
  },
  remove(key) { try { localStorage.removeItem(key); } catch (e) { /* ignore */ } },
};

let jobs = store.get("jt.jobs.v1", []);
if (!Array.isArray(jobs)) jobs = [];
let person = store.get("jt.person.v1", null) || { details: {}, intro: {} };
person.details = JT.normalizeUserDetails(person.details || {});
person.intro = JT.normalizeIntroProfile(person.intro || {});
let aiCfg = Object.assign({}, JT.DEFAULT_AI_CONFIG, store.get("jt.ai.v1", {}));
let cv = store.get("jt.cv.v1", null);
if (cv && (typeof cv.text !== "string" || !cv.text)) cv = null;

const undoStack = [];
const redoStack = [];
let generating = false;
let lastDocx = null;
let promptCache = null;
let templateCache = null;

// ------------------------------------------------------------------ toast
let toastTimer = null;
function toast(message, isError) {
  const t = el("toast");
  t.textContent = message;
  t.classList.toggle("error", !!isError);
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, isError ? 8000 : 4000);
}
el("toast").addEventListener("click", () => { el("toast").hidden = true; });

// ------------------------------------------------------------------ confirm dialog
let confirmResolve = null;
function confirmAction(title, message, okText) {
  return new Promise((resolve) => {
    confirmResolve = resolve;
    el("confirm-title").textContent = title;
    el("confirm-message").textContent = message;
    el("confirm-ok").textContent = okText || "OK";
    const d = el("confirm-dialog");
    if (!d.open) d.showModal();
  });
}
el("confirm-ok").addEventListener("click", () => { el("confirm-dialog").close(); if (confirmResolve) confirmResolve(true); });
el("confirm-cancel").addEventListener("click", () => { el("confirm-dialog").close(); if (confirmResolve) confirmResolve(false); });
el("confirm-dialog").addEventListener("cancel", () => { if (confirmResolve) confirmResolve(false); });

// ------------------------------------------------------------------ tabs
document.querySelectorAll(".tabbar-btn").forEach((btn) => {
  btn.addEventListener("click", () => showTab(btn.dataset.tab));
});
function showTab(name) {
  document.querySelectorAll(".tabbar-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  for (const tab of ["jobs", "companies", "cover"]) el(`tab-${tab}`).hidden = tab !== name;
  window.scrollTo(0, 0);
}

// ------------------------------------------------------------------ history
function pushHistory() {
  undoStack.push(JSON.stringify(jobs));
  if (undoStack.length > 100) undoStack.shift();
  redoStack.length = 0;
  updateHistoryButtons();
}
function updateHistoryButtons() {
  el("undo-btn").disabled = !undoStack.length;
  el("redo-btn").disabled = !redoStack.length;
}
el("undo-btn").addEventListener("click", () => {
  if (!undoStack.length) return;
  redoStack.push(JSON.stringify(jobs));
  jobs = JSON.parse(undoStack.pop());
  saveJobs(); renderJobs(); updateHistoryButtons();
  toast("Undone.");
});
el("redo-btn").addEventListener("click", () => {
  if (!redoStack.length) return;
  undoStack.push(JSON.stringify(jobs));
  jobs = JSON.parse(redoStack.pop());
  saveJobs(); renderJobs(); updateHistoryButtons();
  toast("Redone.");
});
function saveJobs() {
  store.set("jt.jobs.v1", jobs);
  refreshSuggestions();
  const blanks = jobs.filter((r) => !String(r.country || "").trim()).length;
  const w = el("jobs-warning");
  if (blanks) {
    w.hidden = false;
    w.textContent = `${blanks} application(s) have no country yet — tap Edit on a card to fill it in.`;
  } else w.hidden = true;
}

// ------------------------------------------------------------------ suggestions & selects
function distinctValues(key) {
  const counts = new Map();
  for (const r of jobs) {
    const v = String(r[key] || "").trim();
    if (v) counts.set(v, (counts.get(v) || 0) + 1);
  }
  return counts;
}
function refreshSuggestions() {
  const compList = el("company-suggestions");
  compList.textContent = "";
  const companies = [...distinctValues("company").entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  for (const [name] of companies) {
    const o = document.createElement("option");
    o.value = name;
    compList.appendChild(o);
  }
  const countryList = el("country-suggestions");
  if (!countryList.children.length) {
    for (const c of JT.COUNTRIES) {
      const o = document.createElement("option");
      o.value = c;
      countryList.appendChild(o);
    }
  }
  const statusList = el("status-suggestions");
  statusList.textContent = "";
  const statuses = new Set([...JT.DEFAULT_STATUSES, ...distinctValues("status").keys()]);
  for (const s of statuses) {
    const o = document.createElement("option");
    o.value = s;
    statusList.appendChild(o);
  }
  // Status filter options: All + builtins + customs present.
  const filter = el("job-status-filter");
  const current = filter.value || "All";
  const all = ["All", ...new Set([...JT.DEFAULT_STATUSES, ...distinctValues("status").keys()])];
  filter.textContent = "";
  for (const s of all) {
    const o = document.createElement("option");
    o.value = s;
    o.textContent = s === "All" ? "All statuses" : s;
    filter.appendChild(o);
  }
  filter.value = all.includes(current) ? current : "All";
}
function fillStatusSelect(select) {
  select.textContent = "";
  for (const s of JT.DEFAULT_STATUSES) {
    const o = document.createElement("option");
    o.value = s;
    o.textContent = s;
    select.appendChild(o);
  }
  select.value = "Applied";
}
fillStatusSelect(el("add-status"));

// ------------------------------------------------------------------ jobs
function normalizeRowValues(role, company, country) {
  const cleanCompany = JT.matchExistingSpelling(company.trim(), [...distinctValues("company").keys()]);
  let cleanCountry = JT.canonicalCountry(country.trim());
  cleanCountry = JT.matchExistingSpelling(cleanCountry, [...distinctValues("country").keys()]);
  return { role: role.trim(), company: cleanCompany, country: cleanCountry };
}

el("add-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const role = el("add-role").value, company = el("add-company").value, country = el("add-country").value;
  if (!role.trim() || !company.trim() || !country.trim()) {
    toast("Job Role, Company and Country are all required.", true);
    return;
  }
  const v = normalizeRowValues(role, company, country);
  pushHistory();
  jobs.push({ ...v, status: el("add-status").value || "Applied", date: JT.nowStr() });
  saveJobs(); renderJobs();
  el("add-role").value = ""; el("add-company").value = ""; el("add-country").value = "";
  el("add-role").focus();
  toast(`Added ${v.role} at ${v.company}.`);
});

function filteredJobs() {
  const q = JT.foldLoose(el("job-search").value);
  const statusFilter = el("job-status-filter").value || "All";
  const sort = el("job-sort").value;
  const rows = jobs.map((r, idx) => ({ r, idx })).filter(({ r }) => {
    if (statusFilter !== "All" && r.status !== statusFilter) return false;
    if (!q) return true;
    const hay = JT.foldLoose([r.role, r.company, r.country, r.status, r.date].join(" "));
    return hay.includes(q);
  });
  const dateKey = (r) => { const d = JT.parseDate(r.date); return d ? d.getTime() : -Infinity; };
  rows.sort((a, b) => {
    if (sort === "date-asc") return dateKey(a.r) - dateKey(b.r) || a.idx - b.idx;
    if (sort === "company-asc") return JT.foldLoose(a.r.company).localeCompare(JT.foldLoose(b.r.company)) || a.idx - b.idx;
    if (sort === "role-asc") return JT.foldLoose(a.r.role).localeCompare(JT.foldLoose(b.r.role)) || a.idx - b.idx;
    if (sort === "status-asc") return String(a.r.status).localeCompare(String(b.r.status)) || a.idx - b.idx;
    return dateKey(b.r) - dateKey(a.r) || a.idx - b.idx; // date-desc (default)
  });
  return rows;
}

function h(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function renderJobs() {
  const list = el("job-list");
  list.textContent = "";
  const rows = filteredJobs();
  el("jobs-empty").hidden = jobs.length > 0;
  el("jobs-heading").textContent = `Applications${jobs.length ? ` (${jobs.length})` : ""}`;
  el("jobs-count").textContent = jobs.length
    ? (rows.length === jobs.length ? `${jobs.length} total` : `${rows.length} of ${jobs.length} shown`)
    : "";
  for (const { r, idx } of rows) {
    const tagName = JT.statusTagName(r.status);
    const li = h("li", `job-card${tagName ? " border-" + tagName : ""}`);
    li.appendChild(h("div", "role", r.role || "(no role)"));
    const meta = [];
    if (r.company) meta.push(r.company);
    if (r.country) meta.push(r.country);
    if (r.date) meta.push(r.date);
    li.appendChild(h("div", "meta", meta.join(" · ")));
    if (r.status) li.appendChild(h("span", `chip st-${tagName || "custom"}`, r.status));

    const editForm = buildEditForm(r, idx, li);
    const actions = h("div", "actions");
    const editBtn = h("button", "btn small", "✎ Edit");
    editBtn.type = "button";
    editBtn.addEventListener("click", () => {
      const open = editForm.hidden;
      editForm.hidden = !open;
      if (open) editForm.querySelector("input").focus();
    });
    const delBtn = h("button", "btn small danger", "🗑 Delete");
    delBtn.type = "button";
    delBtn.addEventListener("click", async () => {
      const ok = await confirmAction("Delete application?",
        `Delete “${r.role}” at ${r.company}? You can undo this right after.`, "Delete");
      if (!ok) return;
      pushHistory();
      jobs.splice(idx, 1);
      saveJobs(); renderJobs();
      toast("Deleted. Tap Undo to bring it back.");
    });
    actions.append(editBtn, delBtn);
    li.append(actions, editForm);
    list.appendChild(li);
  }
}

function buildEditForm(r, idx, li) {
  const form = h("div", "edit-form");
  form.hidden = true;
  const fields = {};
  for (const [key, label] of [["role", "Job Role"], ["company", "Company"], ["country", "Country"], ["status", "Status"], ["date", "Date Applied"]]) {
    const lab = h("label", null, label);
    const input = document.createElement("input");
    input.type = "text";
    input.value = r[key] || "";
    if (key === "company") input.setAttribute("list", "company-suggestions");
    if (key === "country") input.setAttribute("list", "country-suggestions");
    if (key === "status") input.setAttribute("list", "status-suggestions");
    if (key === "date") input.placeholder = "YYYY-MM-DD HH:MM:SS";
    lab.appendChild(input);
    form.appendChild(lab);
    fields[key] = input;
  }
  const actions = h("div", "actions");
  const saveBtn = h("button", "btn small primary", "Save");
  saveBtn.type = "button";
  const cancelBtn = h("button", "btn small", "Cancel");
  cancelBtn.type = "button";
  cancelBtn.addEventListener("click", () => { form.hidden = true; });
  saveBtn.addEventListener("click", () => {
    const role = fields.role.value, company = fields.company.value,
      country = fields.country.value, status = fields.status.value.trim(), dateRaw = fields.date.value.trim();
    if (!role.trim() || !done(company) || !country.trim() || !status) {
      toast("Job Role, Company, Country and Status can't be empty.", true);
      return;
    }
    function done(v) { return v && v.trim(); }
    let date = dateRaw;
    if (dateRaw) {
      const parsed = JT.parseDate(dateRaw);
      if (!parsed) { toast("That date can't be read. Use YYYY-MM-DD HH:MM:SS.", true); return; }
      date = JT.formatDateStr(parsed);
    } else {
      toast("Date Applied can't be empty.", true);
      return;
    }
    const v = normalizeRowValues(role, company, country);
    const updated = { ...v, status, date };
    if (JSON.stringify(updated) === JSON.stringify(jobs[idx])) { form.hidden = true; return; }
    pushHistory();
    jobs[idx] = updated;
    saveJobs(); renderJobs();
    toast("Saved.");
  });
  actions.append(saveBtn, cancelBtn);
  form.appendChild(actions);
  return form;
}

el("job-search").addEventListener("input", renderJobs);
el("job-status-filter").addEventListener("change", renderJobs);
el("job-sort").addEventListener("change", renderJobs);

// ------------------------------------------------------------------ CSV import/export + backup
async function downloadBytes(bytes, filename, mime) {
  const type = mime || "application/octet-stream";
  // In the Capacitor APK a WebView blob <a download> click is a no-op
  // (no download listener), so route saves through the native
  // Downloader plugin into the device Download folder. Browsers/PWA
  // (no window.Capacitor plugin) keep the classic blob-anchor path.
  const downloader = window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.Downloader;
  if (downloader && downloader.saveToDownloads) {
    try {
      const buf = bytes instanceof Blob ? new Uint8Array(await bytes.arrayBuffer())
        : bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
      let binary = "";
      for (let i = 0; i < buf.length; i += 0x8000) {
        binary += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
      }
      await downloader.saveToDownloads({ filename, dataBase64: btoa(binary), mime: type });
      return true;
    } catch (e) { /* fall through to the blob-anchor download below */ }
  }
  const blob = bytes instanceof Blob ? bytes : new Blob([bytes], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
  return false;
}
function exportJobsCsv(withBackupName) {
  const csv = "\ufeff" + JT.applicationsToCsv(jobs);
  downloadBytes(new TextEncoder().encode(csv), withBackupName || "job_tracker.csv", "text/csv;charset=utf-8");
}
el("export-csv-btn").addEventListener("click", () => {
  if (!jobs.length) { toast("No applications to export yet.", true); return; }
  exportJobsCsv();
  toast(`Exported ${jobs.length} application(s) as job_tracker.csv — the same format the desktop app uses.`);
});
el("import-csv-btn").addEventListener("click", () => el("import-csv-input").click());

let pendingImport = null;
el("import-csv-input").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    const text = JT.decodeTextBytes(new Uint8Array(await file.arrayBuffer()));
    const { rows, badDates } = JT.readApplicationsText(text, JT.nowStr());
    if (!rows.length) { toast("That CSV has no application rows.", true); return; }
    pendingImport = rows;
    const blanks = rows.filter((r) => !r.country).length;
    let msg = `Found ${rows.length} application(s) in ${file.name}.`;
    if (blanks) msg += `\n${blanks} row(s) have no country — you can fill those in after importing.`;
    if (badDates) msg += `\n${badDates} date(s) were not recognised and were kept as-is.`;
    el("import-message").textContent = msg;
    el("import-dialog").showModal();
  } catch (err) {
    toast(err.message, true);
  }
});
function closeImportDialog() {
  const d = el("import-dialog");
  if (d.open) d.close();
  pendingImport = null;
}
el("import-cancel").addEventListener("click", closeImportDialog);
el("import-add").addEventListener("click", () => {
  if (!pendingImport) return closeImportDialog();
  const merged = JT.mergeImported(jobs, pendingImport, "add");
  if (merged.added) {
    pushHistory();
    jobs = merged.rows;
    saveJobs(); renderJobs();
    toast(`Imported ${merged.added} new application(s)${merged.skipped ? `, skipped ${merged.skipped} duplicate(s)` : ""}.`);
  } else {
    toast("Everything in that file is already here — nothing added.", true);
  }
  closeImportDialog();
});
el("import-replace").addEventListener("click", async () => {
  if (!pendingImport) return closeImportDialog();
  const ok = await confirmAction("Replace all applications?",
    "Your current list will be replaced by the imported file. A backup CSV of the current list downloads first.", "Replace all");
  if (!ok) return;
  if (jobs.length) exportJobsCsv(`job_tracker_backup_before_import.csv`);
  pushHistory();
  const merged = JT.mergeImported(jobs, pendingImport, "replace");
  jobs = merged.rows;
  saveJobs(); renderJobs();
  toast(`Replaced with ${merged.added} application(s). Undo is available if that was a mistake.`);
  closeImportDialog();
});

el("backup-btn").addEventListener("click", () => {
  const data = { app: "job-tracker-android", version: 1, exportedAt: new Date().toISOString(), jobs, person, ai: aiCfg, cv };
  downloadBytes(new TextEncoder().encode(JSON.stringify(data, null, 2)), "job-tracker-backup.json", "application/json");
  toast("Backup downloaded. It includes your API key and CV text — store it somewhere safe.");
});
el("restore-btn").addEventListener("click", () => el("restore-input").click());
el("restore-input").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  let data;
  try { data = JSON.parse(await file.text()); }
  catch (err) { toast("That backup file is not valid JSON.", true); return; }
  if (!data || !Array.isArray(data.jobs)) { toast("That file doesn't look like a Job Tracker backup.", true); return; }
  const ok = await confirmAction("Restore backup?",
    "This replaces the applications, details, AI settings and CV currently on this phone.", "Restore");
  if (!ok) return;
  pushHistory();
  jobs = data.jobs.filter((r) => r && typeof r === "object");
  if (data.person) {
    person = {
      details: JT.normalizeUserDetails(data.person.details || {}),
      intro: JT.normalizeIntroProfile(data.person.intro || {}),
    };
    store.set("jt.person.v1", person);
    initPersonForms();
  }
  if (data.ai) { aiCfg = Object.assign({}, JT.DEFAULT_AI_CONFIG, data.ai); store.set("jt.ai.v1", aiCfg); initAiForm(); }
  cv = data.cv && data.cv.text ? data.cv : null;
  if (cv) store.set("jt.cv.v1", cv); else store.remove("jt.cv.v1");
  renderCv();
  saveJobs(); renderJobs(); updateChecklist();
  toast("Backup restored.");
});

// ------------------------------------------------------------------ companies
let companies = [];
let companiesError = null;
let companiesImported = false;
const openSectors = new Set();
const cityFilter = new Set(); // folded city keys checked in the city filter

function updateCityFilterSummary() {
  const n = cityFilter.size;
  el("company-city-count").textContent = n ? `(${n} selected)` : "";
}
// Drop checked cities that are no longer in the list (e.g. after an import)
// so the filter can never hide every company by accident.
function syncCityFilter() {
  const valid = new Set(JT.companyCityOptions(companies).map(([key]) => key));
  for (const key of [...cityFilter]) if (!valid.has(key)) cityFilter.delete(key);
  updateCityFilterSummary();
  renderCityFilter();
}
function renderCityFilter() {
  const details = el("company-city-filter");
  const wrap = el("company-city-list");
  wrap.textContent = "";
  if (!details.open) return; // the 600-city checklist is built only when opened
  const needle = JT.foldLoose(el("company-city-search").value);
  for (const [key, name] of JT.companyCityOptions(companies)) {
    if (needle && !JT.foldLoose(name).includes(needle)) continue;
    const label = h("label", "city-option");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = cityFilter.has(key);
    box.addEventListener("change", () => {
      if (box.checked) cityFilter.add(key); else cityFilter.delete(key);
      updateCityFilterSummary();
      renderCompanies();
    });
    label.append(box, document.createTextNode(name));
    wrap.appendChild(label);
  }
  if (!wrap.children.length) wrap.appendChild(h("p", "muted", "No cities match."));
}
el("company-city-filter").addEventListener("toggle", renderCityFilter);
el("company-city-search").addEventListener("input", renderCityFilter);
el("company-city-clear").addEventListener("click", () => {
  cityFilter.clear();
  updateCityFilterSummary();
  renderCityFilter();
  renderCompanies();
});

async function loadCompanies() {
  // An imported list is stored on-device and shadows the bundled asset,
  // so it survives reloads (and works offline in the APK).
  const saved = store.get("jt.companies.v1", null);
  if (Array.isArray(saved)) {
    companies = JT.mergeCompanies([], saved, "replace").rows;
    companiesImported = true;
    syncCityFilter();
    renderCompanies();
    return;
  }
  try {
    const resp = await fetch("assets/companies.csv");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const text = await resp.text();
    companies = JT.readCompaniesText(text);
    syncCityFilter();
    renderCompanies();
  } catch (err) {
    companiesError = `Could not load the companies list: ${err.message}`;
    el("companies-error").textContent = companiesError;
    el("companies-error").hidden = false;
    el("companies-status").textContent = "";
  }
}
function saveCompanies() {
  companiesImported = true;
  companiesError = null;
  const err = el("companies-error");
  err.textContent = "";
  err.hidden = true;
  store.set("jt.companies.v1", companies);
}
function sectorGroups() {
  const q = JT.foldLoose(el("company-search").value);
  const groups = new Map();
  for (const c of companies) {
    if (q) {
      const hay = JT.foldLoose(`${c.company} ${c.sector} ${c.entity} ${c.kvk} ${c.city || ""}`);
      if (!hay.includes(q)) continue;
    }
    if (cityFilter.size &&
        !JT.companyCities(c).some((city) => cityFilter.has(JT.foldLoose(city)))) continue;
    if (!groups.has(c.sector)) groups.set(c.sector, []);
    groups.get(c.sector).push(c);
  }
  return groups;
}
function renderCompanies() {
  const wrap = el("companies-list");
  wrap.textContent = "";
  const groups = sectorGroups();
  const searching = !!el("company-search").value.trim() || cityFilter.size > 0;
  const total = companies.length;
  const shown = [...groups.values()].reduce((n, rows) => n + rows.length, 0);
  el("companies-status").textContent = total
    ? (searching ? `${shown} of ${total} companies · ${groups.size} sector(s)` : `${total} companies · ${groups.size} sectors${companiesImported ? " · imported" : ""}`)
    : (companiesImported ? "No companies in the imported list." : "Loading companies…");
  for (const [sector, rows] of groups) {
    const open = searching || openSectors.has(sector);
    const box = h("div", "sector");
    const head = h("button", null, null);
    head.type = "button";
    const nameSpan = h("span", null, `${open ? "▾" : "▸"} ${sector}`);
    const countSpan = h("span", "count", `${rows.length}`);
    head.append(nameSpan, countSpan);
    head.addEventListener("click", () => {
      if (openSectors.has(sector)) openSectors.delete(sector); else openSectors.add(sector);
      renderCompanies();
    });
    box.appendChild(head);
    if (open) {
      const cards = h("div", "cards");
      for (const c of rows) {
        const card = h("button", "company-card");
        card.type = "button";
        card.appendChild(h("span", "name", c.company));
        const sub = [];
        if (c.entity) sub.push(c.entity);
        sub.push(c.kvk ? `KVK ${c.kvk}` : "KVK —");
        const cities = JT.companyCities(c);
        if (cities.length) sub.push(`City: ${cities.join(", ")}`);
        card.appendChild(h("span", "sub", sub.join(" · ")));
        card.addEventListener("click", () => {
          window.open(`https://www.google.com/search?q=${encodeURIComponent(c.company + " NL careers")}`, "_blank", "noopener");
        });
        cards.appendChild(card);
      }
      box.appendChild(cards);
    }
    wrap.appendChild(box);
  }
  if (!wrap.children.length && total) {
    wrap.appendChild(h("p", "muted", "No companies match your search."));
  }
}
el("company-search").addEventListener("input", renderCompanies);
el("companies-expand").addEventListener("click", () => {
  for (const sector of sectorGroups().keys()) openSectors.add(sector);
  renderCompanies();
});
el("companies-collapse").addEventListener("click", () => { openSectors.clear(); renderCompanies(); });

// Import / export (the Android "reveal" equivalent saves to Downloads).
el("companies-reveal-btn").addEventListener("click", () => {
  if (!companies.length) { toast("No companies to export.", true); return; }
  downloadBytes(new TextEncoder().encode("\ufeff" + JT.companiesToCsv(companies)), "companies.csv", "text/csv;charset=utf-8");
  toast("Saved companies.csv — open it from your Downloads folder (Files app on Android).");
});
el("companies-import-btn").addEventListener("click", () => el("companies-import-input").click());

let pendingCompaniesImport = null;
el("companies-import-input").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    const text = JT.decodeTextBytes(new Uint8Array(await file.arrayBuffer()));
    const rows = JT.readCompaniesText(text);
    if (!rows.length) { toast("That CSV has no companies.", true); return; }
    pendingCompaniesImport = rows;
    el("companies-import-message").textContent =
      `Found ${rows.length} compan${rows.length === 1 ? "y" : "ies"} in ${file.name}. ` +
      `Your current list has ${companies.length}. What should happen to it?`;
    el("companies-import-dialog").showModal();
  } catch (err) {
    toast(err.message, true);
  }
});
function closeCompaniesImportDialog() {
  const d = el("companies-import-dialog");
  if (d.open) d.close();
  pendingCompaniesImport = null;
}
el("companies-import-dialog").addEventListener("close", () => { pendingCompaniesImport = null; });
el("companies-import-cancel").addEventListener("click", closeCompaniesImportDialog);
el("companies-import-add").addEventListener("click", () => {
  if (!pendingCompaniesImport) return closeCompaniesImportDialog();
  const merged = JT.mergeCompanies(companies, pendingCompaniesImport, "add");
  if (merged.added) {
    companies = merged.rows;
    saveCompanies();
    syncCityFilter();
    renderCompanies();
    toast(`Imported ${merged.added} new compan${merged.added === 1 ? "y" : "ies"}${merged.skipped ? `, skipped ${merged.skipped} already present` : ""}.`);
  } else {
    toast("Everything in that file is already here — nothing added.", true);
  }
  closeCompaniesImportDialog();
});
el("companies-import-replace").addEventListener("click", async () => {
  if (!pendingCompaniesImport) return closeCompaniesImportDialog();
  const ok = await confirmAction("Replace all companies?",
    "Your current companies list will be replaced by the imported file. A backup CSV of the current list downloads first.", "Replace all");
  if (!ok) return;
  if (companies.length) {
    downloadBytes(new TextEncoder().encode("\ufeff" + JT.companiesToCsv(companies)), "companies_backup_before_import.csv", "text/csv;charset=utf-8");
  }
  companies = JT.mergeCompanies(companies, pendingCompaniesImport, "replace").rows;
  saveCompanies();
  syncCityFilter();
  renderCompanies();
  toast(`Replaced with ${companies.length} compan${companies.length === 1 ? "y" : "ies"}.`);
  closeCompaniesImportDialog();
});

// ------------------------------------------------------------------ your details + intro
function currentDetails() {
  return JT.normalizeUserDetails({
    name: el("detail-name").value, email: el("detail-email").value,
    phone: el("detail-phone").value, location: el("detail-location").value,
  });
}
function currentIntro() {
  const out = {};
  for (const [key] of JT.INTRO_PROFILE_FIELDS) out[key] = el(`intro-${key}`) ? el(`intro-${key}`).value : "";
  return JT.normalizeIntroProfile(out);
}
let detailsSaveTimer = null, introSaveTimer = null;
function savePerson() { store.set("jt.person.v1", person); }

function refreshDetailsValidation() {
  const errors = JT.validateUserDetails(currentDetails());
  const box = el("details-error");
  if (errors.length) {
    // Only nag once the user has started typing something.
    const started = Object.values(currentDetails()).some(Boolean);
    box.hidden = !started;
    box.textContent = errors[0] || "";
  } else box.hidden = true;
  updateChecklist();
  return errors;
}
function refreshIntroValidation() {
  const errors = JT.validateIntroProfile(currentIntro());
  const box = el("intro-error");
  box.hidden = !errors.length;
  box.textContent = errors[0] || "";
  updateChecklist();
  return errors;
}
function buildIntroForm() {
  const form = el("intro-form");
  form.textContent = "";
  for (const [key, label] of JT.INTRO_PROFILE_FIELDS) {
    const lab = h("label", null, label);
    const input = document.createElement("input");
    input.type = "text";
    input.id = `intro-${key}`;
    input.value = person.intro[key] || "";
    input.addEventListener("input", () => {
      clearTimeout(introSaveTimer);
      refreshIntroValidation();
      introSaveTimer = setTimeout(() => {
        if (!JT.validateIntroProfile(currentIntro()).length) {
          person.intro = currentIntro();
          savePerson();
        }
      }, 500);
    });
    lab.appendChild(input);
    form.appendChild(lab);
  }
  form.addEventListener("submit", (e) => e.preventDefault());
}
function initPersonForms() {
  el("detail-name").value = person.details.name || "";
  el("detail-email").value = person.details.email || "";
  el("detail-phone").value = person.details.phone || "";
  el("detail-location").value = person.details.location || "";
  buildIntroForm();
  refreshDetailsValidation();
  refreshIntroValidation();
}
for (const id of ["detail-name", "detail-email", "detail-phone", "detail-location"]) {
  el(id).addEventListener("input", () => {
    clearTimeout(detailsSaveTimer);
    refreshDetailsValidation();
    detailsSaveTimer = setTimeout(() => {
      if (!JT.validateUserDetails(currentDetails()).length) {
        person.details = currentDetails();
        savePerson();
      }
    }, 500);
  });
}
el("details-form").addEventListener("submit", (e) => e.preventDefault());

// ------------------------------------------------------------------ CV
function renderCv() {
  const has = !!(cv && cv.text);
  el("cv-empty").hidden = has;
  el("cv-present").hidden = !has;
  if (has) {
    el("cv-name").textContent = cv.name || "CV";
    el("cv-meta").textContent = `${cv.text.length.toLocaleString()} characters of extracted text ready for generation.`;
  }
}
el("cv-import-btn").addEventListener("click", () => el("cv-file-input").click());
el("cv-replace-btn").addEventListener("click", () => el("cv-file-input").click());
el("cv-remove-btn").addEventListener("click", async () => {
  const ok = await confirmAction("Remove CV?", "The stored CV text will be deleted from this phone.", "Remove");
  if (!ok) return;
  cv = null;
  store.remove("jt.cv.v1");
  el("cv-paste-text").value = "";
  renderCv(); updateChecklist();
  el("cv-status").textContent = "";
});
el("cv-paste-save").addEventListener("click", () => {
  const text = JT.cleanWhitespace(el("cv-paste-text").value).slice(0, JT.MAX_CV_CHARS);
  if (!text) { el("cv-status").textContent = "Paste some CV text first."; return; }
  cv = { name: "Pasted CV text", text };
  store.set("jt.cv.v1", cv);
  renderCv(); updateChecklist();
  el("cv-status").textContent = "CV text saved on this device.";
});
el("cv-file-input").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const status = el("cv-status");
  status.textContent = "Reading PDF…";
  try {
    const pdfjs = await import("./vendor/pdf.min.mjs");
    pdfjs.GlobalWorkerOptions.workerSrc = new URL("./vendor/pdf.worker.min.mjs", import.meta.url).href;
    const data = await file.arrayBuffer();
    let doc;
    try {
      doc = await pdfjs.getDocument({ data }).promise;
    } catch (err) {
      if (err && (err.name === "PasswordException" || /password/i.test(err.message || ""))) {
        throw new Error("This CV PDF is password-protected, so its text cannot be read. Remove the password (or export an unlocked copy) and import it again.");
      }
      throw err;
    }
    const pages = [];
    let collected = 0;
    for (let p = 1; p <= doc.numPages; p++) {
      const page = await doc.getPage(p);
      const content = await page.getTextContent();
      // Group items by line (transform y) like typical extractors do.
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
      collected += pageText.length;
      if (collected >= JT.MAX_CV_CHARS * 4 || JT.cleanWhitespace(pages.join("\n")).length >= JT.MAX_CV_CHARS) break;
    }
    const text = JT.cleanWhitespace(pages.join("\n"));
    if (!text) {
      throw new Error("No selectable text was found in this PDF. It may be a scanned image — export a text-selectable copy, or paste the CV text instead.");
    }
    cv = { name: file.name, text: text.slice(0, JT.MAX_CV_CHARS) };
    store.set("jt.cv.v1", cv);
    renderCv(); updateChecklist();
    status.textContent = `Imported “${file.name}” — ${text.length.toLocaleString()} characters extracted.`;
    toast("CV imported.");
  } catch (err) {
    status.textContent = `Could not read that PDF: ${err.message}`;
  }
});

// ------------------------------------------------------------------ AI settings
function currentAiCfg() {
  return {
    provider: el("ai-provider").value.trim() || "groq",
    base_url: el("ai-base-url").value.trim() || JT.DEFAULT_AI_CONFIG.base_url,
    model: el("ai-model").value.trim() || "auto",
    api_key: el("ai-api-key").value.trim(),
  };
}
function aiKeyLooksReal(k) {
  return !!k && !/^(YOUR_|REPLACE_)/i.test(k);
}
function refreshAiSummary() {
  const cfg = currentAiCfg();
  el("ai-settings-summary").textContent =
    `— ${cfg.provider} · ${cfg.model || "auto"} · ${aiKeyLooksReal(cfg.api_key) ? "key saved on device" : "no key yet"}`;
}
let aiSaveTimer = null;
function initAiForm() {
  el("ai-provider").value = aiCfg.provider || "";
  el("ai-base-url").value = aiCfg.base_url || "";
  el("ai-model").value = aiCfg.model || "";
  el("ai-api-key").value = aiCfg.api_key || "";
  refreshAiSummary();
}
for (const id of ["ai-provider", "ai-base-url", "ai-model", "ai-api-key"]) {
  el(id).addEventListener("input", () => {
    clearTimeout(aiSaveTimer);
    refreshAiSummary(); updateChecklist();
    aiSaveTimer = setTimeout(() => {
      aiCfg = currentAiCfg();
      store.set("jt.ai.v1", aiCfg);
    }, 500);
  });
}
el("ai-form").addEventListener("submit", (e) => e.preventDefault());
el("ai-key-toggle").addEventListener("click", () => {
  const input = el("ai-api-key");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  el("ai-key-toggle").textContent = show ? "Hide" : "Show";
});
el("ai-check-btn").addEventListener("click", async () => {
  const cfg = currentAiCfg();
  const status = el("ai-status");
  const btn = el("ai-check-btn");
  btn.disabled = true;
  status.textContent = "Checking with the provider…";
  try {
    const models = await JT.fetchAvailableModels(cfg);
    const { candidates, note } = await JT.resolveModelCandidates(cfg);
    status.textContent = `✓ Key works — the provider lists ${models.length} model(s). ${note || ("Top pick: " + candidates[0])}`;
    toast("API key checks out.");
  } catch (err) {
    status.textContent = `✗ ${err.message}`;
  } finally {
    btn.disabled = false;
  }
});

// ------------------------------------------------------------------ generate checklist
function jobInputStatus() {
  const url = el("job-url").value.trim();
  const pasted = el("job-paste").value.trim();
  if (url && !JT.isValidUrl(url)) return { ok: false, label: "Job URL is not valid — fix it or clear it to use pasted text only" };
  if (!url && !pasted) return { ok: false, label: "Add a posting URL and/or paste the job description" };
  return { ok: true, label: url ? "Posting URL and/or pasted description present" : "Pasted job description present" };
}
function updateChecklist() {
  const detailErrors = JT.validateUserDetails(currentDetails());
  const introErrors = JT.validateIntroProfile(currentIntro());
  const cfg = currentAiCfg();
  const job = jobInputStatus();
  const items = [
    { ok: !detailErrors.length, label: detailErrors.length ? `Your details: ${detailErrors[0]}` : "Your details are complete and valid" },
    { ok: !introErrors.length, label: introErrors.length ? `Introduction: ${introErrors[0]}` : "Brief introduction (optional) is valid" },
    { ok: !!(cv && cv.text), label: cv && cv.text ? `CV ready (${cv.name})` : "Import exactly one CV (PDF or pasted text)" },
    { ok: aiKeyLooksReal(cfg.api_key), label: aiKeyLooksReal(cfg.api_key) ? "API key is set" : "Set your AI API key in AI settings" },
    { ok: job.ok, label: job.label },
  ];
  const list = el("gen-checklist");
  list.textContent = "";
  for (const item of items) {
    const li = h("li");
    li.appendChild(h("span", item.ok ? "ok" : "todo", item.ok ? "✓ " : "○ "));
    li.appendChild(document.createTextNode(item.label));
    list.appendChild(li);
  }
  el("generate-btn").disabled = generating || !items.every((i) => i.ok);
}
el("job-url").addEventListener("input", updateChecklist);
el("job-paste").addEventListener("input", updateChecklist);
el("job-paste-clipboard").addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (!text) { toast("The clipboard is empty.", true); return; }
    el("job-paste").value = text;
    updateChecklist();
    toast("Pasted into the job description box.");
  } catch (err) {
    toast("This browser blocked clipboard reading. Long-press the box and choose Paste instead.", true);
  }
});

// ------------------------------------------------------------------ posting fetch
function decodeHttpText(bytes, contentType) {
  const m = /charset\s*=\s*"?([^\s;"]+)/i.exec(contentType || "");
  if (m) {
    try { return new TextDecoder(m[1]).decode(bytes); } catch (e) { /* fall through */ }
  }
  return JT.decodeTextBytes(bytes);
}
function checkPostingText(text, sourceUrl) {
  if (JT.looksLikeClosedPosting(text)) {
    throw new Error(
      "That posting appears to be closed or expired — the page says the vacancy is no longer open, so it contains no job description to work from. " +
      "Open the posting in your browser and paste its description into the box instead, or use a current posting URL.");
  }
  if (text.length < 200) {
    throw new Error(`The URL opened (${sourceUrl}), but no readable job description was found. Browsers can also be blocked by the site — pasting the posting text is the reliable fallback on a phone.`);
  }
}
async function fetchTextWithTimeout(url, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs || 10000);
  try { return await fetch(url, { signal: controller.signal }); }
  finally { clearTimeout(timer); }
}
async function appendEmployerContext(text, links, sourceUrl) {
  const candidates = JT.employerLinkCandidates(links, sourceUrl).slice(0, 2);
  let combined = text;
  for (const link of candidates) {
    try {
      const resp = await fetchTextWithTimeout(link, 10000);
      if (!resp.ok) continue;
      const buf = (await resp.arrayBuffer()).slice(0, 2000000);
      const { text: employerText } = JT.htmlToTextAndLinks(decodeHttpText(new Uint8Array(buf), resp.headers.get("content-type")), link);
      if (employerText.length >= 200) combined += `\n\n--- Employer website: ${link} ---\n${employerText}`;
    } catch (e) { /* best-effort only */ }
  }
  return combined;
}
async function fetchJobPosting(url) {
  const cxs = JT.workdayCxsUrl(url);
  let workdayError = null;
  if (cxs) {
    try {
      const resp = await fetch(cxs, { headers: { Accept: "application/json, text/plain, */*" } });
      if (!resp.ok) throw new Error(`Workday returned HTTP ${resp.status}.`);
      const data = await resp.json();
      const { text, links } = JT.workdayTextFromJson(data, url);
      checkPostingText(text, url);
      return (await appendEmployerContext(text, links, url)).slice(0, JT.MAX_JOB_CHARS);
    } catch (e) {
      workdayError = e;
      if (/HTTP 429|rate-limit/i.test(e.message)) throw e;
    }
  }
  let resp;
  try {
    resp = await fetch(url, { headers: { Accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8" } });
  } catch (e) {
    const extra = workdayError ? `\nWorkday attempt also failed: ${workdayError.message}` : "";
    throw new Error(
      "Could not fetch that URL from the browser. Job sites often block cross-origin fetches (CORS) or bots — " +
      "open the posting in your browser tab and paste its text into the box instead." +
      `\n(${e.message})${extra}`);
  }
  if (!resp.ok) {
    const detail = (await resp.text().catch(() => "")).slice(0, 300);
    throw new Error(`Could not open that URL (HTTP ${resp.status}):\n${detail}`);
  }
  const contentType = resp.headers.get("content-type") || "";
  if (!/html|text/i.test(contentType)) throw new Error(`That URL returned ${contentType || "an unknown content type"}, not an HTML page. Paste the posting text instead.`);
  const buf = (await resp.arrayBuffer()).slice(0, 2000000);
  const { text, links } = JT.htmlToTextAndLinks(decodeHttpText(new Uint8Array(buf), contentType), url);
  checkPostingText(text, url);
  return (await appendEmployerContext(text, links, url)).slice(0, JT.MAX_JOB_CHARS);
}

async function fetchPrompt() {
  if (promptCache == null) {
    const resp = await fetch("assets/prompt.txt");
    if (!resp.ok) throw new Error("Could not load the cover-letter prompt asset.");
    promptCache = await resp.text();
  }
  return promptCache;
}
async function fetchTemplate() {
  if (templateCache == null) {
    const resp = await fetch("assets/template.docx");
    if (!resp.ok) throw new Error("Could not load the Word template asset.");
    templateCache = new Uint8Array(await resp.arrayBuffer());
  }
  return templateCache;
}

// ------------------------------------------------------------------ generate
el("generate-btn").addEventListener("click", async () => {
  if (generating) return;
  generating = true;
  el("gen-error").hidden = true;
  el("gen-result").hidden = true;
  el("gen-share-btn").hidden = true;
  const progress = (msg) => { el("gen-progress").textContent = msg; };
  updateChecklist();
  try {
    const details = currentDetails();
    const detailErrors = JT.validateUserDetails(details);
    if (detailErrors.length) throw new Error("Please fix your details on the Your details card:\n" + detailErrors.join("\n"));
    const intro = currentIntro();
    const introErrors = JT.validateIntroProfile(intro);
    if (introErrors.length) throw new Error("Please fix your introduction:\n" + introErrors.join("\n"));
    if (!cv || !cv.text) throw new Error("Import your CV PDF (or paste its text) first.");
    const cfg = currentAiCfg();
    aiCfg = cfg;
    store.set("jt.ai.v1", cfg);

    progress("Reading CV…");
    const cvText = cv.text.slice(0, JT.MAX_CV_CHARS);

    const url = el("job-url").value.trim();
    const pasted = el("job-paste").value.trim();
    let jobText = "";
    if (url && JT.isValidUrl(url)) {
      progress(pasted ? "Reading job posting and pasted job description…" : "Reading job posting…");
      try {
        const fetched = await fetchJobPosting(url);
        jobText = pasted ? `${fetched}\n\n--- Job description pasted by the user ---\n${pasted}` : fetched;
      } catch (e) {
        if (!pasted) throw e;
        progress(`The posting URL could not be read (${e.message.split("\n")[0]}) — using your pasted text.`);
        jobText = pasted;
      }
    } else if (pasted) {
      progress("Using pasted job description…");
      jobText = pasted;
    } else {
      throw new Error("Enter a job-posting URL and/or paste the job description.");
    }

    progress("Generating letter with AI… (leave the app open)");
    const prompt = await fetchPrompt();
    const result = await JT.callAiForLetter({ prompt, cvText, jobText, config: cfg, introProfile: intro });

    progress("Writing cover letter (.docx)…");
    const template = await fetchTemplate();
    const now = new Date();
    const dateText = `${MONTHS[now.getMonth()]} ${now.getDate()}, ${now.getFullYear()}`;
    const docxBytes = await JT_DOCX.fillDocx(template, {
      dateText,
      salutation: JT.coverSalutation(result),
      body: result.body,
      userDetails: details,
    });
    const stem = JT.coverLetterStem(result, jobText, url);
    const filename = `${stem}.docx`;
    lastDocx = { bytes: docxBytes, filename, result };
    JT_DOCX && downloadBytes(docxBytes, filename, DOCX_MIME);

    el("gen-result-meta").textContent =
      `${filename} · Model: ${result.model}` +
      (result.company && result.company !== result.recipient ? ` · ${result.company}` : "") +
      ` · Salutation prepared for ${result.recipient}`;
    el("gen-preview").textContent = `${JT.coverSalutation(result)}\n\n${result.body}`;
    const fillList = (blockId, listId, items) => {
      el(blockId).hidden = !items.length;
      const ul = el(listId);
      ul.textContent = "";
      for (const item of items) ul.appendChild(h("li", null, item));
    };
    fillList("gen-connections-block", "gen-connections", result.connections);
    fillList("gen-factuality-block", "gen-factuality", result.factuality_check);
    el("gen-result").hidden = false;
    // Share via the Android share sheet when the browser supports file sharing.
    try {
      const file = new File([docxBytes], filename, { type: DOCX_MIME });
      if (navigator.canShare && navigator.canShare({ files: [file] })) el("gen-share-btn").hidden = false;
    } catch (e) { /* sharing unsupported */ }
    progress("");
    toast("Cover letter generated and downloaded.");
  } catch (err) {
    el("gen-error").textContent = err.message;
    el("gen-error").hidden = false;
    progress("");
  } finally {
    generating = false;
    updateChecklist();
  }
});
el("gen-download-btn").addEventListener("click", () => {
  if (lastDocx) downloadBytes(lastDocx.bytes, lastDocx.filename, DOCX_MIME);
});
el("gen-share-btn").addEventListener("click", async () => {
  if (!lastDocx) return;
  const file = new File([lastDocx.bytes], lastDocx.filename, { type: DOCX_MIME });
  try { await navigator.share({ files: [file], title: "Cover letter", text: lastDocx.filename }); }
  catch (e) { /* user cancelled / unsupported */ }
});

// ------------------------------------------------------------------ init
initPersonForms();
initAiForm();
renderCv();
refreshSuggestions();
saveJobs();
renderJobs();
updateChecklist();
updateHistoryButtons();
loadCompanies();

if ("serviceWorker" in navigator &&
    (location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1")) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}
