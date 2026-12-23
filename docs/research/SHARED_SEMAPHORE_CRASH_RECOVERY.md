# Research: crash recovery for shared provider-capacity permits

**Status:** research-only synthetic experiment; no production behavior is changed.

## Question

Does a same-host `multiprocessing.BoundedSemaphore` recover a capacity slot when a worker is killed while holding it?

## Finding

No. A raw semaphore tracks a counter, not permit ownership or worker liveness. If a process is terminated after `acquire()` and before `release()`, the permit remains consumed. A replacement worker cannot acquire the only slot, even though the original process no longer exists.

This is a separate limitation from process-local capacity multiplication: a shared semaphore can enforce a global same-host ceiling during normal operation, while still permanently losing capacity after abrupt worker death.

## Reproduction

Run:

```sh
python benchmarks/probe_shared_semaphore_crash_recovery.py
```

The dependency-free probe uses the multiprocessing `spawn` context and a one-slot bounded semaphore. It first verifies normal release/reacquire, then starts a child that acquires the slot and blocks. The parent terminates and reaps that child, then attempts a bounded reacquire.

Expected result:
- normal release allows reacquire;
- the killed holder exits non-zero;
- reacquire after abrupt termination times out, demonstrating a stranded permit.

The probe intentionally uses a short timeout and a disposable semaphore object; it does not attempt unsafe counter repair.

## Architecture implications

1. A raw multiprocessing semaphore is not crash-recoverable quota accounting.
2. Do not "repair" capacity by blindly releasing permits after observing worker death: the coordinator must know which worker owned which permit, and must avoid double-release races.
3. For same-host coordination, use an ownership-aware registry with worker identity and generation/lease metadata, or recreate the entire budget only after a coordinated worker-pool restart that guarantees no old holder remains.
4. For multi-host deployments, use a durable coordinator with atomic ownership, lease expiry, fencing tokens, and bounded/fail-closed acquisition. Provider-side quota enforcement remains the strongest final guard.
5. Define recovery semantics explicitly: maximum lease duration, heartbeat interval, stale-owner detection, process restart behavior, and what happens when the coordinator is unavailable.
6. Keep provider-call lifetime separate from caller lifetime. A cancelled HTTP caller must not release a permit while underlying provider work is still active.

## Evidence boundary

This is a synthetic local-process experiment. It does not invoke ModelGateway, FastAPI, provider SDKs, network I/O, ASGI worker lifecycle, Redis/database coordination, or a production lease manager. It proves the raw semaphore failure mode under abrupt local process termination, not a production outage or a recommended implementation. It does not measure throughput or recommend a specific distributed-lock package. No production runtime, API, schema, auth/ACL, dependencies, CI workflow, or provider defaults are changed.
