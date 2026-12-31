# SQLite fake-witness retained-ledger scaling

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

## Finding

The research fixture intentionally verifies the complete retained request ledger before every public read and, inside `BEGIN IMMEDIATE`, before every append/replay decision. This closes the already-open-handle tampering gap: startup-only verification is insufficient when a privileged local writer can alter an earlier row after the witness instance is constructed.

The cost is explicit:

- one `read()` performs a full scan and digest/tuple validation of the retained chain: **O(n)** for a ledger of n requests;
- each `advance()` performs the same full-chain validation while holding SQLite's write reservation, so its validation cost is **O(n)**;
- building a ledger with n sequential advances therefore performs **O(n²)** cumulative row validation, and write-lock hold time grows with ledger length;
- multiple operations share the same database, and the current verifier walks every operation's retained rows, so a read/advance may cost **O(N)** in the total retained database history, not merely the selected operation's history.

This is a correctness-versus-unbounded-growth trade-off, not an acceptable production scalability claim. The prototype does not implement trusted checkpoints, bounded retention, compaction, or an independently protected freshness anchor. Removing full-chain verification without a separately justified integrity design would reopen the tampering gap.

## Reproducible probe

From the repository root:

```sh
python benchmarks/probe_outbox_sqlite_witness_scaling.py --sizes 10,50,100,250
```

The probe reports per-size population time, read p50/p95, and the latency of one additional append after the specified number of retained requests. It uses a fresh temporary SQLite database per size and verifies that reads and the final append return the expected tuple. Measurements are descriptive and machine/storage dependent; they are not CI thresholds.

For a fair comparison, run on an otherwise idle machine, record Python/SQLite versions and storage type, and repeat the command. Do not compare absolute timings across different environments. The expected qualitative signal is increasing read/append validation cost with retained history and superlinear total population time.

## Research options (not implemented)

1. **Externally anchored checkpoints:** validate a bounded suffix against a checkpoint whose freshness is protected outside the SQLite file and outside the same administrator/backup rollback domain.
2. **Authenticated append-only segments:** periodically seal a segment root and verify the segment plus suffix; this still requires an independently fresh root to resist coordinated rollback.
3. **Bounded operation retention:** only safe if the protocol defines how old request IDs are rejected or resolved after expiry; silently deleting idempotency evidence can turn delayed retries into duplicate effects.
4. **Per-operation partitioning:** reduces unrelated-history scan cost, but does not remove O(n) cost for one long-lived operation and does not solve freshness/rollback.

Any optimization must preserve delayed-replay semantics, fail-closed handling of unknown outcomes, and the distinction between local tamper evidence and independent anti-rollback authority.

## Non-production boundary

This fixture shares one local SQLite file, filesystem, host, administrator, and backup/restore domain. The probe establishes neither power-loss durability nor multi-host correctness, independent anti-rollback, provider-side idempotency, exactly-once delivery, or authorization to replay production work.


## Durable authority-promotion ledger probe

The separate SQLite authority-incarnation/epoch model has the same retained-history growth concern. Its public `read()` verifies the full promotion chain; `promote()` verifies it under `BEGIN IMMEDIATE` before checking the request replay/current authority. Consequently, each promotion is linear in the number of retained promotions, and building n promotions has quadratic cumulative validation work. The write-lock interval grows with the chain.

Run the companion probe:

```sh
python benchmarks/probe_outbox_sqlite_authority_scaling.py --sizes 10,50,100,250
```

It reports population throughput, read p50/p95, and the next promotion latency at each history size. It validates the final authority tuple and retained row count. As with the fake-witness probe, results are descriptive and machine/storage dependent; record Python and SQLite versions, storage type, and repeat runs before comparing environments. The probe has not been executed as part of this change, so no timing results are claimed.

This probe measures only local SQLite chain-verification overhead. It does not establish external authority freshness, multi-host serialization, power-loss guarantees, production authorization, provider idempotency, or exactly-once delivery.

## Attempt-journal retained-history probe

The durable attempt journal has a different cost profile from the fake-witness ledger. `load_history()` reconstructs and authenticates every retained attempt, so each history read is **O(n)** in the number of attempts. In contrast, `append_attempt()` uses the stored count/head tuple for a transactional compare-and-swap and writes one new signed row; it does **not** scan and re-verify the full historical chain before every append. Thus the append-only population loop is not claimed to be O(n²): the probe measures its actual population throughput separately from full-history reads.

This is an intentional integrity/performance boundary to keep visible. A corrupted historical row can remain undetected by the journal's low-level append operation until a subsequent `load_history()` validates the chain. The coordinator must therefore validate/reconcile history before using an appended attempt for transport; the benchmark alone does not prove that call-order invariant. A future design that moves full-chain verification into every append would trade a stronger local tamper-detection point for O(n²) cumulative population work and longer write-lock holds.

Run:

```sh
python benchmarks/probe_outbox_attempt_journal_scaling.py --sizes 10,50,100,250
```

The probe reports population throughput, history-read p50/p95, and next-append latency. It verifies the final history and appended attempt index before reporting. It uses fresh temporary SQLite databases and descriptive timings only; no CI threshold or performance result is claimed until the probe is actually executed on a named environment. This local benchmark says nothing about remote anchor latency, provider behavior, multi-host coordination, power-loss durability, or exactly-once delivery.
