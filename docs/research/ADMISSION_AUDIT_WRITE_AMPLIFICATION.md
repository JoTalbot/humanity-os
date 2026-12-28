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


## Candidate contract: what each alternative must prove

The alternatives are not interchangeable optimizations. Each changes which
writes are covered by the integrity proof.

| Candidate | Full-scan frequency | Required proof | Principal failure mode |
| --- | --- | --- | --- |
| Strict generation equality | Potentially every successful write | Every covered mutation advances the generation; audit and admission serialize | Audit-per-admission liveness collapse |
| Integrity epoch | Only on structural/administrative changes | Every ordinary mutation preserves the checked invariant in the same transaction; every exceptional mutation advances the epoch | An unclassified mutation bypasses the epoch |
| Verified delta journal | Baseline plus bounded deltas | Every mutation appends exactly one authenticated, ordered delta atomically with the source write | Missing, duplicated, reordered, truncated, or replayed delta |
| Snapshot audit + compare-and-swap | Periodic full scans | Publish the audit watermark only if the source generation is unchanged since the snapshot | Repeated CAS loss under write load; stale watermark after a successful publication |

### Minimum invariants for an integrity epoch

An epoch design is only sound if all of the following hold:

1. The mutation inventory is explicit: reserve, commit, release-pending,
   release-finalize, expiry, administrative correction, import/restore, and
   schema/data migration.
2. Each ordinary reservation updates source rows and every derived aggregate
   in one transaction, with constraints that prevent negative usage and
   over-limit totals.
3. Any operation not covered by the ordinary invariant increments the
   integrity epoch in the same transaction.
4. The audit binds its successful result to the epoch; admission checks the
   epoch and reserves under the same serialization boundary (or a proven
   equivalent compare-and-swap protocol).
5. Rebuild/recovery starts from authoritative source rows and cannot silently
   bless a partially applied mutation.

If any mutation path cannot be exhaustively classified, the epoch is not a
safe substitute for a generation that advances on every write.

### Minimum invariants for a verified delta journal

A journal must have a durable baseline identifier and monotonic sequence.
For each source mutation, the source row, aggregate update, and journal entry
must commit atomically. Each entry should bind at least the prior chain digest,
sequence, mutation type, stable record identifier, and canonical payload
digest. Verification must reject gaps, duplicate sequence numbers, invalid
transitions, and a chain whose final sequence differs from the authority
sequence.

The integrity key must be held outside the database trust domain if the threat
model includes a privileged database writer. A hash chain without a secret or
independent signature detects accidental corruption and partial edits, but an
attacker able to rewrite the entire database can recompute it. Journal
compaction must create a new verified baseline before deleting covered
entries; crash recovery must never advance the baseline ahead of durable
source state.

### Snapshot + compare-and-swap boundary

A snapshot audit can shorten writer-lock duration only if the snapshot has a
well-defined source generation. After scanning, publication must be conditional
on that generation still being current. A failed compare-and-swap discards the
result and retries later; it must not publish a watermark for a generation it
did not audit. This removes long writer exclusion during the scan, but it does
not by itself solve audit-per-write admission if ordinary reservations still
advance the audited generation.

### Evaluation gates before choosing

Compare candidates against the same workload and fault model, not synthetic
throughput alone:

- correctness: mutation-path coverage, crash points, replay, restore, and
  corruption detection;
- liveness: sustained admission throughput while writes continue, including
  audit starvation and CAS retry rates;
- contention: admission p50/p95/p99, writer wait, SQLITE_BUSY rate, and reader
  latency;
- storage: journal/WAL bytes per reservation, checkpoint duration, and
  compaction cost;
- operations: key rotation, baseline recovery, migration compatibility, and
  observability of verification lag.

Do not select an integrity epoch merely because it benchmarks faster. First
prove the mutation inventory and transaction coupling. Do not select a delta
journal until its key custody and recovery/compaction protocol are specified.


## Integrity-epoch executable probe

The follow-up probe in `benchmarks/prototype_integrity_epoch_admission.py`
tests the narrow hypothesis that ordinary quota transitions can share one
audit epoch when they preserve the source/aggregate invariant transactionally.
It keeps the audit watermark bound to a structural integrity epoch, while
ordinary hold, commit, and release operations update source rows and the usage
aggregate in the same `BEGIN IMMEDIATE` transaction without advancing that
epoch. Administrative repair advances the epoch and invalidates the watermark.

The contract tests cover multiple admissions after one audit, in-transaction
quota enforcement, ordinary state transitions, administrative invalidation,
invalid transitions, and direct-SQL drift detection by the next full audit.

This is a deliberately strong trust assumption, not a general integrity
solution: a writer that can bypass the classified API and mutate SQLite
directly can leave the epoch unchanged. Until a full audit detects such drift,
admission can trust a stale aggregate. Therefore an integrity epoch is only
defensible when database write access is restricted to the trusted mutation
boundary (or an independent mechanism detects bypasses), and every legitimate
mutation path is exhaustively classified. The probe does not establish that
the production repository currently satisfies either condition.

