// Tests for www/core.js (the app_core.py port): CSV, dates, countries,
// validation, AI normalisation/ranking, and filename rules.
// Run all Android tests with `npm test` from android-app/.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const www = join(dirname(fileURLToPath(import.meta.url)), "..", "www");
const JT = require(join(www, "core.js"));

test("countries loaded from desktop data", () => {
  assert.equal(JT.COUNTRIES.length, 200);
  assert.equal(JT.canonicalCountry("usa"), "United States");
  assert.equal(JT.canonicalCountry("nederland"), "Netherlands");
  assert.equal(JT.canonicalCountry("  THE NETHERLANDS "), "Netherlands");
});

test("date parsing/formatting", () => {
  assert.equal(JT.formatDateStr(JT.parseDate("2026-12-15")), "2026-12-15 00:00:00");
  assert.equal(JT.formatDateStr(JT.parseDate("2026-12-15T10:30:45.123Z")), "2026-12-15 10:30:45");
  assert.equal(JT.formatDateStr(JT.parseDate("2026/12/15 10:30")), "2026-12-15 10:30:00");
  assert.equal(JT.parseDate("2026-02-30"), null);
  assert.equal(JT.parseDate("not a date"), null);
  assert.match(JT.nowStr(), /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
});

test("readApplicationsText: aliases, delimiters, defaults, bad dates", () => {
  const csv = "Role;Employer;Stage;Applied On\nDev;ACME;;15/12/2026\n\"QA, Sr\";Beta;Offer;2026-12-01 09:00\n";
  // 15/12/2026 is not an accepted format -> kept raw + counted bad.
  const { rows, badDates } = JT.readApplicationsText(csv, "2026-01-01 00:00:00");
  assert.equal(rows.length, 2);
  assert.equal(rows[0].company, "ACME");
  assert.equal(rows[0].status, "Applied");
  assert.equal(rows[0].date, "15/12/2026");
  assert.equal(badDates, 1);
  assert.equal(rows[1].role, "QA, Sr");
  assert.equal(rows[1].date, "2026-12-01 09:00:00");
});

test("readApplicationsText: missing required headers and unterminated quote throw", () => {
  assert.throws(() => JT.readApplicationsText("Foo,Bar\n1,2\n"), /Could not find the required columns/);
  assert.throws(() => JT.readApplicationsText('Job Role,Company\n"Dev,ACME\n'), /unterminated/);
});

test("applicationsToCsv: headers, quoting, formula guard, round trip", () => {
  const csv = JT.applicationsToCsv([
    { role: "=1+1", company: "A, B", country: "Netherlands", status: "Applied", date: "2026-12-15 10:00:00" },
  ]);
  const lines = csv.trim().split("\r\n");
  assert.equal(lines[0], "Job Role,Company,Country,Status,Date Applied");
  assert.ok(lines[1].startsWith("'="), lines[1]);
  assert.ok(lines[1].includes('"A, B"'), lines[1]);
  const back = JT.readApplicationsText(csv);
  assert.equal(back.rows[0].company, "A, B");
  assert.equal(back.rows[0].role, "'=1+1");
});

test("mergeImported add skips exact duplicates only", () => {
  const existing = [{ role: "Dev", company: "Acme", country: "", status: "Applied", date: "2026-01-01 00:00:00" }];
  const imported = [
    { role: "dev", company: "ACME", country: "", status: "Applied", date: "2026-01-01 00:00:00" },
    { role: "Dev", company: "Acme", country: "", status: "Applied", date: "2026-01-02 00:00:00" },
  ];
  const r = JT.mergeImported(existing, imported, "add");
  assert.equal(r.added, 1);
  assert.equal(r.skipped, 1);
  assert.equal(JT.mergeImported(existing, imported, "replace").rows.length, 2);
});

test("readCompaniesText with shipped CSV", () => {
  const text = readFileSync(join(www, "assets", "companies.csv"), "utf8");
  const rows = JT.readCompaniesText(text);
  assert.ok(rows.length >= 300, `rows=${rows.length}`);
  const sectors = new Set(rows.map((r) => r.sector));
  assert.ok(sectors.size >= 10, `sectors=${sectors.size}`);
  assert.ok(rows.every((r) => r.company));
  // The shipped index includes City data (several offices separated by ';').
  assert.ok(rows.some((r) => r.city), "shipped CSV should include City data");
  assert.ok(JT.companyCityOptions(rows).length > 0);
  assert.ok(rows.some((r) => JT.companyCities(r).length > 1));
});

test("companiesToCsv round trip and mergeCompanies add/replace", () => {
  const csv = JT.companiesToCsv([
    { company: "Acme, Inc", sector: "Tech", entity: "Acme B.V.", kvk: "123", city: "Nijverdal; Zwolle" },
    { company: "=Formula", sector: "", entity: "", kvk: "", city: "" },
  ]);
  assert.ok(csv.startsWith("Company,Sector,Entity in IND sponsor list,KVK,City\r\n"));
  assert.ok(csv.includes('"Acme, Inc"'));
  assert.ok(csv.includes("'=Formula"));
  const back = JT.readCompaniesText(csv);
  assert.equal(back[0].company, "Acme, Inc");
  assert.equal(back[0].city, "Nijverdal; Zwolle");
  assert.equal(back[1].sector, "Other");

  const existing = [{ company: "Acme", sector: "Tech", entity: "", kvk: "1", city: "Utrecht" }];
  const imported = [
    { company: "ACME", sector: "Other", entity: "", kvk: "9", city: "Delft" },
    { company: "Café", sector: "Food", entity: "", kvk: "", city: " Zwolle ; Nijverdal;zwolle " },
    { company: "cafe", sector: "Food", entity: "", kvk: "", city: "" },
  ];
  const merged = JT.mergeCompanies(existing, imported, "add");
  assert.deepEqual(merged.rows.map((r) => r.company), ["Acme", "Café"]);
  assert.equal(merged.added, 1);
  assert.equal(merged.skipped, 1);
  assert.equal(merged.rows[0].city, "Utrecht");
  assert.equal(merged.rows[1].city, "Zwolle;Nijverdal");
  assert.deepEqual(JT.mergeCompanies(existing, imported, "replace").rows.map((r) => r.company), ["ACME", "Café"]);
});

test("companyCities splits semicolon offices and options are unique and sorted", () => {
  const rows = [
    { company: "A", city: "Nijverdal; Zwolle" },
    { company: "B", city: "Amsterdam" },
    { company: "C", city: "zwolle" },
    { company: "D", city: "" },
  ];
  assert.deepEqual(JT.companyCities(rows[0]), ["Nijverdal", "Zwolle"]);
  assert.deepEqual(JT.companyCities(rows[3]), []);
  assert.deepEqual(JT.companyCityOptions(rows), [
    ["amsterdam", "Amsterdam"], ["nijverdal", "Nijverdal"], ["zwolle", "Zwolle"],
  ]);
});

test("user details validation mirrors desktop rules", () => {
  const good = { name: "José Núñez", email: "jose@example.nl", phone: "+31 6 1234 5678", location: "Enschede, Netherlands" };
  assert.deepEqual(JT.validateUserDetails(good), []);
  assert.ok(JT.validateUserDetails({ ...good, email: "a@example.com" }).length > 0);
  assert.ok(JT.validateUserDetails({ ...good, name: "Jo3e" }).length > 0);
  assert.ok(JT.validateUserDetails({ ...good, phone: "123" }).length > 0);
  assert.ok(JT.validateUserDetails({ ...good, location: "Enschede" }).length > 0);
  assert.deepEqual(JT.validateIntroProfile({ strength_1: "x".repeat(61) }).length, 1);
  assert.deepEqual(JT.validateIntroProfile({}), []);
});

test("status tag mapping", () => {
  assert.equal(JT.statusTagName("Applied"), "Applied");
  assert.equal(JT.statusTagName("Interviewing - round 2"), "Interviewing");
  assert.equal(JT.statusTagName("offer received"), "Offer");
  assert.equal(JT.statusTagName("Accepted"), "Accepted");
  assert.equal(JT.statusTagName("Rejected"), "Rejected");
  assert.equal(JT.statusTagName("Withdrawn"), "Withdrawn");
  assert.equal(JT.statusTagName("Pending"), "Applied");
  assert.equal(JT.statusTagName("Whatever"), null);
});

test("rankMatches ordering incl. country aliases", () => {
  const items = JT.COUNTRIES.map((c) => [c, 0]);
  assert.equal(JT.rankMatches("nether", items)[0], "Netherlands");
  assert.equal(JT.rankMatches("usa", items)[0], "United States");
  assert.equal(JT.rankMatches("cote", items)[0], JT.COUNTRIES.find((c) => c.startsWith("Côte")));
});

test("matchExistingSpelling is accent/case-insensitive", () => {
  assert.equal(JT.matchExistingSpelling("acme corp", ["ACME Corp"]), "ACME Corp");
  assert.equal(JT.matchExistingSpelling("NewCo", ["ACME"]), "NewCo");
});

test("AI json/body normalisation", () => {
  const parsed = JT.parseAiJson("```json\n{\"a\":1}\n```");
  assert.equal(parsed.a, 1);
  const r = JT.normalizeAiResult({
    company_name: "ASML",
    recipient_type: "company",
    recipient_name: "ASML",
    job_title: "Software Engineer",
    body: "Dear Hiring Team,\n\nI build things.\n\nKind regards,\nJose",
  });
  assert.equal(r.body, "I build things.");
  assert.equal(JT.coverSalutation(r), "Dear ASML Hiring Team,");

  const generic = JT.normalizeAiResult({
    company_name: "ASML", recipient_type: "person", recipient_name: "Recruitment Team",
    body: "Hello body text here.",
  });
  assert.equal(generic.recipient, "ASML");
  assert.equal(generic.recipient_type, "company");

  const person = JT.normalizeAiResult({
    company_name: "ASML", recipient_type: "person", recipient_name: "Dr. J. Smith",
    body: "Body paragraph one.\n\nBody paragraph two.",
  });
  assert.equal(JT.coverSalutation(person), "Dear Dr. J. Smith,");
  assert.throws(() => JT.normalizeAiResult({ company_name: "X", body: "  " }), /did not include a letter body/);
});

test("closed posting detection (EN + NL)", () => {
  assert.equal(JT.looksLikeClosedPosting("This job posting has expired."), true);
  assert.equal(JT.looksLikeClosedPosting("Deze vacature is gesloten."), true);
  assert.equal(JT.looksLikeClosedPosting("We are hiring a software engineer to join our team."), false);
});

test("htmlToTextAndLinks + employer candidates", () => {
  const html = "<html><head><style>x{}</style><script>bad</script></head><body>" +
    "<h1>Engineer</h1><p>Hello <span>world</span> &amp; friends</p>" +
    '<a href="/about-us">About</a><a href="https://google.com/jobs">G</a>' +
    '<a href="https://other.example/careers">Careers</a></body></html>';
  const { text, links } = JT.htmlToTextAndLinks(html, "https://acme.example/jobs/1");
  assert.ok(text.includes("Hello world & friends"), text);
  assert.ok(!text.includes("bad"));
  const cand = JT.employerLinkCandidates(links, "https://acme.example/jobs/1");
  assert.equal(cand.length, 1);
  assert.ok(cand[0].includes("other.example/careers"));
});

test("workday URL conversion", () => {
  assert.equal(
    JT.workdayCxsUrl("https://acme.wd3.myworkdayjobs.com/en-US/Careers/Job/Req-123_Software-Engineer?src=7603"),
    "https://acme.wd3.myworkdayjobs.com/wday/cxs/acme/Careers/job/Req-123_Software-Engineer");
  assert.equal(JT.workdayCxsUrl("https://example.com/jobs"), null);
});

test("model scoring/candidates mirror desktop", () => {
  assert.ok(JT.modelScore("openai/gpt-oss-120b") > JT.modelScore("llama-3.1-8b-instruct"));
  assert.ok(JT.modelScore("llama-3.1-8b-instruct") > JT.modelScore("whisper-large"));
  assert.equal(JT.isTextGenerationModel("whisper-1"), false);
  assert.equal(JT.isTextGenerationModel("openai/gpt-oss-120b"), true);
});

test("callAiForLetter with mocked fetch (auto model)", async () => {
  const calls = [];
  const fetchFn = async (url, opts) => {
    calls.push({ url, opts });
    if (url.endsWith("/models")) {
      return { ok: true, status: 200, json: async () => ({ data: [{ id: "llama-3.1-8b-instruct" }, { id: "openai/gpt-oss-120b" }, { id: "whisper-1" }] }), text: async () => "" };
    }
    return {
      ok: true, status: 200,
      text: async () => JSON.stringify({ choices: [{ message: { content: JSON.stringify({
        company_name: "ASML", recipient_type: "company", recipient_name: "ASML",
        job_title: "Engineer", body: "Dear ASML Hiring Team, I fit this role.\n\nSecond para.",
      }) } }] }),
      json: async () => ({}),
    };
  };
  const result = await JT.callAiForLetter({
    prompt: "PROMPT",
    cvText: "CV text",
    jobText: "Job text",
    config: { base_url: "https://api.groq.com/openai/v1/chat/completions", model: "auto", api_key: "gsk_test" },
    fetchFn,
  });
  assert.equal(result.model, "openai/gpt-oss-120b");
  assert.equal(result.body, "I fit this role.\n\nSecond para.");
  const chat = calls.find((c) => c.url.endsWith("/chat/completions"));
  assert.ok(chat.url.startsWith("https://api.groq.com/openai/v1/chat/completions"), chat.url);
  const payload = JSON.parse(chat.opts.body);
  assert.ok(payload.messages[0].content.includes("PROMPT"));
  assert.ok(payload.messages[1].content.includes("<cv_data>\nCV text\n</cv_data>"));
});

test("callAiForLetter rejects missing key and non-https base", async () => {
  await assert.rejects(
    JT.callAiForLetter({ prompt: "p", cvText: "c", jobText: "j", config: { api_key: "", base_url: "https://x.example/v1", model: "m" }, fetchFn: async () => ({}) }),
    /No AI API key/);
  await assert.rejects(
    JT.callAiForLetter({ prompt: "p", cvText: "c", jobText: "j", config: { api_key: "k", base_url: "http://api.example.com/v1", model: "m" }, fetchFn: async () => ({}) }),
    /must use https/);
});

test("cover letter filename stem", () => {
  const stem = JT.coverLetterStem(
    { company: "ASML", recipient: "Jane Smith", recipient_type: "person", role: "Software Engineer" }, "", "");
  assert.equal(stem, "Jane_Smith_ASML_Software_Engineer_CoverLetter");
});

test("isValidUrl", () => {
  assert.equal(JT.isValidUrl("https://example.com/jobs/1"), true);
  assert.equal(JT.isValidUrl("example.com/jobs"), false);
  assert.equal(JT.isValidUrl("https://exa mple.com"), false);
  assert.equal(JT.isValidUrl(""), false);
});

test("decodeTextBytes handles utf-16le BOM and windows-1252", () => {
  const enc = new TextEncoder();
  const u16 = Array.from(enc.encode("a,b")).flatMap((ch) => [ch, 0]);
  const le = new Uint8Array([0xff, 0xfe, ...u16]);
  assert.equal(JT.decodeTextBytes(le), "a,b");
  const w1252 = new Uint8Array([0xe9]); // é in windows-1252 (invalid utf-8 start)
  assert.equal(JT.decodeTextBytes(w1252), "é");
});
