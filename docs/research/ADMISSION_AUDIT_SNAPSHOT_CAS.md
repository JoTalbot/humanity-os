# Optimistic snapshot audit with generation compare-and-set

## Research question

PR #2834 binds a full audit to a database generation by holding
`BEGIN IMMEDIATE` for the complete scan. This closes the scan/persist race,
but it also reserves SQLite's single writer slot for the entire audit. Can
the scan run without blocking legitimate writers while preserving the same
fail-closed guarantee?

## Alternative protocol

This research prototype uses a two-phase optimistic protocol:

1. Open a read transaction and capture the current ledger generation.
2. Scan all ledger rows from that same SQLite snapshot, using bounded
   `fetchmany()` batches. WAL readers see a consistent snapshot while a
   concurrent writer may commit a newer generation.
3. End the read transaction.
4. Open a short `BEGIN IMMEDIATE` transaction. Compare the current generation
   with the generation captured before scanning.
5. Persist the successful-audit watermark only when the generations match.
   If they differ, discard the scan result and retry later; never refresh the
   watermark with a mixed or stale result.
6. Admission obtains `BEGIN IMMEDIATE`, checks both generation equality and
   audit age, and performs the quota reservation in that same transaction.

The compare-and-set step is the critical safety property. A write committed
during the scan changes the generation and makes the audit attempt fail.
A write committed after watermark publication invalidates the watermark.
A writer cannot slip between admission's freshness check and reservation
because both occur under the same writer transaction.

## Expected trade-off

The full-scan writer lock in PR #2834 gives simple serialization but blocks
other writers for scan duration. This alternative holds a read snapshot for
the scan and reserves the writer slot only for watermark publication. Under
WAL, writers can proceed during the scan. The cost is wasted scan work and a
retry when the generation changes before publication.

This is not automatically faster: long-lived read snapshots can delay WAL
checkpoint progress and increase WAL retention. Under high write churn, many
audits may repeatedly lose the generation race. The correct choice depends on
audit duration, writer rate, row count, WAL growth, checkpoint lag, retry rate,
and admission denial.

## Prototype

`benchmarks/prototype_admission_audit_snapshot_cas.py` is a disposable
SQLite model. It is not production quota code. The optional `after_snapshot`
callback exists only as a deterministic test seam to force the race between
snapshot completion and watermark publication.

Run:

    python -m benchmarks.prototype_admission_audit_snapshot_cas --entries 10000
    pytest -q tests/test_admission_audit_snapshot_cas.py

## Required experiment matrix

Compare the writer-lock baseline from PR #2834 with this optimistic protocol
using the same SQLite version, schema, WAL settings, row counts, indexes, and
hardware. Vary:

- ledger rows: 10^3, 10^4, 10^5, and 10^6;
- concurrent writer count and mutation rate;
- audit batch size and optional per-batch processing delay;
- busy timeout and checkpoint policy.

Record audit duration p50/p95/p99, writer commit wait p50/p95/p99,
SQLITE_BUSY/LOCKED rates, generation-race retry rate, bytes/pages retained
in WAL, checkpoint duration, and time admission remains denied after a write.
Report successful and aborted audits separately. Do not choose a freshness
interval from an uncontended microbenchmark.

## Safety boundary

The protocol assumes every legitimate ledger mutation increments the
generation in the same transaction. A process that can coherently rewrite
ledger rows and the generation counter offline can bypass both designs; a
database-local counter is not an independent trust anchor. The optimistic
protocol also does not remove the need for admission to check freshness and
reserve quota atomically.

## Status

Research-only prototype and deterministic contract tests. No production
integration, multi-process stress test, performance benchmark, or release
readiness is claimed. The proposal is a candidate for measured comparison,
not a recommendation to replace PR #2834's serialization contract without
evidence.
