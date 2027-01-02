# Research: exact-content digest collisions across citation source families

Status: research-only audit prototype. It checks curator metadata; it does not infer editorial independence.

## Motivation

The source-lineage registry models artifact ancestry and maps each citation to an artifact. Its `content_sha256` currently validates syntax but does not constrain how identical captured bytes are assigned across `source_family_id` values. Thus two byte-identical artifacts can be placed in separate families without an explicit review record.

This is a metadata integrity gap, not proof that the family assignments are wrong. A byte digest identifies exact captured bytes, not publisher ownership, editorial independence, or factual corroboration. Syndicated text can legitimately appear under multiple outlets, and the registry's family semantics may represent editorial origin rather than byte identity.

## Proposed fail-closed rule

1. Group valid artifacts by exact lowercase SHA-256.
2. If one digest appears in more than one source family, require an explicit `distinct_origins` adjudication.
3. Bind that adjudication to the exact sorted family-ID set and a stable opaque evidence reference.
4. Reject missing, duplicate, mismatched, or unused adjudications.
5. Do not auto-merge families based on digest equality. If curators conclude the artifacts share one origin, they must correct the family assignments and version the registry instead.

This is intentionally exact-byte detection. It does not detect near-duplicates, translated copies, changed boilerplate, or syndicated material with edits.

## Prototype

`benchmarks/audit_citation_digest_collisions.py` is a standard-library-only checker. It bounds registry bytes, artifact count, and resolution count; rejects duplicate JSON keys, malformed IDs/digests, duplicate artifact IDs, and non-exact resolution sets.

Run:

```sh
pytest -q tests/test_citation_digest_collisions.py
```

The function `audit_digest_collisions()` accepts a parsed registry object, making the deterministic policy testable without a live source corpus.

## Synthetic acceptance matrix

- Same digest, same family: allowed; common for mirrors/captured duplicates.
- Same digest, different families, no adjudication: rejected.
- Same digest, different families, exact `distinct_origins` adjudication: accepted as an explicit curator assertion.
- Family-set mismatch, duplicate resolution, unused resolution: rejected.
- Malformed digest and duplicate artifact ID: rejected.

## Limits and adoption gates

The evidence reference is only a pointer; this prototype cannot validate the external curation record, reviewer independence, or signatures. It does not fetch sources, recalculate hashes from live pages, infer ownership, perform near-duplicate detection, or prove editorial independence. Before adoption, integrate this rule into a versioned lineage-registry schema, require immutable signed adjudication records, and measure false split/merge rates on a blinded corpus. Do not use this result to auto-verify citations or source independence.
