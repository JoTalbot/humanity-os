#!/usr/bin/env node
/** Independent Node.js canonicalizer for the constrained eight-field Outbox v1 profile. */

import assert from "node:assert/strict";
import { createHash } from "node:crypto";

const FIELDS = [
  "event_id",
  "attempt_id",
  "operation_id",
  "operation_version",
  "workspace_id",
  "payload_sha256",
  "authorization_revision",
  "claim_token_digest",
].sort();
const DIGEST_FIELDS = ["payload_sha256", "claim_token_digest"];
const MAX_SAFE = Number.MAX_SAFE_INTEGER;

function isScalarString(value) {
  if (typeof value !== "string" || value.length === 0) return false;
  for (const character of value) {
    const point = character.codePointAt(0);
    if (point >= 0xd800 && point <= 0xdfff) return false;
  }
  return true;
}

function canonicalize(envelope) {
  assert.ok(envelope && typeof envelope === "object" && !Array.isArray(envelope));
  assert.deepEqual(Object.keys(envelope).sort(), FIELDS);
  assert.ok(Number.isSafeInteger(envelope.operation_version));
  assert.ok(envelope.operation_version > 0 && envelope.operation_version <= MAX_SAFE);
  for (const field of FIELDS) {
    if (field === "operation_version") continue;
    assert.ok(isScalarString(envelope[field]), `${field} must be non-empty Unicode scalar text`);
  }
  for (const field of DIGEST_FIELDS) {
    assert.match(envelope[field], /^[0-9a-f]{64}$/);
  }
  const ordered = Object.fromEntries(FIELDS.map((field) => [field, envelope[field]]));
  const canonicalJson = JSON.stringify(ordered);
  const digest = createHash("sha256").update(Buffer.from(canonicalJson, "utf8")).digest("hex");
  return { canonical_json: canonicalJson, sha256: digest };
}

let input = "";
for await (const chunk of process.stdin) input += chunk;
const corpus = JSON.parse(input);
assert.ok(Array.isArray(corpus) && corpus.length > 0 && corpus.length <= 10_000);
process.stdout.write(JSON.stringify(corpus.map(canonicalize)));
