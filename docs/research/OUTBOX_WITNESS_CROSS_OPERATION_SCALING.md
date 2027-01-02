# Outbox witness: cross-operation ledger scan cost

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

## Question

Does one operation's retained request history affect the latency of reads and
advances for unrelated operations?

## Current implementation

`SQLiteFakeWitness.read()` calls `_verify_all_ledgers()` before selecting the requested
operation. `advance()` also calls `_verify_all_ledgers()` while holding
`BEGIN IMMEDIATE`. The verifier enumerates every operation and scans
each retained request chain. Consequently, the work is proportional to the
total retained request rows in the database, not just the history of the
operation being read or advanced.

For a database with N retained rows, a read is O(N). Appending N requests
sequentially while revalidating the complete database is O(N²) cumulative
validation work. This also creates cross-operation coupling: a hot operation
increases validation work and write-lock hold time for otherwise quiet
operations.

## Reproducible probe

Run:

```bash
python benchmarks/probe_outbox_sqlite_witness_cross_operation_scaling.py \
  --total-rows 200 --operation-counts 1,4,10,20 --read-samples 30
```

The probe keeps total retained rows fixed and distributes them evenly across
different operation counts. It measures p50/p95 reads and one subsequent
advance against a target operation after setup. This separates global
row-scan cost from the small per-operation enumeration overhead.

The probe has been added but has **not** been executed in this environment.
No timing measurements, capacity threshold, or performance improvement are
claimed. Run it on the target runtime and repeat samples before drawing
quantitative conclusions.

## Architectural options

1. **Partition the witness database by operation or bounded operation group.**
   Reads and advances then validate a smaller retained set. This reduces
   cross-operation coupling, but increases connection/file lifecycle,
   backup/restore, migration, and cross-partition coordination complexity.
2. **Maintain a verified checkpoint plus an append-only suffix.** Reads can
   validate a bounded suffix, but the checkpoint must be protected by a
   freshness authority outside the rollback domain. A checkpoint stored only
   beside the SQLite file does not prevent coordinated rollback.
3. **Use a separately operated durable request-result authority.** This can
   reduce local full-history scans only if its consistency, retention,
   identity binding, restore behavior, and failure domain are independently
   specified and tested. A cache or eventually consistent lookup is not a
   safe substitute for delayed-replay finality.

Do not optimize by silently skipping historical verification or by trusting a
locally stored high-water mark: either would weaken the current fixture's
replay/tamper detection assumptions.

## Evidence boundary

This remains a local SQLite research fixture. The probe does not test
multi-host contention, power-loss durability, independent anti-rollback,
provider semantics, or exactly-once delivery. No production dispatch or
replay authorization is implied.
