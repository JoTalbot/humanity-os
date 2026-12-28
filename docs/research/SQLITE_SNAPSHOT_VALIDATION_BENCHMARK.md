# SQLite immutable snapshot validation-cost benchmark

**Status:** opt-in research benchmark; no production behavior changed  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

What is the local read-open cost of the prototype's integrity protections, and
how much of that cost comes from hashing the complete generation versus SQLite
integrity checking?

## Run

From the repository root:

```bash
python research_prototypes/benchmark_sqlite_snapshot_validation.py \
  --rows 10000 --payload-bytes 1024 --warmups 2 --samples 7
```

The benchmark creates a temporary SQLite source, publishes one immutable
generation through the research prototype, and reports median wall-clock time
for four operations:

1. Read-only SQLite open plus a small `count(*)` query (baseline).
2. SHA-256 over the complete generation file.
3. SQLite `PRAGMA integrity_check`.
4. `open_published_snapshot` plus the same small query (combined validation).

The JSON output includes database size, row/payload parameters, warm-up/sample
counts, per-operation medians, and the generation digest. The temporary store
is removed when the process exits.

## Interpretation limits

- This is a local microbenchmark, not a CI performance gate or a production
  capacity claim.
- Warm-up and repeated samples reduce first-open noise but do not eliminate
  page-cache effects, CPU scaling, filesystem differences, or background load.
- The combined path intentionally includes full-file SHA-256 and SQLite
  integrity checking on every open. The benchmark isolates those costs to
  inform a future design decision; it does not recommend removing either check.
- Run on representative hardware and filesystems, across several database
  sizes, before drawing a performance conclusion. Record OS, filesystem,
  Python, SQLite, storage medium, and cache conditions alongside any published
  comparison.
- No power-loss durability, concurrent-publisher correctness, or production
  recovery behavior is measured here.

## Research decision

Keep the validation behavior unchanged. If representative measurements show
that repeated full-file validation is material, evaluate a separately reviewed
design that preserves manifest integrity and detects post-publication
tampering. Do not silently cache validation results or weaken verification as
part of this research batch.

Decision: close
