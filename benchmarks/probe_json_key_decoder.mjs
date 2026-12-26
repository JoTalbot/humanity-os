#!/usr/bin/env node
/**
 * Compare JSON.parse-per-key and a small manual JSON string-token decoder.
 * The native JSON.parse remains responsible for full JSON grammar/value parsing.
 */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";

const MEMORY_CHILD_TIMEOUT_MS = 30_000;
import { performance } from "node:perf_hooks";

const JSON_LITERAL_RE = /(?:true|false|null)/y;
const JSON_NUMBER_RE = /-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/y;
const MAX_NESTING_DEPTH = 128;

const SIMPLE_ESCAPES = Object.freeze({
  '"': '"',
  "\\": "\\",
  "/": "/",
  b: "\b",
  f: "\f",
  n: "\n",
  r: "\r",
  t: "\t",
});

function decodeJsonString(token, hasEscape = undefined) {
  if (token.length < 2 || token[0] !== '"' || token.at(-1) !== '"') {
    throw new SyntaxError("invalid JSON string token");
  }
  const raw = token.slice(1, -1);
  if (!(hasEscape ?? raw.includes("\\"))) {
    for (let i = 0; i < raw.length; i += 1) {
      if (raw.charCodeAt(i) < 0x20) throw new SyntaxError("unescaped control character");
    }
    return raw;
  }
  let result = "";
  for (let i = 0; i < raw.length; i += 1) {
    const char = raw[i];
    if (char !== "\\") {
      if (char.charCodeAt(0) < 0x20) throw new SyntaxError("unescaped control character");
      result += char;
      continue;
    }
    const escaped = raw[++i];
    if (Object.hasOwn(SIMPLE_ESCAPES, escaped)) {
      result += SIMPLE_ESCAPES[escaped];
      continue;
    }
    if (escaped !== "u" || i + 4 >= raw.length) throw new SyntaxError("invalid JSON escape");
    const hex = raw.slice(i + 1, i + 5);
    if (!/^[0-9a-fA-F]{4}$/.test(hex)) throw new SyntaxError("invalid Unicode escape");
    result += String.fromCharCode(Number.parseInt(hex, 16));
    i += 4;
  }
  return result;
}

function assertNoDuplicates(source, decodeKey, onObjectComplete = undefined) {
  let index = 0;
  const fail = (message) => { throw new SyntaxError(message + " at code-unit-offset " + index); };
  const whitespace = () => { while (/[\t\n\r ]/.test(source[index] ?? "")) index += 1; };
  function stringToken(decode = true) {
    const start = index;
    let hasEscape = false;
    if (source[index] !== '"') fail("expected JSON string");
    index += 1;
    while (index < source.length) {
      const char = source[index];
      if (char === '"') {
        index += 1;
        return decode ? decodeKey(source.slice(start, index), hasEscape) : undefined;
      }
      if (char === "\\") {
        hasEscape = true;
        index += 1;
        if (index >= source.length) fail("unterminated escape");
        if (source[index] === "u") index += 5;
        else index += 1;
        continue;
      }
      if (char.charCodeAt(0) < 0x20) fail("unescaped control character");
      index += 1;
    }
    fail("unterminated JSON string");
  }
  function value(depth = 1) {
    whitespace();
    const char = source[index];
    if ((char === "{" || char === "[") && depth > MAX_NESTING_DEPTH) {
      fail("maximum JSON nesting depth exceeded (" + MAX_NESTING_DEPTH + ")");
    }
    if (char === "{") {
      index += 1;
      whitespace();
      const keys = new Set();
      if (source[index] === "}") { index += 1; onObjectComplete?.({ object_member_count: 0, memory: process.memoryUsage() }); return; }
      while (true) {
        whitespace();
        const key = stringToken();
        if (keys.has(key)) fail("duplicate object member " + JSON.stringify(key));
        keys.add(key);
        whitespace();
        if (source[index] !== ":") fail("expected colon");
        index += 1;
        value(depth + 1);
        whitespace();
        if (source[index] === "}") { index += 1; onObjectComplete?.({ object_member_count: keys.size, memory: process.memoryUsage() }); return; }
        if (source[index] !== ",") fail("expected comma or closing brace");
        index += 1;
      }
    }
    if (char === "[") {
      index += 1;
      whitespace();
      if (source[index] === "]") { index += 1; return; }
      while (true) {
        value(depth + 1);
        whitespace();
        if (source[index] === "]") { index += 1; return; }
        if (source[index] !== ",") fail("expected comma or closing bracket");
        index += 1;
      }
    }
    if (char === '"') { stringToken(false); return; }
    // Sticky expressions match at the current cursor without allocating a
    // copy of the entire remaining suffix for every scalar value.
    JSON_LITERAL_RE.lastIndex = index;
    const literal = JSON_LITERAL_RE.exec(source);
    if (literal) { index = JSON_LITERAL_RE.lastIndex; return; }
    JSON_NUMBER_RE.lastIndex = index;
    const number = JSON_NUMBER_RE.exec(source);
    if (number) { index = JSON_NUMBER_RE.lastIndex; return; }
    fail("invalid JSON value");
  }
  value(1);
  whitespace();
  if (index !== source.length) fail("trailing JSON data");
}

