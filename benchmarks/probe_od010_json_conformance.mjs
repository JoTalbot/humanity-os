/**
 * Independent JavaScript raw-byte conformance runner for OD-010.
 *
 * Research-only. Uses a small recursive-descent parser because JSON.parse()
 * discards duplicate object keys before callers can inspect them.
 * Run: node benchmarks/probe_od010_json_conformance.mjs
 */
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const MAX_SAFE = Number.MAX_SAFE_INTEGER;
const vectorPath = path.join(path.dirname(fileURLToPath(import.meta.url)), "od010_json_conformance_vectors.json");

class ProfileError extends Error {}

function assertScalarString(value) {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(i + 1);
      if (!(next >= 0xdc00 && next <= 0xdfff)) throw new ProfileError("unpaired high surrogate");
      i += 1;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      throw new ProfileError("unpaired low surrogate");
    }
  }
}

function parseWire(bytes) {
  let text;
  try {
    text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
  } catch {
    throw new ProfileError("input is not valid UTF-8");
  }
  if (text.charCodeAt(0) === 0xfeff) throw new ProfileError("UTF-8 BOM is not allowed");

  let i = 0;
  const ws = () => { while (/[\t\n\r ]/.test(text[i] ?? "\0")) i += 1; };
  const string = () => {
    const start = i;
    if (text[i] !== '"') throw new ProfileError("expected string");
    i += 1;
    while (i < text.length) {
      const c = text[i];
      if (c === '"') {
        i += 1;
        let value;
        try { value = JSON.parse(text.slice(start, i)); }
        catch { throw new ProfileError("invalid JSON string"); }
        assertScalarString(value);
        return value;
      }
      if (c === "\\") {
        i += 1;
        if (i >= text.length) throw new ProfileError("unterminated escape");
        if (text[i] === "u") {
          const hex = text.slice(i + 1, i + 5);
          if (!/^[0-9a-fA-F]{4}$/.test(hex)) throw new ProfileError("invalid unicode escape");
          i += 5;
          continue;
        }
        if (!/["\\/bfnrt]/.test(text[i])) throw new ProfileError("invalid escape");
      } else if (c.charCodeAt(0) < 0x20) {
        throw new ProfileError("unescaped control character");
      }
      i += 1;
    }
    throw new ProfileError("unterminated string");
  };

  const value = () => {
    ws();
    const c = text[i];
    if (c === '"') return string();
    if (c === "{") {
      i += 1;
      ws();
      const out = Object.create(null);
      const seen = new Set();
      if (text[i] === "}") { i += 1; return out; }
      while (true) {
        ws();
        const key = string();
        if (!/^[\x00-\x7f]*$/.test(key)) throw new ProfileError("object keys must be ASCII");
        if (seen.has(key)) throw new ProfileError("duplicate object key");
        seen.add(key);
        ws();
        if (text[i] !== ":") throw new ProfileError("expected colon");
        i += 1;
        out[key] = value();
        ws();
        if (text[i] === "}") { i += 1; return out; }
        if (text[i] !== ",") throw new ProfileError("expected comma");
        i += 1;
      }
    }
    if (c === "[") {
      i += 1;
      ws();
      const out = [];
      if (text[i] === "]") { i += 1; return out; }
      while (true) {
        out.push(value());
        ws();
        if (text[i] === "]") { i += 1; return out; }
        if (text[i] !== ",") throw new ProfileError("expected comma");
        i += 1;
      }
    }
    for (const [token, result] of [["true", true], ["false", false], ["null", null]]) {
      if (text.startsWith(token, i)) { i += token.length; return result; }
    }
    const match = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(text.slice(i));
    if (match) {
      i += match[0].length;
      if (!/^(?:0|[1-9]\d*)$/.test(match[0])) throw new ProfileError("integer-only profile");
      const n = Number(match[0]);
      if (!Number.isSafeInteger(n) || n < 0 || n > MAX_SAFE) throw new ProfileError("integer outside 0..2^53-1");
      return n;
    }
    throw new ProfileError("invalid JSON value");
  };

  const parsed = value();
  ws();
  if (i !== text.length) throw new ProfileError("trailing input");
  return parsed;
}

function canonicalString(value) {
  if (typeof value === "string") {
    assertScalarString(value);
    return JSON.stringify(value);
  }
  if (value === null || typeof value === "boolean") return JSON.stringify(value);
  if (typeof value === "number") {
    if (!Number.isSafeInteger(value) || value < 0 || value > MAX_SAFE) throw new ProfileError("unsafe number");
    return String(value);
  }
  if (Array.isArray(value)) return "[" + value.map(canonicalString).join(",") + "]";
  if (typeof value === "object") {
    const keys = Object.keys(value);
    if (keys.some((key) => !/^[\x00-\x7f]*$/.test(key))) throw new ProfileError("object keys must be ASCII");
    keys.sort();
    return "{" + keys.map((key) => JSON.stringify(key) + ":" + canonicalString(value[key])).join(",") + "}";
  }
  throw new ProfileError("unsupported value type");
}

function peakRssMeasurement() {
  // Node documents process.resourceUsage().maxRSS in KiB.
  const raw = process.resourceUsage().maxRSS;
  return {
    peak_rss_raw: raw,
    peak_rss_raw_unit: "kibibytes",
    peak_rss_bytes: raw * 1024,
  };
}

async function main() {
  if (process.argv.length === 4 && process.argv[2] === "--raw-input") {
    const raw = await readFile(process.argv[3]);
    const parsed = parseWire(raw);
    const canonical = canonicalString(parsed);
    const canonicalBytes = Buffer.from(canonical, "utf8");
    console.log(JSON.stringify({
      accepted: true,
      input_bytes: raw.length,
      canonical_bytes: canonicalBytes.length,
      sha256: createHash("sha256").update(canonicalBytes).digest("hex"),
      ...peakRssMeasurement(),
      cpu_user_microseconds: process.resourceUsage().userCPUTime,
      cpu_system_microseconds: process.resourceUsage().systemCPUTime,
    }));
    return;
  }
  const vectors = JSON.parse(await readFile(vectorPath, "utf8"));
  for (const vector of vectors.accepted) {
    const raw = vector.raw_json ?? vector.canonical_utf8;
    const parsed = parseWire(Buffer.from(raw, "utf8"));
    const canonical = canonicalString(parsed);
    const digest = createHash("sha256").update(Buffer.from(canonical, "utf8")).digest("hex");
    if (canonical !== vector.canonical_utf8 || digest !== vector.sha256) {
      throw new Error(`accepted vector mismatch: ${vector.id}`);
    }
    console.log(`ACCEPT ${vector.id} sha256=${digest}`);
  }
  for (const vector of vectors.rejected) {
    try {
      const raw = vector.raw_utf8_hex ? Buffer.from(vector.raw_utf8_hex, "hex") : Buffer.from(vector.raw_json, "utf8");
      parseWire(raw);
    } catch (error) {
      if (!(error instanceof ProfileError)) throw error;
      console.log(`REJECT ${vector.id}`);
      continue;
    }
    throw new Error(`negative vector unexpectedly accepted: ${vector.id}`);
  }
  console.log(`PASS accepted=${vectors.accepted.length} rejected=${vectors.rejected.length} total=${vectors.accepted.length + vectors.rejected.length}`);
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
