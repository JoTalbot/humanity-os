# Generation-bound admission audit evidence (research)

## Question

How can a successful full integrity audit be prevented from becoming stale
between the scan and persistence of its freshness watermark?

## Proposed serialization contract

This prototype uses one monotonically increasing database generation:

1. Every legitimate ledger mutation obtains a SQLite writer transaction
   (BEGIN IMMEDIATE), changes ledger rows, increments the generation, and
   commits both changes atomically.
2. A full audit also obtains BEGIN IMMEDIATE before reading the generation or
   scanning ledger rows. It checks the complete primary/shadow relation and
   writes (audited_generation, audited_at) before committing.
3. Admission obtains its own BEGIN IMMEDIATE transaction, then requires:
   - a successful audit watermark exists;
   - audited_generation equals current_generation;
   - the audit age is within the configured inclusive freshness bound.
   The quota reservation must remain in this same transaction. Checking
   freshness in a separate read transaction and reserving later reintroduces
   the time-of-check/time-of-use race.

The SQLite writer lock serializes legitimate writers, the full audit, and
quota-consuming admission. In WAL mode, readers may continue, but another
writer cannot advance the ledger while the audit holds its write reservation.
A mutation committed after the audit invalidates the watermark by advancing
the generation. This is intentionally fail-closed: high write rates can make
admission unavailable until another full audit completes.

## Prototype and tests

The benchmark/prototype_admission_audit_generation_binding.py file implements
the contract with a disposable schema. It demonstrates successful admission,
staleness by elapsed time, invalidation after a legitimate mutation,
failed-audit non-refresh, and writer serialization. Tests also document the
important threat-model limit: a process able to rewrite both ledger copies
and the generation counter directly can bypass this database-local mechanism.

Run:

    python -m benchmarks.prototype_admission_audit_generation_binding --entries 1000
    pytest -q tests/test_admission_audit_generation_binding.py

## Findings and limitations

- The audit watermark is trustworthy only relative to the invariant that all
  legitimate ledger mutations use the generation-bumping transaction.
- The generation counter is not an independent trust anchor. Offline or
  privileged coherent rewrites that bypass application write paths can alter
  both data and generation; protecting against that requires an external
  authenticated checkpoint or independently protected monotonic state.
- Holding BEGIN IMMEDIATE for a full scan serializes writers for the audit
  duration. It may cause SQLITE_BUSY, admission denial, and write latency.
  This model does not establish a safe cadence or production latency budget.
- A production implementation should measure audit duration by row count,
  writer wait p50/p95/p99, SQLITE_BUSY rates, WAL growth/checkpoint effects,
  admission-denial duration, and behavior across multiple processes.
- The current code is research-only. It does not modify production quota,
  reservation, scheduler, repair, API, or authorization paths.

## Decision

Prefer the transaction-bound generation contract over an unbound
"scan, then write watermark" sequence, but do not ship it without production
schema review, multi-process stress tests, crash/recovery testing, and an
explicit availability budget. Consider chunked audits only if they preserve a
stable SQLite snapshot and bind the final watermark to that exact snapshot;
otherwise a long audit split across transactions can certify a mixed state.
