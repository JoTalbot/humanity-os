# Research: citation digest-audit validator scaling

Status: synthetic benchmark and focused regression coverage only. No production capacity claim.

## Question

The citation digest-audit validator checks bounded artifact metadata, groups exact SHA-256 values by source family, and validates explicit curator resolutions. Characterize its cost as the registry grows and as cross-family collision patterns change.

## Method

`benchmarks/probe_citation_digest_audit_scaling.py` exercises the real research validator in `benchmarks/audit_citation_digest_collisions.py` against three valid in-memory shapes:

- **unique-digests**: each artifact has a distinct digest; no adjudication rows are needed;
- **pairwise-collisions**: each digest occurs in two distinct families; every collision has an exact two-family adjudication;
- **single-hot-digest**: all artifacts share one digest across distinct families; one adjudication contains the full sorted family set.

Defaults cover 100, 1,000, 5,000, and 10,000 artifacts, three repeats, and all three shapes. The probe reports median validator wall time, maximum Python-tracked peak allocation, collision count, and adjudicated collision count. The focused tests verify each shape against the actual validator and check the configured artifact bound.

Run:

```sh
pytest -q tests/test_citation_digest_audit_scaling.py
python benchmarks/probe_citation_digest_audit_scaling.py
```

## Interpretation rules

- Registry construction is outside the timed region; measurements cover `audit_digest_collisions()` only.
- The benchmark does not measure JSON decoding, filesystem reads, source-byte hashing, database/network access, concurrency, or real corpus distributions.
- `tracemalloc` reports Python-tracked allocations, not process RSS, allocator fragmentation, native memory, or container/cgroup usage.
- The three shapes stress different dictionary/set and resolution-list patterns; they do not model every adversarial input or curator workflow.
- Record Python version, platform, exact commit, sizes, shapes, and repeat count before comparing environments.

## Acceptance boundary

The validator's configured artifact and resolution ceilings are 20,000. Those are input-policy limits, not evidence that a 20,000-artifact registry meets a latency or memory target. Production adoption still requires representative privacy-approved corpora, end-to-end JSON and I/O measurements, process-level memory, concurrency tests, and an explicit operational budget. Digest equality remains exact-byte identity only; it does not establish publisher ownership or editorial independence.
