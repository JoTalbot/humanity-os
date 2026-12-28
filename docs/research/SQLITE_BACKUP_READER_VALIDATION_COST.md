# Immutable backup reader validation cost

**Decision: close**

**Status:** research-only characterization; no production change proposed.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

What work does a reader pay before it can query an immutable backup generation,
and how does that compare with opening the same SQLite file without validating
the manifest target?

## Current-main observation

The immutable-generation prototype's `open_published_snapshot` performs, in
order:

1. one manifest read and schema/name/digest-shape validation;
2. a full SHA-256 pass over the generation file;
3. a read-only immutable SQLite open;
4. a full `PRAGMA integrity_check` before yielding the connection.

The digest pass and integrity check both traverse the database file. Thus the
validation path has at least two database-sized reads before the caller's own
query, whereas raw SQLite open does not perform either full-file validation.
This is an intentional integrity-first contract in the prototype, not evidence
of a production defect.

## Reproduction

Run:

    python -m benchmarks.probe_sqlite_backup_reader_validation_cost --sizes-mib 1 8 32
    pytest -q tests/test_sqlite_backup_reader_validation_cost.py

The probe creates deterministic SQLite files, publishes each through the
existing prototype, then reports file size, row count, raw-open elapsed time,
and validated-open elapsed time. It is a local microbenchmark only: cache
temperature, filesystem, SQLite build, CPU, and background I/O affect timings.
It does not claim production latency or compare cold-cache runs.

## Interpretation and decision

**Decision: close.** Keep digest and integrity validation in the research
prototype. Removing either check, caching validation, or moving it to a
background verifier would change the trust/freshness contract and requires an
explicit owner decision about the threat model, storage immutability, and
acceptable time-of-check/time-of-use window. No production backup, restore,
reader, API, schema, or default behaviour is changed by this probe.

The result is useful as a cost baseline if an owner later requests a different
reader-validation policy. A timing result alone is not an adoption case.