The prototype is an executable contract model, not a throughput benchmark.
The next measurement must compare it with strict-generation admission under
identical concurrent workloads and include an adversarial direct-write case;
report throughput only alongside the invariant and bypass-detection results.


## Comparative workload probe

The follow-up runner `benchmarks/prototype_admission_audit_comparison.py`
executes strict-generation and integrity-epoch modes against separate disposable
SQLite databases with the same request count and thread count. Strict mode
performs a complete audit before each reservation attempt and retries when a
concurrent writer invalidates the audited generation. Epoch mode performs one
initial audit and then admits through the classified transaction API. Both
modes use the same per-connection busy timeout and report successful
admissions, failures, retries, throughput, observed admission p50/p95/p99,
mean latency, full-audit count and cumulative audit duration, generation-reaudit
retries, SQLite busy retries, and residual WAL-file bytes after all worker
connections close. Total runtime includes the mandatory initial epoch audit as
well as all strict-mode per-attempt audits, so throughput does not omit setup
work that is part of the epoch protocol.

Run from the repository root:

```sh
python benchmarks/prototype_admission_audit_comparison.py --requests 40 --workers 4
pytest -q tests/test_admission_audit_comparison.py
```

The smoke test uses one worker to make the requested-admission contract
deterministic; it is not a concurrency acceptance test. The runner's
multi-worker output is exploratory: it uses threads and independent SQLite
connections in one process, wall-clock latency, a temporary local filesystem,
and a bounded retry loop. It does not model multiple hosts, process crashes,
production WAL checkpoint policy, realistic row cardinality, or external
storage contention. The epoch comparison deliberately assumes all ordinary
writes use its classified API; the adversarial direct-SQL test demonstrates
that a bypass can be admitted against a stale aggregate before a subsequent
full audit detects the mismatch. Therefore a faster epoch result is not
evidence of equivalent security.

Interpret results in this order: (1) admitted count and failures, (2) invariant
and bypass behavior, (3) lock/retry behavior, then (4) latency and throughput.
The runner counts retryable SQLite busy/locked errors separately from
strict-generation re-audit retries and exposes terminal SQLite busy/locked
failures as a separate failure category. It also does not sample peak WAL
growth or force/checkpoint WAL at controlled intervals; those remain
measurement gaps. No benchmark numbers are asserted here because
the current execution environment has not run the repository tests or the
experiment. Exact-head CI remains the authoritative validation gate.


### Adversarial proof: a same-database bypass can over-admit

The focused regression
`test_direct_sql_aggregate_undercount_can_overadmit_before_audit` makes the
trust boundary measurable rather than merely descriptive:

1. Audit an empty database at integrity epoch 0.
2. Admit 7 units against a quota of 10 through the classified API.
3. Simulate a privileged writer that bypasses that API and changes only the
derived `usage.total` from 7 to 0. The source reservation and epoch/audit
watermark remain untouched.
4. Admit another 4 units. The prototype accepts it because the epoch still
matches and the aggregate says 0 + 4 <= 10, while authoritative reservations
now total 11.
5. A later full audit detects the mismatch, but only after the quota was
exceeded.

This is an intentional negative contract test, not an accepted behavior. It
demonstrates that a same-database epoch and aggregate cannot defend admission
against a writer able to bypass the trusted mutation boundary. An epoch design
must therefore be paired with enforceable write isolation (for example, only
the trusted service can write the database) or an independent integrity
authority checked atomically before admission. Merely scheduling audits more
frequently limits detection delay; it does not prevent the first over-admission.


## Source-recomputed admission: fail-closed alternative and cost

The companion `admit_verified()` prototype closes the demonstrated single-copy
aggregate-undercount gap. Under the same `BEGIN IMMEDIATE` transaction it
recomputes the charged reservation total from source rows, compares that value
with the derived aggregate, and only then evaluates the quota and inserts the
new reservation. A mismatch raises `AuditUnavailable("aggregate_mismatch")`
and rolls back without admitting.

This is an intentionally conservative O(n) read on every admission. It is
useful as a correctness baseline and may be acceptable at modest reservation
counts, but it serializes with SQLite writers and its scan cost grows with the
number of live/history rows unless the query is bounded by a safe partition or
retention model. The new comparison benchmark runs three modes against the same
synthetic concurrent workload:

- `strict`: full audit before each admission attempt;
- `epoch`: one audit, then trust the derived aggregate under the classified
  mutation API (fast path, but the direct-SQL bypass test demonstrates its
  trust-boundary failure);
- `verified`: recompute source usage and compare the aggregate inside each
  admission transaction (O(n) correctness baseline).

Run with `python -m benchmarks.prototype_admission_audit_comparison --requests 100 --workers 4`.
The benchmark reports throughput, p50/p95/p99 latency, SQLite busy retries/failures,
audit count and WAL bytes. It must be executed on the target schema and representative
storage before drawing performance conclusions; this repository batch does not
claim measured results.

The verified mode detects a forged aggregate when source reservations remain
intact. It does not protect against a privileged writer that can coherently
rewrite both source rows and derived state, nor against whole-database rollback.
Those threats still require enforceable write isolation or an independent,
atomically consulted integrity authority. The mode is a safer fallback under
the narrower threat model, not a replacement for that authority.
