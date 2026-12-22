# Agent Runtime lease-renewal race regression

`tests/test_agent_runtime_lease_renewal_race.py` races a worker's lease
renewal just before expiry against a recovery worker observing the lease just
after expiry.

The processes contend for the same local SQLite write lock across five
independent databases. Exactly one result is valid:

- Renewal wins: the lease is extended, recovery reports zero recovered runs,
  and the invocation remains running with only its start event.
- Recovery wins: the run becomes failed/interrupted, the stale renewal raises
  `AgentRunLeaseLost`, and exactly one terminal failure event is appended.

This is a same-host, local-SQLite concurrency regression. It does not establish
multi-host or network-filesystem guarantees and does not change the fail-closed
non-owner `/v1/*` authorization boundary.
