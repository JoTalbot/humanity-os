# SQLite lease fencing across independent processes

## Question

Does the lease/result commit invariant survive actual independent processes
contending for SQLite's writer lock, and what happens in both possible lock
orders?

## Probe

Run on Python 3.11+:

```sh
python benchmarks/probe_sqlite_lease_multiprocess_fencing.py --iterations 3
```

The standard-library probe uses `multiprocessing.get_context("spawn")`, a
temporary SQLite database, and independent connections. It deliberately
orders two races:

1. **Side-effect transaction wins.** The old worker acquires
   `BEGIN IMMEDIATE`, verifies owner/token/expiry, renews the lease, and
   commits a result in the same transaction. A second process signals
   synchronously immediately before its own `BEGIN IMMEDIATE` and attempts
   reclamation while the first holds the writer lock for at least 650 ms. After
   the first commits,
   the reclaimer must observe the renewed expiry and decline reassignment.
2. **Reassignment wins.** A replacement process atomically changes owner and
   increments the token after expiry, then commits its result. The old worker
   subsequently attempts a result write and must reject the stale owner/token.

The logical timestamps are intentionally fixed so the race ordering is
reproducible; this is a concurrency/transaction probe, not a wall-clock lease
scheduler or latency benchmark.

## Expected observations

- If the side-effect transaction obtains the SQLite writer lock first, lease
  renewal and local result commit are indivisible relative to reclamation.
- If reassignment commits first, a stale owner/token cannot overwrite the
  replacement result.
- The safety property depends on the lease check and side effect sharing the
  same transactional database and transaction boundary. A check in one
  transaction followed by a write in another reintroduces a time-of-check /
  time-of-use race.

## Architectural relevance

The current `AgentRuntimeStore.owned_lease_transaction()` in
`src/humanity_os/agent_runtime.py` uses `BEGIN IMMEDIATE`, renews the lease
under the write lock, and yields the connection so the caller can commit a
local side effect in that transaction. The probe models this contract at the
SQLite primitive level. It does not invoke that production method, nor does
it establish that every production side effect uses it.

Before adopting this pattern elsewhere, verify that:
- lease ownership/expiry validation and the side effect are in one transaction;
- every result/state write path follows the same rule;
- external provider calls are not mistaken for SQLite-atomic effects;
- busy timeout, transaction duration, and cancellation behavior are bounded;
- WAL, network filesystems, and multi-host deployment assumptions are tested
  separately if they are part of the supported deployment model.

## Evidence limits

- Synthetic SQLite schema and two independent spawned processes only.
- Uses SQLite's default journal mode and a fixed logical clock.
- Does not test production runtime, production schema, WAL mode, network
  filesystems, multiple hosts, process crashes at every instruction boundary,
  provider APIs, or external side effects.
- No production code, schema, API, auth/ACL, dependencies, CI workflows, or
  provider defaults are changed.
