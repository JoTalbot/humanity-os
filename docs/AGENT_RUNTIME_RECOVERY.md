# Agent Runtime recovery runbook

## Supported operating model

Agent Runtime coordinates workers on **one host**, sharing one local SQLite database on a filesystem with reliable SQLite locking. Multi-host workers, network filesystems, and mixed-version rolling upgrades are unsupported. The default lease is 60 seconds; the invocation renews it every 20 seconds. Timestamps use the host's UTC wall clock without skew compensation.

The runtime is a constrained one-tool invocation facility, not an autonomous scheduler or an OS sandbox. Run/event history stores digests and allowlisted metadata rather than raw arguments or results. Memory proposals remain pending until a separate owner approval.

## Normal crash recovery

1. Stop/restart the HUMANITY OS process normally after an unexpected worker exit; do not manually edit `agent_runs` or `agent_events`.
2. During runtime initialization, the store takes a SQLite `BEGIN IMMEDIATE` write lock and recovers rows whose status is `running` but whose lease is expired or missing (including legacy rows without lease metadata).
3. Recovery marks the run `failed`, records error code `worker_interrupted`, and appends the interruption event in the same serialized recovery operation. Competing workers cannot create duplicate terminal transitions.
4. Inspect the run history through the authenticated `GET /v1/agents/runs` endpoint and the corresponding events through `GET /v1/agents/events?run_id=...`. Event listing is bounded; use pagination/filters supported by the API rather than querying or changing live state.
5. Retry the user's intended operation explicitly. The runtime does not automatically replay an interrupted tool call.

## If a run appears stuck

- First confirm whether the process that owned the lease is still running. Do not start a second host or point another deployment at the same database.
- Check host time synchronization. A forward UTC clock step can expire a live lease early; a backward step can delay expiry and recovery.
- If a clock step is suspected, stop all workers, preserve a copy of the SQLite database using the documented backup procedure, inspect run history, restore healthy time synchronization, and restart one worker. Startup recovery will handle expired/orphaned rows.
- Never extend a lease by editing SQLite rows, delete audit events, or force a terminal status. Events are append-only and stale workers are fenced from renewing or completing a run they no longer own.

## Upgrade and database safety

- Stop **all** application processes before upgrading to the lease-aware version. Mixed-version rolling upgrades are unsupported.
- Preserve a consistent SQLite backup before an upgrade using the documented `humanity-os --backup-to PATH` procedure. Keep backups protected as sensitive personal data.
- First-start schema creation and legacy lease-column migration are serialized with `BEGIN IMMEDIATE`. Legacy running rows without worker/expiry metadata are treated as orphaned.
- If SQLite reports locking, corruption, or I/O errors, stop workers and preserve the database and logs before attempting repair. Do not delete the database or attempt ad hoc schema surgery.
- For encrypted backup verification/restore and its required safety backup, follow the backup commands documented in the repository README and local development guide; that workflow is separate from Agent Runtime lease recovery.

## Operational limits and escalation

- Only same-host processes sharing local SQLite with reliable locking are supported.
- The worker identity rotates after a preloaded application is forked; parent and child must not share lease ownership.
- A run's lease is valid only while it is `running`, owned by the current worker ID, and strictly unexpired. A stale worker receives `AgentRunLeaseLost` and must not retry the side effect under the old run.
- Recovery does not prove that an external side effect did not happen. Current built-in tools are local and bounded; if future tools add external effects, they need explicit idempotency/approval design before release.
- For suspected data corruption or a security incident, keep the original database and logs unchanged, stop the service, and follow the repository's backup/incident procedures. Do not expose database contents in public issue reports.
