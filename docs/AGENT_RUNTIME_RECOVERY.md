# Agent Runtime recovery procedures

This runbook applies to the constrained local Agent Runtime using one same-host SQLite database. Multi-host operation, network filesystems, and mixed-version rolling upgrades are unsupported.

## Normal recovery

1. Stop duplicate or stale application processes before maintenance.
2. Verify the configured database path and that its filesystem supports reliable SQLite locking.
3. Start the application normally. Runtime initialization serializes schema migration with `BEGIN IMMEDIATE` and transactionally recovers legacy/orphaned or expired `running` rows before a new invocation starts.
4. Inspect `GET /v1/agents/runs` through an authenticated owner session. Inspect `GET /v1/agents/events?run_id=...` for append-only lifecycle metadata. Raw tool arguments and results are intentionally not retained.
5. Retry only as a new explicit authenticated invocation after confirming the previous run no longer owns a live lease.

Do not manually edit `agent_runs` or `agent_events`. Event rows are append-only; direct edits can invalidate audit history.

## Lease loss

A worker that loses its lease must not renew or complete the run. Treat `AgentRunLeaseLost` as terminal for that invocation. Check run history and events, verify that the run is no longer `running`, and only then submit a new invocation. The memory-proposal path verifies the live lease in the same SQLite write transaction as proposal and terminal audit writes, preventing a stale worker from creating a proposal.

## Clock step or duplicate workers

Leases use UTC wall-clock time without skew compensation. A forward clock step can expire leases early; a backward step can delay recovery. If a significant clock step or duplicate workers are suspected, stop all application processes, verify that only the intended host accesses the database, check filesystem/SQLite health, restart one process, and inspect run/event history before restoring normal same-host worker count. Never move the active database to a network filesystem.

## Upgrade and backup

- Stop all application processes before upgrading; mixed-version rolling upgrades are unsupported.
- Take a verified SQLite backup using the project's supported procedure before maintenance.
- Keep the database and backups under host-level access controls; they contain sensitive workspace data.
- Do not delete or rewrite append-only event history as cleanup.
- If integrity is in doubt, stop writers and use the established backup/restore procedure; do not experiment on the only copy.

## Security boundaries

The runtime is not an OS sandbox. Keep it loopback-only, authentication enabled, and non-owner API access denied until workspace authorization is complete. Tool allowlists do not make multi-host deployment safe.

See `AGENT_RUNTIME.md`, `LOCAL_DEVELOPMENT.md`, and `../security/THREAT_MODEL.md` for design and deployment constraints.
