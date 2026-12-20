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

Use this procedure when an invocation appears stuck, a worker exits unexpectedly, or a runtime upgrade is required. It applies only to the supported deployment shape: same-host processes sharing one local SQLite database on a filesystem with reliable SQLite locking. Do not use it to operate a multi-host or network-filesystem deployment.

1. **Preserve the evidence.** Record the application version/commit, UTC time, affected run ID (if known), and the observed error. Do not copy raw tool arguments or results into tickets or logs; runtime audit records intentionally retain digests and bounded metadata rather than payloads.
2. **Check whether the worker is still active.** A run may legitimately remain `running` while its lease is unexpired. Do not edit its row, delete its events, or start a competing worker as a workaround. The lease owner alone may renew or complete it.
3. **For a planned upgrade or uncertain worker state, stop every application process using the database.** Confirm the service/CLI workers have exited before upgrading. Mixed old/new runtime processes against the same database are unsupported.
4. **Take and verify a safety backup while the application is stopped.** Use the documented `humanity-os --backup-to <path>` and `humanity-os --verify-backup <path>` commands. Keep the backup access-restricted and separate from the active database directory; follow [Data retention](DATA_RETENTION.md). Do not proceed if verification fails.
5. **Restart the application using one compatible version and the same database.** Runtime initialization recovers expired leases transactionally before accepting a new invocation. It also handles legacy running rows without lease metadata. Recovery marks the interrupted run and records its terminal event; it does not replay the tool or repeat its side effects.
6. **Inspect the run history through the authenticated owner API/UI.** Listing run history also triggers expired-run recovery. Correlate the run status with its event history. A recovered interrupted run is terminal; submit a new invocation explicitly only after the owner has reviewed whether repeating the operation is safe.
7. **If recovery does not complete, stop the application and preserve the database plus verified backup.** Capture sanitized error output and escalate for code-level diagnosis. Do not manually change lease timestamps, worker IDs, run states, or audit events with SQL; doing so can defeat fencing and append-only audit guarantees. Restore only through the documented, confirmation-gated restore procedure, and only into the intended disposable/recovery target after verifying the safety backup.
8. **Check host time before resuming normal work.** Leases use UTC wall-clock time without skew compensation. A forward clock step can expire a live lease early; a backward step can delay recovery. After a detected clock step, stop all workers, inspect active runs and events, ensure time synchronization is healthy, then restart one compatible worker set.

### Recovery guarantees and non-guarantees

- Recovery is transactional under SQLite `BEGIN IMMEDIATE`; concurrent same-host recoverers should produce only one interrupted transition.
- A worker whose lease expired or was reassigned is fenced from renewing or completing the run. The invocation is not automatically retried.
- A crash can leave an operation's external effect uncertain if future tools add side effects. Review the tool's effect before manually resubmitting; current built-in tools are local and constrained, but the runtime does not provide general exactly-once execution.
- This procedure is not a substitute for tested backups, filesystem integrity, host monitoring, or an independent recovery exercise. The broad operator acceptance runbook is currently deferred by owner decision; do not schedule it without renewed authorization.
