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

## Exploratory local snapshot

An isolated temporary harness reconstructed from the fetched current-main validator and this branch's probe/test source was exercised in the ChatGPT Python runtime (Python 3.13.5, Linux x86_64, glibc 2.41). This was not a repository checkout and is not a substitute for exact-head GitHub Actions CI. Five focused test cases passed after correcting the hot-digest expected family list to canonical sorted order. The benchmark ran once per size/shape (not the default three repeats):

| Shape | Artifacts | Median validator time (s) | Python-tracked peak (bytes) | Collisions |
|---|---:|---:|---:|---:|
| unique-digests | 100 | 0.001087 | 34,676 | 0 |
| unique-digests | 1,000 | 0.026452 | 276,385 | 0 |
| unique-digests | 5,000 | 0.094031 | 1,821,108 | 0 |
| unique-digests | 10,000 | 0.108271 | 2,893,490 | 0 |
| pairwise-collisions | 100 | 0.002849 | 40,089 | 50 |
| pairwise-collisions | 1,000 | 0.026664 | 314,638 | 500 |
| pairwise-collisions | 5,000 | 0.140455 | 1,903,527 | 2,500 |
| pairwise-collisions | 10,000 | 0.280077 | 3,281,335 | 5,000 |
| single-hot-digest | 100 | 0.000968 | 28,712 | 1 |
| single-hot-digest | 1,000 | 0.009033 | 115,812 | 1 |
| single-hot-digest | 5,000 | 0.045267 | 1,745,252 | 1 |
| single-hot-digest | 10,000 | 0.092096 | 1,785,252 | 1 |

The pairwise pattern is the slowest of these three synthetic shapes at 10,000 artifacts, consistent with constructing and validating 5,000 explicit collision resolutions. These numbers are a single-run exploratory observation only; environment noise, Python version, synthetic ID lengths, and the absence of JSON/file I/O and concurrent callers prevent capacity or SLO conclusions. Exact branch-head pytest/Ruff/CI remains pending.
