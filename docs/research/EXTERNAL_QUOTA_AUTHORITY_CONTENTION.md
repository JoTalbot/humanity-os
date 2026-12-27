# External SQLite quota authority: cross-process contention experiment

## Question

Does the prototype's authority-side `BEGIN IMMEDIATE` transaction preserve the quota and idempotency invariants when independent processes contend for the same SQLite authority file?

## Experimental design

`benchmarks/probe_external_quota_authority_contention.py` launches spawned worker processes, each with its own SQLite connections and authority object. Workers start behind a barrier and race to create reservations. The probe reports throughput, p50/p95 hold latency, admitted calls, quota rejections, durable reservation count, and final authority usage.

Run both modes on the same host and filesystem:

```sh
python benchmarks/probe_external_quota_authority_contention.py --mode unique --workers 4 --attempts-per-worker 100 --amount 1 --quota 100
python benchmarks/probe_external_quota_authority_contention.py --mode shared --workers 4 --attempts-per-worker 100 --amount 1 --quota 100
```

- `unique`: each attempt uses a distinct idempotency key; exactly `min(total attempts, floor(quota / amount))` reservations should be admitted.
- `shared`: every attempt replays one identical idempotency key and payload; exactly one reservation should exist, regardless of call count.

The probe fails if durable usage or reservation count differs from the expected invariant. It is a synthetic same-host contention experiment, not a networked-authority benchmark.

## Regression coverage

`tests/test_external_quota_authority_contention.py` exercises two independent-process schedules:

1. Four processes race 40 unique requests of amount two against quota 12. Exactly six reservations and usage 12 must remain; the other 34 calls must receive quota rejection.
2. Six processes race the same idempotency key and payload. Every process must receive the same reservation ID, and the authority must persist exactly one reservation.

These tests complement the existing thread-level and crash-boundary tests. They specifically verify that serialization and uniqueness are enforced across process boundaries, not merely by in-process locks.

## Interpretation limits

- SQLite processes must share a supported local filesystem; this says nothing about multi-host access or network filesystems.
- The experiment does not model remote RPC latency, leader election, replication lag, split brain, authority failover, or acknowledged-commit durability across host loss.
- The shared-key mode uses identical request contents; conflicting-payload behavior remains covered by the authority unit test.
- Results are workload- and host-dependent. Preserve per-run output and compare multiple worker counts, quotas, and filesystem configurations before making a capacity decision.
- Passing these tests does not make the prototype production-ready. Authentication, tenant isolation, bounded retention, key scoping, fencing, backup/restore, and independent security review remain separate gates.

## Decision

Keep the external authority prototype research-only. The new cross-process tests establish a local SQLite serialization baseline; they do not justify replacing the existing in-process/local quota implementation or claiming distributed atomicity.


## SQLite concurrency boundary

The authority opens a write transaction with `BEGIN IMMEDIATE`. SQLite documents that this acquires the write transaction up front and can return `SQLITE_BUSY` when another writer is active; SQLite permits multiple readers but only one simultaneous writer per database file. The prototype configures a five-second connection timeout, so the probe intentionally fails the scenario on an unexpected SQLite lock/operational error rather than counting it as a quota rejection.

This experiment therefore measures serialization and lock-wait behavior for multiple processes on one host sharing a supported local database file. It does not establish multi-host coordination. In WAL mode, SQLite explicitly requires all participating processes to be on the same host and states that WAL does not work over a network filesystem. The prototype currently uses SQLite's configured default journal mode; the WAL restriction is a deployment boundary, not a claim that this benchmark ran in WAL mode.

References:

- https://www.sqlite.org/lang_transaction.html
- https://www.sqlite.org/wal.html
- https://www.sqlite.org/rescode.html#busy
