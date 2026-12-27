# SQLite admission audit: write amplification and liveness

## Question

Can an admission path require the audited ledger generation to equal the
current generation while ordinary successful admissions also mutate that
ledger?

## Model

The disposable prototype uses three durable facts:

- reservation rows are the source of truth;
- a shadow aggregate stores the same total;
- an audit watermark records the generation and total observed by a complete
  audit.

Both `full_audit()` and `admit()` use `BEGIN IMMEDIATE`. The audit checks
the complete reservation sum against the shadow aggregate and only then
publishes its watermark. Admission checks freshness and exact generation
equality, inserts a reservation, updates the shadow aggregate, and increments
the ledger generation in the same transaction.

## Finding: strict equality creates an audit-per-write gate

For an initially audited generation G:

1. The first admission sees watermark G and succeeds.
2. That reservation advances the ledger to G+1.
3. The next admission sees watermark G and is denied.
4. A complete audit must run again before the next admission can proceed.

Thus the strict generation-binding contract is safe against a write occurring
between the audit and admission check, but it also serializes normal quota
traffic behind a full audit for every reservation. It is not a viable
high-throughput contract unless the generation intentionally excludes normal
admissions and those excluded writes are covered by another verifiable
integrity mechanism.

The prototype makes this liveness cost explicit; it does not claim the
production system currently has this schema or behavior.

## Correctness boundaries

- The generation increment must be in the same transaction as every mutation
  covered by the generation. A missing increment invalidates the proof.
- Audit watermark publication occurs only after a complete successful scan.
- Admission checks the watermark and writes the reservation under one writer
  transaction, preventing an intervening SQLite writer.
- A failed admission rolls back without changing the reservation, shadow total,
  or generation.
- The model does not defend against a privileged actor directly rewriting both
  ledger copies and the generation/watermark. SQLite-local redundancy is not an
  independent trust anchor.
- Wall-clock rollback is rejected relative to the audit timestamp; durable
  cross-process monotonic-clock policy is outside this prototype.

## Design alternatives to evaluate

1. **Integrity epoch:** advance only for structural or administrative changes,
   while ordinary admissions are transactionally verified by invariant-
   preserving writes. This requires an explicit, exhaustive classification of
   all mutation paths; otherwise it creates an untracked-write gap.
2. **Verified delta journal:** retain a full-audit baseline and append a
   transactionally coupled, integrity-protected delta for every legitimate
   mutation. Admission verifies the bounded delta chain since the baseline.
   This reduces full scans but introduces key management, truncation, replay,
   and recovery requirements.
3. **Periodic snapshot audit with CAS:** scan a stable WAL snapshot, then
   publish only if the generation still matches. This reduces writer-lock
   duration but does not remove the audit-per-write liveness issue when every
   reservation advances the audited generation.

No option is recommended for production from this synthetic model alone.

## Validation

The focused tests exercise first-admission success, second-admission denial,
reaudit recovery, stale evidence, generation advancement, mismatch detection,
and transaction rollback. They are contract tests for the prototype, not
integration tests of production quota admission.

Before adoption, benchmark the real schema with realistic reservation counts
and concurrent readers/writers. Measure audit duration, p50/p95/p99 admission
latency, SQLITE_BUSY rate, WAL growth/checkpoint behavior, and denial time.