const referenceDecoder = (token) => JSON.parse(token);

// Use the manual fast path only when the scanner already knows the key has no
// escapes. Escaped tokens fall back to the native decoder to avoid the slower
// character-by-character escape path; the scanner supplies this bit without a
// second pass over the token.
function hybridDecoder(token, hasEscape = token.includes("\\")) {
  return hasEscape ? referenceDecoder(token) : decodeJsonString(token, false);
}

function verifyDecoderSemantics() {
  const tokens = [
    '"plain"',
    '"quote\\\""',
    '"slash\\\\end"',
    '"line\\nfeed"',
    '"unicode\\u2028"',
    '"pair\\ud83d\\ude42"',
    '"lone\\ud800"',
    '"forward\\/slash"',
  ];
  for (const token of tokens) {
    assert.equal(decodeJsonString(token), referenceDecoder(token));
    assert.equal(hybridDecoder(token), referenceDecoder(token));
  }
  // Deterministic differential corpus over arbitrary UTF-16 code units. JSON.stringify
  // escapes controls and lone surrogates while preserving valid surrogate pairs.
  let state = 0x5eed1234;
  const next = () => {
    state ^= state << 13;
    state ^= state >>> 17;
    state ^= state << 5;
    return state >>> 0;
  };
  for (let sample = 0; sample < 2048; sample += 1) {
    const units = [];
    const length = next() % 48;
    for (let i = 0; i < length; i += 1) units.push(next() & 0xffff);
    const token = JSON.stringify(String.fromCharCode(...units));
    assert.equal(decodeJsonString(token), referenceDecoder(token));
    assert.equal(hybridDecoder(token), referenceDecoder(token));
  }
  for (const malformed of ['"\\x"', '"\\u12x4"', '"\\u123"', '"raw' + String.fromCharCode(10) + 'control"']) {
    assert.throws(() => decodeJsonString(malformed), SyntaxError);
    assert.throws(() => hybridDecoder(malformed), SyntaxError);
  }
  const validScalars = ["true", "false", "null", "0", "-0", "12.34", "1e+2", "-3.5E-2"];
  const invalidScalars = ["truely", "01", "1.", "1e", "--1", "NaN"];
  for (const scalar of validScalars) {
    const text = '{"value":' + scalar + '}';
    assertNoDuplicates(text, referenceDecoder);
    assertNoDuplicates(text, decodeJsonString);
    assertNoDuplicates(text, hybridDecoder);
    JSON.parse(text);
  }
  for (const scalar of invalidScalars) {
    const text = '{"value":' + scalar + '}';
    assert.throws(() => assertNoDuplicates(text, referenceDecoder), SyntaxError);
    assert.throws(() => assertNoDuplicates(text, decodeJsonString), SyntaxError);
    assert.throws(() => assertNoDuplicates(text, hybridDecoder), SyntaxError);
    assert.throws(() => JSON.parse(text), SyntaxError);
  }
  for (const text of [
    '{"a":1,"\\u0061":2}',
    '{"outer":[{"x":1,"\\u0078":2}]}',
  ]) {
    assert.throws(() => assertNoDuplicates(text, referenceDecoder), SyntaxError);
    assert.throws(() => assertNoDuplicates(text, decodeJsonString), SyntaxError);
    assert.throws(() => assertNoDuplicates(text, hybridDecoder), SyntaxError);
  }
  for (const text of [
    '{"a":1,"b":{"x":2},"c":[{"y":3}]}',
    '{"value":"escaped \\\\n and \\\\uD800"}',
  ]) {
    assertNoDuplicates(text, referenceDecoder);
    assertNoDuplicates(text, decodeJsonString);
    assertNoDuplicates(text, hybridDecoder);
    JSON.parse(text);
  }
}

