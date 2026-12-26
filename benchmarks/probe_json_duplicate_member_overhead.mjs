#!/usr/bin/env node
/**
 * Measure a lexical duplicate-member preflight before JSON.parse.
 * Synthetic only; this is not a production parser or a security benchmark.
 */
import { performance } from "node:perf_hooks";

function assertNoDuplicateMembers(source) {
  let index = 0;
  const fail = (message) => { throw new SyntaxError(message + " at code-unit-offset " + index); };
  const whitespace = () => { while (/[\t\n\r ]/.test(source[index] ?? "")) index += 1; };
  function stringToken() {
    const start = index;
    if (source[index] !== '"') fail("expected JSON string");
    index += 1;
    while (index < source.length) {
      const char = source[index];
      if (char === '"') { index += 1; return JSON.parse(source.slice(start, index)); }
      if (char === "\\") { index += 1; if (index >= source.length) fail("unterminated escape"); index += 1; continue; }
      if (char.charCodeAt(0) < 0x20) fail("unescaped control character");
      index += 1;
    }
    fail("unterminated JSON string");
  }
  function value() {
    whitespace();
    const char = source[index];
    if (char === "{") {
      index += 1; whitespace(); const keys = new Set();
      if (source[index] === "}") { index += 1; return; }
      while (true) {
        whitespace(); const key = stringToken();
        if (keys.has(key)) fail("duplicate object member " + JSON.stringify(key));
        keys.add(key); whitespace(); if (source[index] !== ":") fail("expected colon");
        index += 1; value(); whitespace();
        if (source[index] === "}") { index += 1; return; }
        if (source[index] !== ",") fail("expected comma or closing brace");
        index += 1;
      }
    }
    if (char === "[") {
      index += 1; whitespace(); if (source[index] === "]") { index += 1; return; }
      while (true) {
        value(); whitespace();
        if (source[index] === "]") { index += 1; return; }
        if (source[index] !== ",") fail("expected comma or closing bracket");
        index += 1;
      }
    }
    if (char === '"') { stringToken(); return; }
    const rest = source.slice(index);
    const literal = /^(?:true|false|null)/.exec(rest);
    if (literal) { index += literal[0].length; return; }
    const number = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(rest);
    if (number) { index += number[0].length; return; }
    fail("invalid JSON value");
  }
  value(); whitespace();
  if (index !== source.length) fail("trailing JSON data");
}

function makeFlat(count) {
  return "{" + Array.from({ length: count }, (_, i) => JSON.stringify("field_" + i) + ":" + i).join(",") + "}";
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
function measure(fn, input, iterations) {
  for (let i = 0; i < 3; i += 1) fn(input);
  const samples = [];
  for (let round = 0; round < 9; round += 1) {
    const start = performance.now();
    for (let i = 0; i < iterations; i += 1) fn(input);
    samples.push((performance.now() - start) / iterations);
  }
  return median(samples);
}

const cases = [
  { name: "flat-100", input: makeFlat(100), iterations: 100 },
  { name: "flat-1000", input: makeFlat(1000), iterations: 30 },
  { name: "flat-10000", input: makeFlat(10000), iterations: 5 },
  { name: "nested-32", input: makeNested(32), iterations: 100 },
];
const results = cases.map(({ name, input, iterations }) => {
  const nativeMs = measure((text) => JSON.parse(text), input, iterations);
  const guardedMs = measure((text) => { assertNoDuplicateMembers(text); JSON.parse(text); }, input, iterations);
  return {
    name,
    utf8_bytes: Buffer.byteLength(input, "utf8"),
    iterations_per_sample: iterations,
    native_parse_median_ms: Number(nativeMs.toFixed(6)),
    preflight_plus_parse_median_ms: Number(guardedMs.toFixed(6)),
    overhead_ratio: Number((guardedMs / nativeMs).toFixed(2)),
  };
});
process.stdout.write(JSON.stringify({
  benchmark: "synthetic duplicate-member preflight overhead",
  node: process.version,
  v8: process.versions.v8,
  rounds: 9,
  warmup_runs: 3,
  statistic: "median per-parse wall time; process-local, non-isolated",
  results,
}, null, 2) + "\n");
