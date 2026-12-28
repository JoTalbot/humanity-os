#!/usr/bin/env node
/**
 * Independent JavaScript verifier for the fixed Outbox claim-envelope v1 profile.
 * This is a research conformance tool; it performs no I/O beyond reading fixtures.
 */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";

const fixtureUrl = new URL("../benchmarks/outbox_claim_canonical_vectors.json", import.meta.url);
const fixture = JSON.parse(await readFile(fixtureUrl, "utf8"));
assert.equal(fixture.profile, "humanity-os-outbox-claim-envelope-v1");
assert.equal(fixture.encoding, "UTF-8");
assert.equal(fixture.unicode_normalization, "none");

for (const vector of fixture.vectors) {
  assert.ok(Number.isSafeInteger(vector.envelope.operation_version));
  assert.ok(vector.envelope.operation_version > 0);
  const sorted = Object.fromEntries(
    Object.keys(vector.envelope).sort().map((key) => [key, vector.envelope[key]]),
  );
  const canonical = JSON.stringify(sorted);
  const digest = createHash("sha256").update(Buffer.from(canonical, "utf8")).digest("hex");
  assert.equal(canonical, vector.canonical_json, `${vector.name}: canonical JSON mismatch`);
  assert.equal(digest, vector.sha256, `${vector.name}: SHA-256 mismatch`);
}

const composed = fixture.vectors.find((item) => item.name === "composed-accent");
const decomposed = fixture.vectors.find((item) => item.name === "combining-sequence");
assert.ok(composed && decomposed);
assert.notEqual(composed.sha256, decomposed.sha256);
console.log(JSON.stringify({ vectors: fixture.vectors.length, verified: true }));
