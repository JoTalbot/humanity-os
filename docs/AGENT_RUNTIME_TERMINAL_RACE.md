# Agent Runtime terminal-transition race regression

`tests/test_agent_runtime_terminal_race.py` exercises the boundary where a
worker attempts to complete an invocation just before its lease expires while
another process attempts recovery just after expiry.

The test starts both processes together and lets them contend for SQLite's
write lock. Exactly one terminal transition must win:

- If the lease owner commits completion first, recovery must find no running
  expired row and report zero recoveries.
- If recovery commits first, the stale completion must be rejected with
  `AgentRunLeaseLost`, and recovery must append the single interrupted event.

Both outcomes require exactly one terminal event and a final state consistent
with that event. The test repeats the race against independent local SQLite
databases to exercise process scheduling variation.

This is a same-host, local-SQLite concurrency regression. It does not establish
multi-host or network-filesystem guarantees and does not change the fail-closed
non-owner `/v1/*` authorization boundary.
