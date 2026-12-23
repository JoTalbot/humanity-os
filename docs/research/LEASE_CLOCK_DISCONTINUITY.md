# Research: lease expiry under wall-clock discontinuities

## Finding

The current durable lease implementation in `src/humanity_os/agent_runtime.py` stores `lease_expires_at` as a UTC wall-clock timestamp and compares it with `datetime.now(UTC)` during renewal, finish, and recovery. That is portable across processes and restarts, but it makes lease liveness sensitive to wall-clock steps:

- A backward clock step can keep an abandoned lease apparently live longer than intended.
- A forward clock step can expire a live worker's lease early.
- The existing exact-boundary comparison (`lease_expires_at > now`) is deterministic only if the wall clock is stable.

This is a source-level architectural risk, not a reproduced production failure. No clock-step injection was performed against the production store.

## Prototype

`benchmarks/probe_lease_clock_discontinuity.py` models a local-host lease using:

1. A stable host identity.
2. The operating-system boot ID.
3. A monotonic expiry deadline.

On the same boot, expiry is evaluated only against monotonic time, so NTP/manual wall-clock jumps do not change the result. A lease from a prior boot is immediately recoverable because a process cannot survive a host reboot. Missing identity fails closed; a different host is explicitly unsupported by this local-only design.

The probe covers before/exactly-at/after expiry, reboot, host mismatch, and missing boot identity. It is a deterministic policy probe, not a benchmark and not an integration test of SQLite or production lease code.

## Recommendation

For leases that are guaranteed to remain on one host, persist `host_id`, `boot_id`, and a monotonic deadline (for Linux, boot ID can be read from `/proc/sys/kernel/random/boot_id`). Treat a boot-ID change as worker death and recover the old lease. Do not silently fall back to wall-clock expiry when boot identity is unavailable; either fail closed or use an explicitly documented conservative recovery path.

Before adopting this design, verify:
- supported OS coverage and boot-ID source;
- host identity stability and database locality;
- behavior when the database is copied/restored or moved to another host;
- atomicity of lease assessment and recovery under `BEGIN IMMEDIATE`;
- migration behavior for existing wall-clock-only leases.

For multi-host shared databases, this design is insufficient: host-local monotonic clocks are not comparable. That topology needs a separately designed coordinator or a database/server clock with explicit skew assumptions.

## Evidence boundary

- Production source inspection only; no production files changed.
- Deterministic synthetic probe only; not run in this batch.
- No performance benchmark, multi-process SQLite stress run, full test suite, or CI result is claimed.
- No schema, API, authentication, workspace policy, runtime behavior, or CI workflow changed.
