// Tests for www/sync_core.js (the sync_core.py port): job merge,
// scalar merge, state <-> store file conversion, base snapshot.
// Run all Android tests with `npm test` from android-app/.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const www = join(dirname(fileURLToPath(import.meta.url)), "..", "www");

const JT = require(join(www, "core.js"));
global.JT = JT;
const JT_SYNC = require(join(www, "sync_core.js"));

function row(role, company, country, status, date) {
  return { role: role, company: company, country: country, status: status, date: date };
}
const baseRow = row("Dev", "Acme", "NL", "Applied", "2026-01-01 09:00:00");
const PERSON = { name: "Ada", email: "a@b.c", phone: "+31", location: "X, NL",
  current_role: "", experience: "", strength_1: "", strength_2: "", strength_3: "",
  employer_context: "", achievement_1: "", achievement_2: "", achievement_3: "" };
const AI = { provider: "groq", base_url: "https://api.groq.com/v1", model: "auto", api_key: "k" };

function state(jobs, person, ai, cv) {
  return { jobs: jobs || [], person: person || {}, ai: ai || {}, cv: cv || null };
}

function dirname(p) {
  const i = p.lastIndexOf("/");
  return i < 0 ? "." : p.slice(0, i);
}

test("rowIdentity ignores case, spaces and accents", () => {
  assert.equal(JT_SYNC.rowIdentity(row("  dev ", "Résumé", "", "Applied", "")).join("|"),
    JT_SYNC.rowIdentity(row("DEV", "Resume", "", "Applied", "")).join("|"));
  assert.equal(JT_SYNC.rowKey(row("  dev ", "Résumé", "", "Applied", "")),
    JT_SYNC.rowKey(row("DEV", "Resume", "", "Applied", "")));
});

test("mergeJobs: local change wins when remote unchanged", () => {
  const local = [row("Dev", "Acme", "NL", "Interviewing", "2026-01-01 09:00:00")];
  const remote = [baseRow];
  const { rows, conflicts } = JT_SYNC.mergeJobs([baseRow], local, remote);
  assert.equal(rows[0].status, "Interviewing");
  assert.equal(conflicts.length, 0);
});

test("mergeJobs: remote change wins when local unchanged", () => {
  const remote = [row("Dev", "Acme", "NL", "Offer", "2026-01-01 09:00:00")];
  const { rows, conflicts } = JT_SYNC.mergeJobs([baseRow], [baseRow], remote);
  assert.equal(rows[0].status, "Offer");
  assert.equal(conflicts.length, 0);
});

test("mergeJobs: both changed same field -> conflict, local wins", () => {
  const local = [row("Dev", "Acme", "NL", "Interviewing", "2026-01-01 09:00:00")];
  const remote = [row("Dev", "Acme", "NL", "Offer", "2026-01-01 09:00:00")];
  const { rows, conflicts } = JT_SYNC.mergeJobs([baseRow], local, remote);
  assert.equal(rows[0].status, "Interviewing");
  assert.equal(conflicts.length, 1);
  assert.equal(conflicts[0].type, "job_field_conflict");
});

test("mergeJobs: local delete only", () => {
  const { rows } = JT_SYNC.mergeJobs([baseRow], [], [baseRow]);
  assert.equal(rows.length, 0);
});

test("mergeJobs: delete conflicts with remote edit -> modified row kept", () => {
  const remote = [row("Dev", "Acme", "NL", "Rejected", "2026-01-01 09:00:00")];
  const { rows, conflicts } = JT_SYNC.mergeJobs([baseRow], [], remote);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].status, "Rejected");
  assert.equal(conflicts.length, 1);
});

test("mergeJobs: both add same row -> conflict, local wins", () => {
  const a = row("QA", "Beta", "NL", "Applied", "2026-02-01 09:00:00");
  const b = row("QA", "Beta", "NL", "Offer", "2026-02-01 09:00:00");
  const { rows, conflicts } = JT_SYNC.mergeJobs([], [a], [b]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].status, "Applied");
  assert.equal(conflicts.length, 1);
});

test("mergeValue: one side change", () => {
  const base = { name: "a" };
  const remote = { name: "c" };
  const { value, conflict } = JT_SYNC.mergeValue(base, base, remote);
  assert.deepEqual(value, { name: "c" });
  assert.equal(conflict, null);
});

test("mergeValue: conflict -> local wins", () => {
  const base = { name: "a" };
  const local = { name: "b" };
  const remote = { name: "c" };
  const { value, conflict } = JT_SYNC.mergeValue(base, local, remote);
  assert.deepEqual(value, { name: "b" });
  assert.ok(conflict);
});

test("mergeDictFields: key kept when other device edits model", () => {
  const { value, conflicts } = JT_SYNC.mergeDictFields(
    { model: "m1", api_key: "K" }, { model: "m1", api_key: "K" },
    { model: "m2", api_key: "" }, "ai", ["api_key"]);
  assert.equal(value.model, "m2");
  assert.equal(value.api_key, "K");
  assert.equal(conflicts.length, 1);
  assert.equal(conflicts[0].field, "api_key");
});