const nestedContainers = (depth) => "[".repeat(depth) + "0" + "]".repeat(depth);
const nestedMixedContainers = (depth) => {
  const openers = Array.from({ length: depth }, (_, index) => index % 2 === 0 ? "[" : '{"x":');
  const closers = [...openers].reverse().map((token) => token === "[" ? "]" : "}");
  return openers.join("") + "0" + closers.join("");
};
for (const decoder of [referenceDecoder, decodeJsonString, hybridDecoder]) {
  assertNoDuplicates(nestedContainers(MAX_NESTING_DEPTH), decoder);
  assert.throws(
    () => assertNoDuplicates(nestedContainers(MAX_NESTING_DEPTH + 1), decoder),
    /maximum JSON nesting depth exceeded/,
  );
  assertNoDuplicates(nestedMixedContainers(MAX_NESTING_DEPTH), decoder);
  assert.throws(
    () => assertNoDuplicates(nestedMixedContainers(MAX_NESTING_DEPTH + 1), decoder),
    /maximum JSON nesting depth exceeded/,
  );
}
// The explicit scanner policy is stricter than native parsing on this boundary.
// Check both arrays-only and alternating array/object documents with native parsing.
assert.doesNotThrow(() => JSON.parse(nestedContainers(MAX_NESTING_DEPTH)));
assert.doesNotThrow(() => JSON.parse(nestedContainers(MAX_NESTING_DEPTH + 1)));
assert.doesNotThrow(() => JSON.parse(nestedMixedContainers(MAX_NESTING_DEPTH)));
assert.doesNotThrow(() => JSON.parse(nestedMixedContainers(MAX_NESTING_DEPTH + 1)));

function makeFlat(count, escaped = false, prefixLength = 0) {
  const prefix = "p".repeat(prefixLength);
  return "{" + Array.from({ length: count }, (_, i) => {
    const rawKey = prefix + "field_" + i;
    const encodedKey = JSON.stringify(rawKey);
    const key = escaped ? encodedKey.replace("f", "\\u0066") : encodedKey;
    return key + ":" + i;
  }).join(",") + "}";
}
function flatWorkload(name, count, { escaped = false, prefixLength = 0, iterations }) {
  const prefixUnits = prefixLength + "field_".length;
  const maxKeyUnits = prefixUnits + String(count - 1).length;
  const totalKeyUnits = Array.from({ length: count }, (_, i) => prefixUnits + String(i).length)
    .reduce((sum, length) => sum + length, 0);
  return {
    name,
    input: makeFlat(count, escaped, prefixLength),
    iterations,
    object_member_count: count,
    max_key_utf16_units: maxKeyUnits,
    total_key_utf16_units: totalKeyUnits,
  };
}
function duplicateFlatWorkload(name, count, duplicatePosition, iterations) {
  const keys = duplicatePosition === "early"
    ? ["field_0", "field_0", ...Array.from({ length: count - 2 }, (_, i) => "field_" + (i + 2))]
    : [...Array.from({ length: count - 1 }, (_, i) => "field_" + i), "field_0"];
  const input = "{" + keys.map((key, index) => JSON.stringify(key) + ":" + index).join(",") + "}";
  const keyLengths = keys.map((key) => key.length);
  return {
    name,
    input,
    iterations,
    object_member_count: count,
    max_key_utf16_units: Math.max(...keyLengths),
    total_key_utf16_units: keyLengths.reduce((sum, length) => sum + length, 0),
    expected_duplicate: true,
    duplicate_position: duplicatePosition,
  };
}

