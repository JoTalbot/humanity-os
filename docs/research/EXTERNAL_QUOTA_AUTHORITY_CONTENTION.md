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