test("mergeDictFields: empty side never deletes key", () => {
  const { value } = JT_SYNC.mergeDictFields(
    { api_key: "K" }, { api_key: "" }, { api_key: "K" }, "ai", ["api_key"]);
  assert.equal(value.api_key, "K");
});

test("mergeDictFields: both sides clear", () => {
  const { value } = JT_SYNC.mergeDictFields(
    { api_key: "K" }, { api_key: "" }, { api_key: "" }, "ai", ["api_key"]);
  assert.equal(value.api_key, "");
});

test("mergeDictFields: different fields merge independently", () => {
  const { value, conflicts } = JT_SYNC.mergeDictFields(
    { name: "a", email: "e1" }, { name: "b", email: "e1" },
    { name: "a", email: "e2" }, "person");
  assert.deepEqual(value, { name: "b", email: "e2" });
  assert.equal(conflicts.length, 0);
});

test("mergeDictFields: missing remote key is unchanged", () => {
  const { value } = JT_SYNC.mergeDictFields(
    { name: "a", email: "e1" }, { name: "a", email: "e1" }, { name: "c" }, "person");
  assert.equal(value.email, "e1");
});

test("mergeDictFields: both change same field -> conflict, local wins", () => {
  const { value, conflicts } = JT_SYNC.mergeDictFields(
    { name: "a" }, { name: "b" }, { name: "c" }, "person");
  assert.equal(value.name, "b");
  assert.equal(conflicts[0].type, "person_field_conflict");
  assert.equal(conflicts[0].field, "name");
});

test("mergeStates: ai key added locally kept while remote edits model", () => {
  const base = state([], {}, { ...AI, api_key: "" });
  const local = state([], {}, { ...AI, api_key: "new" });
  const remote = state([], {}, { ...AI, model: "other" });
  const { state: merged } = JT_SYNC.mergeStates(base, local, remote);
  assert.equal(merged.ai.api_key, "new");
  assert.equal(merged.ai.model, "other");
});

test("mergeStates: ai key survives a partial remote file", () => {
  const base = state([], {}, AI);
  const local = state([], {}, { ...AI, model: "m2" });
  const remote = state([], {}, { provider: "groq", base_url: AI.base_url });
  const { state: merged } = JT_SYNC.mergeStates(base, local, remote);
  assert.equal(merged.ai.api_key, AI.api_key);
  assert.equal(merged.ai.model, "m2");
});

test("mergeStates: jobs merge + scalar one-side change", () => {
  const base = state([baseRow], PERSON, AI);
  const local = state([baseRow], PERSON, AI);
  const remote = state([row("Dev", "Acme", "NL", "Offer", "2026-01-01 09:00:00")], { ...PERSON, name: "remote" }, AI);
  const { state: merged, report } = JT_SYNC.mergeStates(base, local, remote);
  assert.equal(merged.jobs[0].status, "Offer");
  assert.equal(merged.person.name, "remote");
  assert.equal(report.person_conflict, false);
  assert.equal(report.job_conflicts.length, 0);
});

test("stateToStoreFiles / storeFilesToState roundtrip with cv", () => {
  const cv = new Uint8Array([0x25, 0x50, 0x44, 0x46]); // "%PDF"
  const s = state([baseRow], PERSON, AI, cv);
  const files = JT_SYNC.stateToStoreFiles(s);
  assert.deepEqual(Object.keys(files).sort(), ["ai_settings.json", "cv.pdf", "jobs.csv", "person.json"]);
  const back = JT_SYNC.storeFilesToState(files);
  assert.deepEqual(back.jobs, [baseRow]);
  assert.deepEqual(back.person, PERSON);
  assert.deepEqual(back.ai, AI);
  assert.ok(back.cv && back.cv.length === 4 && back.cv[0] === 0x25);
});

test("statesEqual: compares all four parts (cv by bytes)", () => {
  const a = state([baseRow], PERSON, AI, new Uint8Array([1, 2]));
  assert.equal(JT_SYNC.statesEqual(a, state([baseRow], PERSON, AI, new Uint8Array([1, 2]))), true);
  assert.equal(JT_SYNC.statesEqual(a, state([baseRow], PERSON, AI, new Uint8Array([1, 3]))), false);
  assert.equal(JT_SYNC.statesEqual(a, state([baseRow], { ...PERSON, name: "x" }, AI, new Uint8Array([1, 2]))), false);
  assert.equal(JT_SYNC.statesEqual(a, state([], PERSON, AI, new Uint8Array([1, 2]))), false);
  assert.equal(JT_SYNC.statesEqual(a, state([baseRow], PERSON, { ...AI, model: "m" }, new Uint8Array([1, 2]))), false);
});