function measureDuplicateRejection(fn, input, iterations, rounds) {
  const expectReject = () => {
    try {
      fn(input);
    } catch (error) {
      if (error instanceof SyntaxError) return;
      throw error;
    }
    throw new Error("duplicate-key preflight unexpectedly accepted input");
  };
  for (let i = 0; i < 2; i += 1) expectReject();
  const samples = [];
  for (let round = 0; round < rounds; round += 1) {
    const start = performance.now();
    for (let i = 0; i < iterations; i += 1) expectReject();
    samples.push((performance.now() - start) / iterations);
  }
  return median(samples);
}

function makeNested(depth) {
  let value = "0";
  for (let i = 0; i < depth; i += 1) value = '{"level_' + i + '":' + value + "}";
  return value;
}
function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)];
}
function measure(fn, input, iterations, rounds) {
  for (let i = 0; i < 2; i += 1) fn(input);
  const samples = [];
  for (let round = 0; round < rounds; round += 1) {
    const start = performance.now();
    for (let i = 0; i < iterations; i += 1) fn(input);
    samples.push((performance.now() - start) / iterations);
  }
  return median(samples);
}

verifyDecoderSemantics();
const smoke = process.argv.includes("--smoke") || process.argv.includes("--memory-timeout-probe");
const memoryMode = process.argv.includes("--memory");
const rounds = smoke ? 2 :  nine();
function nine() { return 9; }
const cases = [
  flatWorkload("flat-100", 100, { iterations: smoke ? 1 : 100 }),
  flatWorkload("flat-1000", 1000, { iterations: smoke ? 1 : 30 }),
  flatWorkload("flat-10000", 10000, { iterations: smoke ? 1 : 5 }),
  flatWorkload("escaped-flat-1000", 1000, { escaped: true, iterations: smoke ? 1 : 30 }),
  {
    name: "nested-32",
    input: makeNested(32),
    iterations: smoke ? 1 : 100,
    object_member_count: 32,
    max_key_utf16_units: 8,
    total_key_utf16_units: Array.from({ length: 32 }, (_, i) => ("level_" + i).length)
      .reduce((sum, length) => sum + length, 0),
  },
];
// Keep stress workloads out of the short CI smoke path. The default run adds a
// much wider object and long common-prefix keys to expose Set/cardinality and
// key-retention costs that the small smoke fixtures intentionally avoid.
const duplicateCases = [];
if (!smoke && !memoryMode) {
  cases.push(
    flatWorkload("wide-50000", 50000, { iterations: 2 }),
    flatWorkload("long-prefix-1000", 1000, { prefixLength: 256, iterations: 10 }),
  );
  duplicateCases.push(
    duplicateFlatWorkload("duplicate-early-50000", 50000, "early", 2),
    duplicateFlatWorkload("duplicate-late-50000", 50000, "late", 2),
  );
}
// Prove that both stress inputs are syntactically valid JSON but rejected
// by every duplicate-key preflight implementation at the intended position.
for (const workload of duplicateCases) {
  for (const decoder of [referenceDecoder, decodeJsonString, hybridDecoder]) {
    assert.throws(
      () => assertNoDuplicates(workload.input, decoder),
      /duplicate object member/,
    );
  }
  assert.doesNotThrow(() => JSON.parse(workload.input));
}

// Isolated-process memory experiment. The parent starts a fresh Node/V8
// process for every decoder/trial; each child owns one scan and exits before
// the next trial. Trial order rotates to reduce systematic order bias.
const memoryWorkerArg = process.argv.indexOf("--memory-worker");
const memoryWorker = memoryWorkerArg >= 0 ? process.argv[memoryWorkerArg + 1] : null;
const decoderByName = new Map([
  ["reference", referenceDecoder],
  ["manual", decodeJsonString],
  ["hybrid", hybridDecoder],
]);
function spawnMemoryChild(args, timeoutMs = MEMORY_CHILD_TIMEOUT_MS) {
  return spawnSync(process.execPath, args, {
    encoding: "utf8",
    maxBuffer: 1024 * 1024,
    timeout: timeoutMs,
  });
}

