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


## Recovery and operator runbook

Agent Runtime recovery is lease-based. A run is active only while its status is `running`, its worker ID matches the current process, and its UTC lease expiry is later than the operation time. The default lease is 60 seconds; the active invocation renews it every 20 seconds. Do not manually edit lease columns, change worker IDs, or mark a run completed by updating SQLite directly.

### Inspect an interrupted invocation

1. Use the authenticated owner session against the loopback API. Request `GET /v1/agents/runs`; the bounded history read first recovers expired or legacy lease-less runs.
2. Identify rows with `status=failed` and `error_code=interrupted`. This means the lease was absent or expired; it does not prove whether the external caller received a response.
3. Request `GET /v1/agents/events?run_id=<run-id>` and review the append-only start/failure events. Event history is bounded to 100 rows.
4. Reconcile the intended action before retrying. In particular, check the pending memory-proposal queue before repeating `memory.propose`; do not infer that a timeout means no side effect occurred.
5. Retry only as a new explicit owner invocation after confirming the intended state. Durable memory still requires a separate owner approval.

The runtime commits `memory.propose`, its proposal audit event, run completion, and terminal event in one `BEGIN IMMEDIATE` transaction after verifying the live lease. A stale worker cannot commit that proposal after lease loss. Other future write-capable tools must preserve the same fencing/transaction contract or add an explicit idempotency and compensation design before they are enabled.

### Upgrade, restart, and clock anomalies

- Before upgrading to a lease-aware version, stop **all** HUMANITY OS application processes. Mixed old/new processes sharing the same database are unsupported.
- Create and verify a non-overwriting SQLite backup using the commands in [Local development — SQLite backup](LOCAL_DEVELOPMENT.md#sqlite-backup). Keep the backup encrypted and access-restricted.
- Upgrade while no worker is running, then start one application process first. Lease/schema initialization is serialized with SQLite `BEGIN IMMEDIATE`; legacy running rows without lease metadata are recovered as interrupted.
- Inspect run history and events after startup before restarting any queued operator work. Recovery is automatic during runtime initialization and history listing; do not delete or rewrite audit rows.
- If SQLite locking errors or an unexpected worker-loss pattern occurs, stop every process, preserve the database and logs, verify a backup, and investigate before restarting. Do not switch to a network filesystem or multi-host deployment as a workaround.
- Leases use the host's UTC wall clock without skew compensation. A forward clock step can expire a live lease early; a backward step can delay recovery. If a clock step is detected, stop all workers, preserve a verified backup, restore reliable time synchronization, and inspect run/event history after a controlled single-process restart.
- If database restore is necessary, use the offline CLI restore procedure in [Local development — SQLite backup](LOCAL_DEVELOPMENT.md#sqlite-backup); stop the service first and retain the pre-restore safety backup. Never restore by copying over a live SQLite database.

### Scope and non-guarantees

Recovery is supported only for same-host processes sharing one local SQLite database on a filesystem with reliable SQLite locking. It is not distributed consensus and provides no multi-host, network-filesystem, or clock-skew guarantee. A recovered run is marked failed/interrupted; the runtime does not automatically replay it.
