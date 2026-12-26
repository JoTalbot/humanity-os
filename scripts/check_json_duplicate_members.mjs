#!/usr/bin/env node
/** Reject duplicate JSON object members before JSON.parse erases their evidence. */

const MAX_INPUT_BYTES = 1_048_576;
const MAX_NESTING_DEPTH = 128;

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
      if (char === '"') {
        index += 1;
        return JSON.parse(source.slice(start, index));
      }
      if (char === "\\") {
        index += 1;
        if (index >= source.length) fail("unterminated escape");
        index += 1;
        continue;
      }
      if (char.charCodeAt(0) < 0x20) fail("unescaped control character");
      index += 1;
    }
    fail("unterminated JSON string");
  }

  function value(depth = 0) {
    if (depth > MAX_NESTING_DEPTH) fail("maximum JSON nesting depth exceeded");
    whitespace();
    const char = source[index];
    if (char === "{") {
      index += 1;
      whitespace();
      const keys = new Set();
      if (source[index] === "}") { index += 1; return; }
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
        if (source[index] === "}") { index += 1; return; }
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
    if (char === '"') { stringToken(); return; }
    const rest = source.slice(index);
    const literal = /^(?:true|false|null)/.exec(rest);
    if (literal) { index += literal[0].length; return; }
    const number = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(rest);
    if (number) { index += number[0].length; return; }
    fail("invalid JSON value");
  }

  // The root container is depth 1, matching Python's syntactic counter.
  value(1);
  whitespace();
  if (index !== source.length) fail("trailing JSON data");
}

const chunks = [];
let inputBytes = 0;
for await (const chunk of process.stdin) {
  const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
  inputBytes += buffer.length;
  if (inputBytes > MAX_INPUT_BYTES) {
    throw new RangeError("maximum JSON input size exceeded (" + MAX_INPUT_BYTES + " bytes)");
  }
  chunks.push(buffer);
}
// Preserve a leading UTF-8 BOM as U+FEFF so the JSON scanner rejects it, matching Python json.loads.
const input = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(Buffer.concat(chunks, inputBytes));
assertNoDuplicateMembers(input);
const parsed = JSON.parse(input);
process.stdout.write(JSON.stringify({ accepted: true, top_level_type: Array.isArray(parsed) ? "array" : typeof parsed }));