if (process.argv.includes("--memory-timeout-probe")) {
  const child = spawnMemoryChild(["-e", "setTimeout(() => {}, 1000)"], 25);
  if (child.error?.code !== "ETIMEDOUT") {
    throw new Error("memory child timeout probe did not produce ETIMEDOUT");
  }
  process.stdout.write(JSON.stringify({
    timeout_ms: 25,
    error_code: child.error.code,
    terminated: child.status === null && child.signal === "SIGTERM",
  }) + "\n");
  process.exit(0);
}
if (memoryWorker) {
  if (typeof global.gc !== "function") throw new Error("memory worker requires --expose-gc");
  const decoder = decoderByName.get(memoryWorker);
  if (!decoder) throw new Error("unknown memory worker decoder: " + memoryWorker);
  const input = makeFlat(50000);
  global.gc();
  const baseline = process.memoryUsage();
  let duringScan;
  assertNoDuplicates(input, decoder, (snapshot) => { duringScan = snapshot; });
  global.gc();
  const afterGc = process.memoryUsage();
  if (!duringScan || duringScan.object_member_count !== 50000) {
    throw new Error("memory worker did not observe the 50,000-key root Set");
  }
  process.stdout.write(JSON.stringify({
    decoder: memoryWorker,
    object_member_count: duringScan.object_member_count,
    baseline_heap_used_bytes: baseline.heapUsed,
    during_scan_heap_used_bytes: duringScan.memory.heapUsed,
    heap_used_delta_bytes: duringScan.memory.heapUsed - baseline.heapUsed,
    baseline_rss_bytes: baseline.rss,
    during_scan_rss_bytes: duringScan.memory.rss,
    rss_delta_bytes: duringScan.memory.rss - baseline.rss,
    post_scan_gc_heap_used_bytes: afterGc.heapUsed,
    post_scan_gc_rss_bytes: afterGc.rss,
  }) + "\n");
  process.exit(0);
}
if (process.argv.includes("--memory")) {
  const names = [...decoderByName.keys()];
  const trials = 5;
  const byDecoder = Object.fromEntries(names.map((name) => [name, []]));
  const trialOrder = [];
  for (let trial = 0; trial < trials; trial += 1) {
    const order = names.map((_, index) => names[(index + trial) % names.length]);
    if (trial % 2 === 1) order.reverse();
    trialOrder.push(order);
    for (const name of order) {
      const child = spawnMemoryChild([
        "--expose-gc", process.argv[1], "--memory-worker", name,
      ]);
      if (child.error || child.status !== 0) {
        const detail = child.error
          ? (child.error.code || child.error.message)
          : child.stderr.trim();
        throw new Error(
          "memory child failed (" + name + ", trial " + trial
          + ", timeout " + MEMORY_CHILD_TIMEOUT_MS + "ms): " + detail,
        );
      }
      byDecoder[name].push({ trial: trial + 1, ...JSON.parse(child.stdout) });
    }
  }
  const median = (values) => {
    const sorted = [...values].sort((a, b) => a - b);
    return sorted[Math.floor(sorted.length / 2)];
  };
  const variants = names.map((name) => {
    const samples = byDecoder[name];
    const metricNames = [
      "baseline_heap_used_bytes", "during_scan_heap_used_bytes", "heap_used_delta_bytes",
      "baseline_rss_bytes", "during_scan_rss_bytes", "rss_delta_bytes",
      "post_scan_gc_heap_used_bytes", "post_scan_gc_rss_bytes",
    ];
    return {
      decoder: name,
      trials: samples,
      medians: Object.fromEntries(metricNames.map((metric) => [
        metric, median(samples.map((sample) => sample[metric])),
      ])),
    };
  });
  process.stdout.write(JSON.stringify({
    benchmark: "synthetic JSON duplicate-key retained-key isolated-process memory comparison",
    node: process.version,
    v8: process.versions.v8,
    object_member_count: 50000,
    trials_per_decoder: trials,
    processes: trials * names.length,
    child_timeout_ms: MEMORY_CHILD_TIMEOUT_MS,
    trial_order: trialOrder,
    measurement: "one fresh Node/V8 child process per decoder per trial; explicit GC before baseline and after scan; root Set sampled while live",
    variants,
    caveat: "isolated processes reduce cross-variant heap/JIT/allocator contamination, but RSS deltas remain process snapshots rather than peak RSS or retained-size accounting; synthetic single-thread workload, not concurrency or production memory bound",
  }, null, 2) + "\n");
  process.exit(0);
}

