# Agent Runtime lease clock discontinuity research

**Status:** research prototype; no production change proposed for automatic adoption.

## Question

The current Agent Runtime persists lease expiry as a UTC timestamp and compares it
with `datetime.now(UTC)`. What happens when the host wall clock steps forward or
backward while workers share one local SQLite database?

## Source observation

In `src/humanity_os/agent_runtime.py`, `AgentRuntimeStore._timestamp()` defaults
to `datetime.now(UTC)`. `start_run()`, `renew_run_lease()`,
`owned_lease_transaction()`, `finish_run()`, and `recover_expired_runs()`
persist or compare those UTC timestamps. The operator documentation already
states that wall-clock steps may expire leases early or delay recovery.

This is a lease-availability and recovery-timing concern. It is not evidence that
a stale worker can commit a result: the runtime also checks worker ownership and
lease expiry at the transaction boundary.

## Deterministic prototype

Run:

```bash
python benchmarks/probe_agent_runtime_boottime_lease.py
```

The probe does not change the host clock, open the production database, or
invoke production runtime code. It compares two expiry models against the same
synthetic lease:

| Scenario | UTC wall-clock expiry | Boot-scoped BOOTTIME expiry |
|---|---|---|
| Wall clock jumps forward by 1 hour after 1 second | Expires early | Remains live |
| Wall clock jumps backward by 1 hour and 61 seconds elapse | Remains live too long | Expires |
| Another process starts during the same OS boot | Comparable | Comparable |
| Host reboots | Timestamp remains comparable but may be misleading | Boot ID mismatch fails closed |
| Host suspends for the TTL duration | Depends on wall clock | BOOTTIME includes suspend |

The assertions are deterministic model checks, not an empirical benchmark of
Linux clock behavior or a production acceptance test.

## Candidate design for a future same-host implementation

For the currently documented deployment envelope (multiple processes on one
host, one local SQLite database), a boot-scoped deadline is worth evaluating:

1. Persist `boot_id` and `lease_expires_boottime_ns` alongside the existing
   UTC audit timestamps.
2. Obtain the deadline from Linux `CLOCK_BOOTTIME`, which is monotonic across
   processes during one boot and includes time spent suspended.
3. Treat a missing or different boot ID as expired/orphaned and recover the run
   transactionally under `BEGIN IMMEDIATE`.
4. Keep UTC timestamps for human-readable audit history; do not use them as the
   authoritative lease clock.
5. If BOOTTIME is unavailable, fail closed or use an explicitly documented
   platform-specific clock policy. Do not silently fall back to wall time while
   claiming equivalent guarantees.
6. Keep worker ownership checks and the atomic side-effect/finish transaction.
   A better clock does not replace fencing.

## Important constraints and open questions

- This does not make SQLite safe on network filesystems or across hosts.
- Boot ID is Linux-specific. Windows/macOS need a separate design and tests.
- A schema migration must define behavior for legacy rows that only have
  `lease_expires_at`; safest initial handling is recovery as interrupted rather
  than inventing a boot-relative deadline.
- Host reboot should invalidate all pre-reboot running leases, even if the
  persisted wall-clock expiry is in the future.
- CLOCK_BOOTTIME's suspend-inclusive semantics are intentional here: an
  invocation should not retain a live lease indefinitely while its host sleeps.
  Confirm this operational policy before production adoption.
- This probe does not test NTP slew, leap seconds, virtualization clock behavior,
  VM snapshot/restore, container namespaces, or kernel clock anomalies.
- Production changes require schema design, migration tests, multi-process
  SQLite integration tests, and explicit cross-platform policy review.

## Recommendation

Do not change production code based on this model alone. First decide whether
lease TTL should elapse during host suspend and whether Linux same-boot monotonic
semantics are the supported deployment contract. If yes, prototype a versioned
dual-clock migration on a separate implementation branch and test crash/restart,
reboot, suspend/resume, and concurrent recovery. Otherwise retain UTC expiry and
make the existing clock-step recovery runbook more explicit.
