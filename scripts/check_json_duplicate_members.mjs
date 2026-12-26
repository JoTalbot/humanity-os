#!/usr/bin/env node
/** Reject duplicate JSON object members before JSON.parse erases their evidence. */

function assertNoDuplicateMembers(source) {
  let index = 0;
  const fail = (message) => { throw new SyntaxError(`${message} at byte-offset ${index}`); };
  const whitespace = () => { while (/[\\t\\n\\r ]/.test(source[index] ?? "")) index += 1; };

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
      if (char === "\\\\") {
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

  function value() {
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
        if (keys.has(key)) fail(`duplicate object member ${JSON.stringify(key)}`);
        keys.add(key);
        whitespace();
        if (source[index] !== ":") fail("expected colon");
        index += 1;
        value();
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
        value();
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
    const number = /^-?(?:0|[1-9]\\d*)(?:\\.\\d+)?(?:[eE][+-]?\\d+)?/.exec(rest);
    if (number) { index += number[0].length; return; }
    fail("invalid JSON value");
  }

  value();
  whitespace();
  if (index !== source.length) fail("trailing JSON data");
}

let input = "";
for await (const chunk of process.stdin) input += chunk;
assertNoDuplicateMembers(input);
const parsed = JSON.parse(input);
process.stdout.write(JSON.stringify({ accepted: true, top_level_type: Array.isArray(parsed) ? "array" : typeof parsed }));