// Expose workload shape without running timing loops. This lets CI verify the
// default-only stress cases and their deterministic metadata cheaply.
if (process.argv.includes("--list-workloads")) {
  process.stdout.write(JSON.stringify({
    workloads: [...cases, ...duplicateCases].map(({ name, object_member_count, max_key_utf16_units, total_key_utf16_units, expected_duplicate = false, duplicate_position = null }) => ({
      name, object_member_count, max_key_utf16_units, total_key_utf16_units, expected_duplicate, duplicate_position,
    })),
    duplicate_position_fixtures: duplicateCases.length * 4,
  }, null, 2) + "\n");
  process.exit(0);
}
const results = cases.map(({ name, input, iterations }) => {
  const nativeMs = measure((text) => JSON.parse(text), input, iterations, rounds);
  const referenceMs = measure((text) => {
    assertNoDuplicates(text, referenceDecoder);
    JSON.parse(text);
  }, input, iterations, rounds);
  const optimizedMs = measure((text) => {
    assertNoDuplicates(text, decodeJsonString);
    JSON.parse(text);
  }, input, iterations, rounds);
  const hybridMs = measure((text) => {
    assertNoDuplicates(text, hybridDecoder);
    JSON.parse(text);
  }, input, iterations, rounds);
  return {
    name,
    utf8_bytes: Buffer.byteLength(input, "utf8"),
    iterations_per_sample: iterations,
    object_member_count: cases.find((item) => item.name === name).object_member_count,
    max_key_utf16_units: cases.find((item) => item.name === name).max_key_utf16_units,
    total_key_utf16_units: cases.find((item) => item.name === name).total_key_utf16_units,
    native_parse_median_ms: Number(nativeMs.toFixed(6)),
    json_parse_key_preflight_median_ms: Number(referenceMs.toFixed(6)),
    manual_decoder_preflight_median_ms: Number(optimizedMs.toFixed(6)),
    manual_vs_reference_speedup: Number((referenceMs / optimizedMs).toFixed(2)),
    hybrid_decoder_preflight_median_ms: Number(hybridMs.toFixed(6)),
    hybrid_vs_reference_speedup: Number((referenceMs / hybridMs).toFixed(2)),
  };
});
const duplicateRejectionResults = duplicateCases.map(({ name, input, iterations }) => ({
  name,
  object_member_count: 50000,
  json_bytes: Buffer.byteLength(input, "utf8"),
  duplicate_detection_position: name.includes("-early-") ? "second member" : "last member",
  reference_preflight_rejection_median_ms: Number(measureDuplicateRejection((text) => assertNoDuplicates(text, referenceDecoder), input, iterations, rounds).toFixed(6)),
  manual_preflight_rejection_median_ms: Number(measureDuplicateRejection((text) => assertNoDuplicates(text, decodeJsonString), input, iterations, rounds).toFixed(6)),
  hybrid_preflight_rejection_median_ms: Number(measureDuplicateRejection((text) => assertNoDuplicates(text, hybridDecoder), input, iterations, rounds).toFixed(6)),
}));

process.stdout.write(JSON.stringify({
  benchmark: "synthetic JSON duplicate-key decoder comparison",
  node: process.version,
  v8: process.versions.v8,
  rounds,
  warmup_runs: 2,
  correctness_fixtures: "passed",
  decoder_scope: "object member names only",
  differential_string_tokens: 2056,
  scalar_token_fixtures: 14,
  max_nesting_depth: MAX_NESTING_DEPTH,
  nesting_boundary_fixtures: 16,
  duplicate_position_fixtures: duplicateCases.length * 4,
  duplicate_rejection_results: duplicateRejectionResults,
  statistic: "median per-parse wall time; process-local, non-isolated",
  results,
}, null, 2) + "\n");
