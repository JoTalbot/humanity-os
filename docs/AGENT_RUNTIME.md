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

## Operator recovery procedure

Use this procedure after an unexpected process exit, a stuck invocation, a detected host-clock step, or a runtime upgrade. Recovery is automatic and lease-fenced; operators should not edit run, event, worker, or lease rows directly.

1. **Stop every runtime process** using the database. Confirm no old worker or second application instance is still running. Do not perform recovery with mixed application versions.
2. **Check the supported storage boundary.** Recovery is supported only for same-host processes sharing one local SQLite database on a filesystem with reliable SQLite locking. Do not restart against a network filesystem or attempt multi-host recovery.
3. **Preserve a pre-recovery snapshot.** With the application processes stopped, create and verify a SQLite backup using the configured database path:
   ```sh
   HUMANITY_OS_DB=/path/to/knowledge.sqlite3 humanity-os --backup-to /secure/backups/pre-agent-recovery.sqlite3
   HUMANITY_OS_DB=/path/to/knowledge.sqlite3 humanity-os --verify-backup /secure/backups/pre-agent-recovery.sqlite3
   ```
   Keep the backup access-controlled; it contains workspace data. Use a unique destination that does not overwrite an earlier recovery snapshot.
4. **Check the host clock** against the host's approved time source before restarting. Leases use UTC wall-clock timestamps without skew compensation. If the clock stepped or its history is uncertain, keep all workers stopped and record the uncertainty; do not extend or rewrite lease expiries by hand.
5. **Restart one application instance** on the supported loopback interface. Runtime initialization performs lease-schema migration and transactionally recovers expired or legacy running rows before accepting new invocations:
   ```sh
   HUMANITY_OS_DB=/path/to/knowledge.sqlite3 humanity-os --host 127.0.0.1
   ```
6. **Verify the recovery result** using an authenticated owner session. Read `GET /v1/agents/runs`, then inspect `GET /v1/agents/events?run_id=<run-id>` for each affected run. Confirm an expired invocation has one interrupted terminal transition and that no stale worker appended later events. A run that still has a live lease is not eligible for expiry recovery; do not force it to a terminal state.
7. **Resume normal operation only after verification.** Start additional same-host workers only if required, using the same application version and local database. Record the backup location, affected run IDs, observed terminal states, clock observations, and any recovery errors in the operational incident record.

If initialization fails, SQLite reports persistent locking/corruption errors, or the run/event history does not show the expected single terminal transition, stop all workers again and preserve the database plus backup for investigation. Do not delete lease metadata, manually mark runs complete, or restore a backup over the active database as a first-line fix. A restore is a separate data-recovery operation requiring the documented CLI safety-backup and confirmation controls.

