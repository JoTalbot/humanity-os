# Agent Runtime heartbeat shutdown under SQLite contention

**Research ID:** R12  
**Date:** 2026-12-24  
**Status:** exploratory; no production change proposed.

## Question

Can the cooperative heartbeat shutdown in `AgentRuntime.invoke()` block after the caller has set the stop event?

## Source observation

On the inspected main snapshot `51e506e4ebec76483f5a35fcd90bbf57309f4f65`:

- `AgentRuntimeStore._connect()` opens SQLite connections with `timeout=10`.
- The heartbeat thread calls `renew_run_lease()` synchronously.
- `stop_heartbeat()` sets a `threading.Event` and then calls an unbounded `heartbeat.join()`.
- The event wakes a thread waiting in `Event.wait()`, but it cannot interrupt a thread already blocked in SQLite's busy handler.

Consequently, shutdown latency is not strictly bounded by the heartbeat interval. If renewal is already waiting for a SQLite writer lock, the join can wait for lock release or SQLite's busy timeout. This is a control-flow implication, not evidence that production requests currently experience the delay.

## Probe

Run:

```sh
python benchmarks/probe_heartbeat_shutdown_sqlite.py
```

The standard-library probe creates a SQLite writer lock, starts a second thread that attempts an UPDATE, sets the stop event while that UPDATE is blocked, then measures the join duration. It includes an idle/no-lock control and several short lock holds. The default SQLite timeout mirrors the inspected 10-second connection timeout.

The probe is an equivalent synchronization/SQLite harness. It does not import or execute `AgentRuntimeStore`, and it does not claim production latency.

## Interpretation and adoption gates

- Expected shape: no-lock shutdown is near-immediate; with a held writer lock, shutdown tracks the remaining lock hold time.
- A lock held beyond the configured busy timeout may cause SQLite to raise `OperationalError`; the worker then exits and join returns after the timeout.
- The current `renew_lease()` catches `sqlite3.Error` and marks the heartbeat as lost. A slow shutdown can therefore delay result finalization or exception propagation even though cancellation has been requested.
- Do not introduce daemon-thread abandonment or silently ignore lease-loss state: either could allow a tool result to be committed without a live lease.
- Any production change should first add deterministic tests for stop-during-lock-wait, lease expiry during shutdown, heartbeat-loss propagation, and concurrent finish/recovery. A bounded join alone is unsafe unless the caller also proves the renewal thread can no longer mutate lease state.

## Limitations

- Synthetic SQLite contention only; no application server, real tool workload, multi-process deployment, or production database measurements.
- Short lock holds characterize the mechanism, not the worst-case 10-second busy timeout.
- No production defect, incident, throughput impact, or capacity forecast is asserted.
- No production code, tests, schema, dependencies, access policy, or CI workflows are changed.
