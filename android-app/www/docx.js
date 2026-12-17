/*
 * Minimal ZIP + DOCX template filling for the browser/WebView.
 *
 * Ports write_filled_docx() from app_core.py: read every entry of the
 * template .docx, replace the date/salutation/body paragraphs and the
 * contact-detail placeholders in word/document.xml (and the mailto:
 * target in word/_rels/document.xml.rels), and write a new .docx.
 * All other template entries are preserved byte-for-byte; only
 * word/document.xml is processed (keep placeholders in the body, not
 * in a Word header part). Output entries are written stored (no
 * compression), which Word accepts and which needs no compression
 * stream; inflation uses DecompressionStream (deflate-raw).
 *
 * Exported as global `JT_DOCX` in the browser, CommonJS in Node tests.
 * Keep behaviour in sync with app_core.write_filled_docx.
 */
(function (global) {
  "use strict";

  const encoder = new TextEncoder();
  const decoder = new TextDecoder("utf-8");

  // ------------------------------------------------------------------ crc32
  const CRC_TABLE = (() => {
    const table = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
    return table;
  })();
  function crc32(bytes) {
    let crc = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
    return (crc ^ 0xffffffff) >>> 0;
  }

  async function inflateRaw(bytes) {
    if (typeof DecompressionStream === "undefined") {
      throw new Error("This browser lacks DecompressionStream, needed to read the DOCX template. Use the desktop app to generate the letter.");
    }
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }

  // ------------------------------------------------------------------ zip read
  function readZipEntries(bytes) {
    const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    const view = new DataView(b.buffer, b.byteOffset, b.byteLength);
    // Find End Of Central Directory record (scan last 64 KiB + comment).
    let eocd = -1;
    const min = Math.max(0, b.length - 65557);
    for (let i = b.length - 22; i >= min; i--) {
      if (view.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) throw new Error("Template is not a valid ZIP/DOCX file.");
    const count = view.getUint16(eocd + 10, true);
    let offset = view.getUint32(eocd + 16, true);
    const entries = [];
    for (let n = 0; n < count; n++) {
      if (view.getUint32(offset, true) !== 0x02014b50) throw new Error("Template ZIP central directory is corrupt.");
      const method = view.getUint16(offset + 10, true);
      const compSize = view.getUint32(offset + 20, true);
      const nameLen = view.getUint16(offset + 28, true);
      const extraLen = view.getUint16(offset + 30, true);
      const commentLen = view.getUint16(offset + 32, true);
      const localOffset = view.getUint32(offset + 42, true);
      const name = decoder.decode(b.subarray(offset + 46, offset + 46 + nameLen));
      entries.push({ name, method, compSize, localOffset });
      offset += 46 + nameLen + extraLen + commentLen;
    }
    return entries;
  }

  async function unzipAll(bytes) {
    const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    const view = new DataView(b.buffer, b.byteOffset, b.byteLength);
    const entries = readZipEntries(b);
    const out = [];
    for (const e of entries) {
      if (view.getUint32(e.localOffset, true) !== 0x04034b50) throw new Error(`Template entry ${e.name} has a bad local header.`);
      const nameLen = view.getUint16(e.localOffset + 26, true);
      const extraLen = view.getUint16(e.localOffset + 28, true);
      const start = e.localOffset + 30 + nameLen + extraLen;
      const compressed = b.subarray(start, start + e.compSize);
      const data = e.method === 0 ? compressed.slice() : e.method === 8 ? await inflateRaw(compressed) : (() => { throw new Error(`Unsupported ZIP compression method ${e.method} in template.`); })();
      out.push({ name: e.name, data });
    }
    return out;
  }

  // ------------------------------------------------------------------ zip write (stored)
  function dosDateTime(d) {
    const date = ((d.getFullYear() - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate();
    const time = (d.getHours() << 11) | (d.getMinutes() << 5) | Math.floor(d.getSeconds() / 2);
    return { date, time };
  }
  function writeStoredZip(entries) {
    // Fixed timestamp keeps output deterministic.
    const { date, time } = dosDateTime(new Date(2020, 0, 1, 0, 0, 0));
    const chunks = [];
    const centrals = [];
    let offset = 0;
    const push = (bytes) => { chunks.push(bytes); offset += bytes.length; };
    for (const entry of entries) {
      const nameBytes = encoder.encode(entry.name);
      const data = entry.data;
      const crc = crc32(data);
      const local = new DataView(new ArrayBuffer(30));
      local.setUint32(0, 0x04034b50, true);
      local.setUint16(4, 20, true);
      local.setUint16(6, 0x0800, true); // UTF-8 filename flag
      local.setUint16(8, 0, true); // stored
      local.setUint16(10, time, true);
      local.setUint16(12, date, true);
      local.setUint32(14, crc, true);
      local.setUint32(18, data.length, true);
      local.setUint32(22, data.length, true);
      local.setUint16(26, nameBytes.length, true);
      local.setUint16(28, 0, true);
      push(new Uint8Array(local.buffer));
      push(nameBytes);
      push(data);

      const central = new DataView(new ArrayBuffer(46));
      central.setUint32(0, 0x02014b50, true);
      central.setUint16(4, 20, true);
      central.setUint16(6, 20, true);
      central.setUint16(8, 0x0800, true);
      central.setUint16(10, 0, true);
      central.setUint16(12, time, true);
      central.setUint16(14, date, true);
      central.setUint32(16, crc, true);
      central.setUint32(20, data.length, true);
      central.setUint32(24, data.length, true);
      central.setUint16(28, nameBytes.length, true);
      central.setUint32(42, offset - 30 - nameBytes.length - data.length, true);
      centrals.push(new Uint8Array(central.buffer), nameBytes);
    }
    const centralStart = offset;
    let centralSize = 0;
    for (const c of centrals) { push(c); centralSize += c.length; }
    const eocd = new DataView(new ArrayBuffer(22));
    eocd.setUint32(0, 0x06054b50, true);
    eocd.setUint16(8, entries.length, true);
    eocd.setUint16(10, entries.length, true);
    eocd.setUint32(12, centralSize, true);
    eocd.setUint32(16, centralStart, true);
    push(new Uint8Array(eocd.buffer));
    const out = new Uint8Array(offset);
    let pos = 0;
    for (const c of chunks) { out.set(c, pos); pos += c.length; }
    return out;
  }

  // ------------------------------------------------------------------ docx fill
  function escapeXmlText(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }
  function escapeXmlAttr(s) {
    return escapeXmlText(s).replace(/"/g, "&quot;");
  }
  function unescapeXml(s) {
    return String(s)
      .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"')
      .replace(/&apos;/g, "'").replace(/&#x([0-9a-fA-F]+);/g, (_, n) => String.fromCodePoint(parseInt(n, 16)))
      .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(+n))
      .replace(/&amp;/g, "&");
  }
  function paragraphText(paragraphXml) {
    let out = "";
    const re = /<w:t[^>]*>(.*?)<\/w:t>/gs;
    let m;
    while ((m = re.exec(paragraphXml))) out += unescapeXml(m[1]);
    return out;
  }
  function buildDocxParagraph(originalXml, text) {
    const open = (originalXml.match(/^<w:p\b[^>]*>/) || ["<w:p>"])[0];
    const ppr = (originalXml.match(/<w:pPr>[\s\S]*?<\/w:pPr>/) || [""])[0];
    const rpr = (originalXml.match(/<w:rPr>[\s\S]*?<\/w:rPr>/) || [""])[0];
    const normalized = String(text).replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    const runs = [];
    normalized.split("\n").forEach((line, i) => {
      if (i) runs.push(`<w:r>${rpr}<w:br/></w:r>`);
      runs.push(`<w:r>${rpr}<w:t xml:space="preserve">${escapeXmlText(line)}</w:t></w:r>`);
    });
    return `${open}${ppr}${runs.join("")}</w:p>`;
  }
  const PARA_RE = /<w:p\b[^>]*>[\s\S]*?<\/w:p>/g;

  function replaceDocxParagraph(xml, marker, paragraphs) {
    const found = [...xml.matchAll(PARA_RE)].map((m) => m[0]).filter((p) => p.includes(marker) || paragraphText(p).includes(marker));
    if (!found.length) throw new Error(`The cover-letter template is missing the marker: ${marker}`);
    const original = found[0];
    const replacements = paragraphs.map((t) => buildDocxParagraph(original, t)).join("");
    return xml.replace(original, replacements);
  }

  function replaceDocxDetail(xml, marker, value) {
    return xml.replace(PARA_RE, (paragraphXml) => {
      const visible = paragraphText(paragraphXml);
      if (!visible.includes(marker)) return paragraphXml;
      if (paragraphXml.includes(marker)) {
        return paragraphXml.split(marker).join(escapeXmlText(value));
      }
      // Marker split across runs: map offsets in visible text back to runs.
      const nodes = [];
      const re = /<w:t[^>]*>(.*?)<\/w:t>/gs;
      let m, pos = 0;
      while ((m = re.exec(paragraphXml))) {
        const nodeText = unescapeXml(m[1]);
        nodes.push({
          start: pos, end: pos + nodeText.length,
          innerStart: m.index + m[0].indexOf(">") + 1,
          innerEnd: m.index + m[0].length - "</w:t>".length,
          text: nodeText, next: nodeText,
        });
        pos += nodeText.length;
      }
      const starts = [];
      for (let i = visible.indexOf(marker); i >= 0; i = visible.indexOf(marker, i + 1)) starts.push(i);
      if (!starts.length) return buildDocxParagraph(paragraphXml, visible.split(marker).join(value));
      for (const occStart of starts.slice().reverse()) {
        const occEnd = occStart + marker.length;
        let first = true;
        for (const node of nodes) {
          if (node.end <= occStart || node.start >= occEnd) continue;
          const ls = Math.max(occStart, node.start) - node.start;
          const le = Math.min(occEnd, node.end) - node.start;
          const insertion = first ? value : "";
          first = false;
          node.next = node.next.slice(0, ls) + insertion + node.next.slice(le);
        }
      }
      let result = paragraphXml;
      for (const node of nodes.slice().reverse()) {
        result = result.slice(0, node.innerStart) + escapeXmlText(node.next) + result.slice(node.innerEnd);
      }
      return result;
    });
  }

  const TEMPLATE_DATE_MARKER = "[Date in";
  const TEMPLATE_SALUTATION_MARKER = "[Company/Hirer Name]";
  const TEMPLATE_BODY_MARKER = "[Body here]";
  const TEMPLATE_DETAIL_MARKERS = {
    name: "[Your Name]",
    email: "[your.email@example.com]",
    phone: "[Your Phone Number]",
    location: "[City, Country]",
  };

  async function fillDocx(templateBytes, { dateText, salutation, body, userDetails }) {
    const entries = await unzipAll(templateBytes);
    const docEntry = entries.find((e) => e.name === "word/document.xml");
    if (!docEntry) throw new Error("The cover-letter template is missing word/document.xml.");
    let xml = decoder.decode(docEntry.data);
    xml = replaceDocxParagraph(xml, TEMPLATE_DATE_MARKER, [dateText]);
    xml = replaceDocxParagraph(xml, TEMPLATE_SALUTATION_MARKER, [salutation]);
    const normalizedBody = String(body).replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    const bodyParagraphs = normalizedBody.split(/\n[ \t]*\n/).filter((p) => p.trim());
    if (!bodyParagraphs.length) throw new Error("The generated letter body is empty.");
    xml = replaceDocxParagraph(xml, TEMPLATE_BODY_MARKER, bodyParagraphs);

    const JT = global.JT;
    const details = userDetails && JT ? JT.normalizeUserDetails(userDetails) : (userDetails || {});
    for (const [key, marker] of Object.entries(TEMPLATE_DETAIL_MARKERS)) {
      if (details[key]) xml = replaceDocxDetail(xml, marker, details[key]);
    }
    const outEntries = entries.map((e) => {
      if (e.name === "word/document.xml") return { name: e.name, data: encoder.encode(xml) };
      if (e.name === "word/_rels/document.xml.rels" && details.email) {
        const text = decoder.decode(e.data)
          .split("mailto:your.email@example.com")
          .join(`mailto:${escapeXmlAttr(details.email)}`);
        return { name: e.name, data: encoder.encode(text) };
      }
      return e;
    });
    return writeStoredZip(outEntries);
  }

  const api = {
    crc32, readZipEntries, unzipAll, writeStoredZip, fillDocx,
    paragraphText, buildDocxParagraph, replaceDocxParagraph, replaceDocxDetail,
    TEMPLATE_DATE_MARKER, TEMPLATE_SALUTATION_MARKER, TEMPLATE_BODY_MARKER, TEMPLATE_DETAIL_MARKERS,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else global.JT_DOCX = api;
})(typeof window !== "undefined" ? window : globalThis);