test("saveBase / loadBase roundtrip", () => {
  const store = new Map();
  global.localStorage = {
    setItem: (k, v) => store.set(k, v),
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    removeItem: (k) => store.delete(k),
  };
  const cv = new Uint8Array([1, 2, 3]);
  const s = state([baseRow], PERSON, AI, cv);
  assert.equal(JT_SYNC.saveBase(s), true);
  const back = JT_SYNC.loadBase();
  assert.ok(back);
  assert.deepEqual(back.jobs, [baseRow]);
  assert.deepEqual(back.person, PERSON);
  assert.deepEqual(back.ai, AI);
  assert.ok(back.cv && back.cv.length === 3 && back.cv[0] === 1);
});

// --- GitHub API client (sync_api.js) --------------------------------------
const JT_SYNC_API = require(join(www, "sync_api.js"));

function withFetch(impl, fn) {
  const original = global.fetch;
  global.fetch = impl;
  return Promise.resolve()
    .then(fn)
    .finally(() => { global.fetch = original; });
}

test("syncApi: parseRepo accepts owner/repo and full URLs", () => {
  assert.equal(JT_SYNC_API.parseRepo("MREnriza/jobtrackerprivate"), "MREnriza/jobtrackerprivate");
  assert.equal(JT_SYNC_API.parseRepo("https://github.com/MREnriza/jobtrackerprivate.git"),
    "MREnriza/jobtrackerprivate");
});

test("syncApi: listFiles reads the contents endpoint", async () => {
  const urls = [];
  await withFetch(async (url) => {
    urls.push(url);
    if (url.endsWith("/contents")) {
      return { ok: true, status: 200, json: async () => [{ name: "jobs.csv" }, { name: "person.json" }] };
    }
    return { ok: true, status: 200, json: async () => ({ full_name: "o/r" }) };
  }, async () => {
    const client = new JT_SYNC_API.GitHubClient("o/r", "t");
    assert.deepEqual(await client.listFiles(), ["jobs.csv", "person.json"]);
  });
  assert.equal(urls[0], "https://api.github.com/repos/o/r");
  assert.equal(urls[1], "https://api.github.com/repos/o/r/contents");
});

test("syncApi: listFiles treats an empty repo as no files", async () => {
  await withFetch(async (url) => {
    if (url.endsWith("/contents")) {
      return { ok: false, status: 404, json: async () => ({ message: "This repository is empty." }) };
    }
    return { ok: true, status: 200, json: async () => ({ full_name: "o/r" }) };
  }, async () => {
    const client = new JT_SYNC_API.GitHubClient("o/r", "t");
    assert.deepEqual(await client.listFiles(), []);
  });
});

test("syncApi: listFiles reports an inaccessible repo", async () => {
  await withFetch(async () => (
    { ok: false, status: 404, json: async () => ({ message: "Not Found" }) }
  ), async () => {
    const client = new JT_SYNC_API.GitHubClient("o/r", "t");
    await assert.rejects(() => client.listFiles(), /Repository not found/);
  });
});

test("syncApi: file operations use the contents endpoint", async () => {
  const calls = [];
  const bodies = [];
  await withFetch(async (url, options) => {
    calls.push([options.method, url]);
    bodies.push(options.body);
    if (options.method === "GET") {
      return { ok: true, status: 200, json: async () => ({ sha: "abc", content: btoa("hi") }) };
    }
    return { ok: true, status: 200, json: async () => ({ content: { sha: "new" }, commit: { sha: "c" } }) };
  }, async () => {
    const client = new JT_SYNC_API.GitHubClient("o/r", "t");
    const got = await client.getFile("jobs.csv");
    assert.equal(got.sha, "abc");
    assert.equal(await client.putFile("jobs.csv", new Uint8Array([104, 105])), "new");
    await client.deleteFile("jobs.csv", "abc");
  });
  assert.deepEqual(calls, [
    ["GET", "https://api.github.com/repos/o/r/contents/jobs.csv"],
    ["PUT", "https://api.github.com/repos/o/r/contents/jobs.csv"],
    ["DELETE", "https://api.github.com/repos/o/r/contents/jobs.csv"],
  ]);
  // The contents API requires the file sha to delete.
  assert.equal(JSON.parse(bodies[2]).sha, "abc");
});

test("syncApi: getFile falls back to the raw media type for large files", async () => {
  const accepts = [];
  await withFetch(async (url, options) => {
    accepts.push(options.headers.Accept);
    if (accepts.length === 1) {
      return {
        ok: true, status: 200,
        json: async () => ({ sha: "big", content: "", encoding: "none", size: 5 }),
      };
    }
    return {
      ok: true, status: 200,
      arrayBuffer: async () => new TextEncoder().encode("hello").buffer,
    };
  }, async () => {
    const client = new JT_SYNC_API.GitHubClient("o/r", "t");
    const got = await client.getFile("cv.pdf");
    assert.equal(got.sha, "big");
    assert.deepEqual(Array.from(got.data), [104, 101, 108, 108, 111]);
  });
  assert.equal(accepts[1], "application/vnd.github.raw");
});
