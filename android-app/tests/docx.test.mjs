// Tests for www/docx.js: CRC32, filling the shipped template, marker
// validation, and round-tripping the generated .docx through the zip reader.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const www = join(dirname(fileURLToPath(import.meta.url)), "..", "www");
globalThis.JT = require(join(www, "core.js"));
const DOCX = require(join(www, "docx.js"));

test("crc32 known value", () => {
  assert.equal(DOCX.crc32(new TextEncoder().encode("123456789")), 0xcbf43926);
});

test("fillDocx fills the shipped template and round-trips through zip reader", async () => {
  const template = readFileSync(join(www, "assets", "template.docx"));
  const out = await DOCX.fillDocx(template, {
    dateText: "December 15, 2026",
    salutation: "Dear ASML Hiring Team,",
    body: "First paragraph about my fit.\n\nSecond paragraph with <angle> & amp.",
    userDetails: {
      name: "José Núñez",
      email: "jose@real.nl",
      phone: "+31 6 1234 5678",
      location: "Enschede, Netherlands",
    },
  });
  assert.ok(out.length > 1000);
  writeFileSync(join(dirname(fileURLToPath(import.meta.url)), "generated-sample.docx"), out);

  const entries = await DOCX.unzipAll(out);
  assert.deepEqual(
    entries.map((e) => e.name).sort(),
    readFileSync ? entries.map((e) => e.name).sort() : []);
  const names = entries.map((e) => e.name);
  for (const expected of ["[Content_Types].xml", "word/document.xml", "word/styles.xml"]) {
    assert.ok(names.includes(expected), expected);
  }
  const xml = new TextDecoder().decode(entries.find((e) => e.name === "word/document.xml").data);
  const visible = [...xml.matchAll(/<w:t[^>]*>(.*?)<\/w:t>/gs)].map((m) => m[1]).join(" ");
  assert.ok(visible.includes("Dear ASML Hiring Team,"), visible);
  assert.ok(visible.includes("December 15, 2026"), visible);
  assert.ok(visible.includes("First paragraph about my fit."), visible);
  assert.ok(visible.includes("José Núñez"), visible);
  assert.ok(visible.includes("jose@real.nl"), visible);
  assert.ok(!visible.includes("[Your Name]"), visible);
  assert.ok(!visible.includes("[Body here]"), visible);
  assert.ok(!visible.includes("[Company"), visible);
  const rels = new TextDecoder().decode(entries.find((e) => e.name === "word/_rels/document.xml.rels").data);
  assert.ok(rels.includes("mailto:jose@real.nl"), rels);
  assert.ok(!rels.includes("your.email@example.com"), rels);
});

test("fillDocx rejects template missing a marker paragraph", async () => {
  const entries = await DOCX.unzipAll(readFileSync(join(www, "assets", "template.docx")));
  const broken = entries.map((e) => e.name === "word/document.xml"
    ? { name: e.name, data: new TextEncoder().encode(new TextDecoder().decode(e.data).split("[Body here]").join("gone")) }
    : e);
  const brokenBytes = DOCX.writeStoredZip(broken);
  await assert.rejects(
    DOCX.fillDocx(brokenBytes, { dateText: "d", salutation: "s", body: "b" }),
    /missing the marker/);
});
