# Admission ledger audit freshness — research note

## Problem

The TTL-bucket SQLite prototype bounds its hot-path aggregate read, but a
bounded primary/shadow comparison cannot detect every coherent rewrite of
both ledgers. The explicit full-ledger `audit_consistency()` can detect
reservation-to-bucket drift, but the prototype does not define how recently
that audit must have succeeded before admission may continue.

A shadow copy is redundancy, not an independent trust anchor. If both copies
are changed consistently, checking only those copies is not proof that their
totals still match the reservation source of truth.

## Proposed contract

1. Run a complete, read-only audit over reservations and all bucket scopes.
2. Persist a successful-audit watermark only after the entire audit completes
   and all invariants pass. A failed, interrupted, partial, or skipped audit
   must not advance the watermark.
3. Before quota admission, require a watermark whose age is within a
   configured maximum. Missing, malformed, future-dated, or stale evidence
   must deny admission (fail closed).
4. Treat wall-clock rollback as an integrity failure. Prefer a durable,
   monotonic logical clock or a trusted time source with explicit rollback
   detection; do not silently make old audit evidence fresh again.
5. Audit and admission must coordinate across processes. The watermark must
   be transactionally coupled to the audited database generation, otherwise a
   write between audit completion and watermark persistence can invalidate
   the claim.

## Prototype boundary

`benchmarks/prototype_admission_audit_freshness.py` is only a small state
model for the gate. It deliberately does not implement scheduling, durable
watermark storage, SQLite locking, generation binding, or automatic repair.
The tests specify the fail-closed semantics and boundary conditions; they are
not tests of the existing SQLite prototype or production routes.

## Operational trade-off

A maximum audit age creates a bounded detection window, not continuous
integrity. Shorter intervals reduce the time a coherent corruption can remain
undetected but increase full-ledger scan cost and writer/read contention.
Admission should stop when the watermark expires rather than extending it
because an audit is delayed.

Before any production adoption, benchmark the real audit against realistic
reservation counts and concurrent writers; measure p50/p95/p99 duration,
SQLite busy rates, WAL growth/checkpoint behavior, and admission-denial
duration. Choose the freshness interval from measured cost and an explicit
risk budget, not from the prototype's default values.

## Validation status

Research prototype and contract tests added. No local repository pytest/Ruff,
SQLite integration, multi-process test, benchmark run, or production
integration is claimed. Exact-head CI remains the required validation gate.
