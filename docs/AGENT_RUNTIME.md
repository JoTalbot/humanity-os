# Constrained Local Agent Runtime 0.1

## Design

The initial Agent Runtime is a capability registry and one-tool invocation boundary. An owner explicitly submits each invocation through an authenticated API request. There is no background scheduler, autonomous loop, model-driven tool planner, or automatic chain of tool calls.

Built-in profiles:

- \`researcher\`: \`knowledge.search\`, \`documents.search\`, \`documents.context\`.
- \`curator\`: \`documents.search\`, \`documents.context\`, \`memory.propose\`.

The tool catalog classifies each capability by risk and side effects. Unknown agents, unknown tools, and tools not granted to a profile are denied.

## Tool boundary

| Tool | Capability | Effect |
|---|---|---|
| \`knowledge.search\` | Read local owner knowledge | Read-only, bounded summaries |
| \`documents.search\` | Search local text/Markdown chunks | Read-only, bounded source excerpts |
| \`documents.context\` | Prepare source-cited context | Read-only, local-only |
| \`memory.propose\` | Create a memory proposal | Writes only \`pending_review\`; owner approval remains separate |

No shell, arbitrary Python, filesystem browsing/writes, network fetch, credential access, provider activation, external integration, memory approval, or permission escalation tool exists.

## Input/output and audit

Tool arguments are capped at 20,000 UTF-8 bytes. Search limits, context limits, and memory fields have additional per-tool bounds. Results are capped at 20,000 serialized bytes. Knowledge search returns bounded excerpts.

The runtime persists only agent ID, tool name, run status/timestamps, SHA-256 digests of input/result, and an error class code. It does not persist raw arguments or tool results. Append-only events record invocation start and completion/failure with a strict metadata allowlist. Each process has a random worker ID; each active run stores that worker ID and a UTC lease expiry. The default lease is 60 seconds and the invocation renews it every 20 seconds while the tool is executing. Lease durations must be finite positive numbers; zero, negative, NaN, infinity and boolean values are rejected at store construction. A worker can renew or finish only while it still owns an unexpired lease. Expired runs are recovered transactionally under SQLite `BEGIN IMMEDIATE` during runtime initialization, before a new invocation starts, and when run history is listed. Only one concurrent worker can record the interrupted transition. Legacy running rows without lease metadata are treated as orphaned and recovered during runtime initialization. First-start schema creation and legacy lease-column migration run under a SQLite `BEGIN IMMEDIATE` write lock so concurrent same-host workers cannot race duplicate `ALTER TABLE` operations.

Agent runs and events are included in workspace export schema 1.5.0. Their live workspace columns are scoped in the active database, while worker IDs and lease expiry remain operational fields excluded from portable JSON. Import validates run/event linkage and rejects event details outside the metadata allowlist. Legacy workspace schemas 1.0.0–1.2.0 remain importable with empty agent audit tables.

## API

- \`GET /v1/agents\`
- \`GET /v1/agents/tools?agent_id=researcher\`
- \`POST /v1/agents/{agent_id}/invoke\` with \`tool_name\` and an \`arguments\` object
- \`GET /v1/agents/runs\`
- \`GET /v1/agents/events?run_id=...\`

Every endpoint uses the existing authentication boundary. The UI exposes a manual one-tool runner. The curator can submit a pending memory proposal but cannot approve it. Proposal creation and run completion execute inside one SQLite `BEGIN IMMEDIATE` transaction that first verifies and renews the invoking worker's live lease. The proposal, its `proposal_created` audit event, the completed run state, and its terminal event commit atomically; an expired or reassigned lease cannot create the proposal. The audit actor is the initiating agent ID (for example, `curator`); direct owner API proposals remain attributed to `owner`.

## Limits

This is not yet an autonomous AI agent platform. It does not generate plans, call a model, execute multi-step workflows, run tools in an OS sandbox, or handle external side effects. Tool allowlists reduce capability but do not replace OS-level process isolation, host hardening, or deployment controls.


## Operational hardening note

Event listing is bounded to 100 records per request, and run completion is accepted only once while the run is in the `running` state. Worker IDs and lease expiry are operational metadata and are excluded from portable workspace schema 1.5.0. Runs and events are filtered by the resolved workspace on HTTP reads; additional human principals remain behind the application's fail-closed non-owner gate. Multi-worker support is limited to same-host processes sharing one local SQLite database on a filesystem with reliable locking. Multi-host deployments, network filesystems, and mixed-version rolling upgrades are unsupported. Stop all application processes before upgrading to the lease-aware version. Independent security review is not a project release gate. The worker token rotates if a preloaded app is forked after store construction. Leases use the shared host's UTC wall clock without skew compensation: forward clock steps may expire leases early and backward steps may delay recovery. Keep time synchronization healthy; after a detected clock step, stop all workers and inspect active runs before restarting.


## Recovery runbook

The runtime uses SQLite-backed worker leases to distinguish a live invocation from an interrupted one. Treat an expired run as failed; never replay its tool call automatically. A tool may have completed an external or local effect immediately before its worker stopped, and this runtime does not provide general idempotency or exactly-once execution.

### Before maintenance or recovery

1. Stop accepting new invocations at the application/process supervisor.
2. Allow active invocations to finish within the deployment's normal shutdown grace period. Do not start a second worker against a different database copy.
3. Take a consistent SQLite backup using the documented HUMANITY OS backup command. Keep the backup encrypted and access-restricted.
4. Record the maintenance time in UTC and preserve the application logs needed to correlate run IDs. Logs and backups may contain sensitive operational context; do not paste raw arguments or results into tickets.

### Startup recovery

1. Start the application against the intended database only after confirming no old process is still serving that database.
2. During store initialization, the runtime runs transactional recovery under SQLite `BEGIN IMMEDIATE`. A run still marked `running` with a missing lease expiry (legacy row) or an expiry at/before the current UTC time is changed to `failed` with error code `interrupted`; an append-only failure event is recorded in the same transaction.
3. Recovery also runs before a new run starts and when run history is listed. Concurrent same-host workers serialize through SQLite's write lock, so only one can record the interrupted transition.
4. Inspect the affected run history and events. Treat each interrupted invocation as requiring owner review; decide manually whether the intended operation needs to be retried after checking its possible side effects.
5. Verify the service health endpoint and perform a harmless read-only invocation before resuming normal traffic.

### Lease and clock handling

- The default lease is 60 seconds; the heartbeat interval is one third of the configured duration. A worker may renew or finish only while it owns a non-expired lease.
- If a worker loses its lease, it must stop treating the invocation as authoritative. A stale worker cannot complete a recovered or reassigned run.
- Leases use the host's UTC wall clock and do not compensate for clock skew. A forward clock step can expire work early; a backward step can delay recovery. Keep host time synchronized.
- After a detected clock step, stop all workers, preserve a backup, inspect active runs and their event history, then restart only after the clock is stable. Do not manually extend lease timestamps to conceal uncertainty.

### Supported topology and upgrade constraints

- Multi-worker operation is supported only for same-host processes sharing one local SQLite database on a filesystem with reliable SQLite locking.
- Multi-host deployments, network filesystems, and mixed-version rolling upgrades are unsupported.
- Stop all application processes before upgrading the lease-aware schema/runtime. The startup migration uses a write lock, but that is not a rolling-upgrade compatibility guarantee.
- If the database is unavailable, locked beyond the configured SQLite timeout, or recovery cannot commit, fail startup/operation and investigate the database; do not bypass recovery or create a fresh database as an implicit fallback.

### Recovery checklist

- [ ] All old application processes are stopped.
- [ ] A verified, protected backup exists.
- [ ] Host UTC time is synchronized and stable.
- [ ] The intended database path is confirmed.
- [ ] Startup completed without migration/recovery errors.
- [ ] Interrupted runs and corresponding events were reviewed.
- [ ] Any retry was explicitly approved after assessing possible duplicate effects.
- [ ] Health and read-only smoke checks passed.

This procedure restores runtime bookkeeping; it cannot prove whether a tool's intended effect happened before interruption. Human review is required before retrying a non-read-only operation.
