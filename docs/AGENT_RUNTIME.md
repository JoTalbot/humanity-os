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

Every invocation call through the Python runtime API must supply explicit `workspace_id` and `principal_id` arguments. Every workspace-scoped `AgentRuntimeStore` operation must supply an explicit `workspace_id`; run creation must also supply an explicit principal. A non-null principal is recorded as the human author; `principal_id=None` is reserved for an explicitly system-originated run. Neither API silently falls back to the owner identity. Startup recovery explicitly targets the local owner workspace, and callers may pass `None` only to request a no-op recovery. HTTP handlers pass the workspace resolved by the request authentication boundary. Every endpoint uses the existing authentication boundary. The UI exposes a manual one-tool runner. The curator can submit a pending memory proposal but cannot approve it. Proposal creation and run completion execute inside one SQLite `BEGIN IMMEDIATE` transaction that first verifies and renews the invoking worker's live lease. The proposal, its `proposal_created` audit event, the completed run state, and its terminal event commit atomically; an expired or reassigned lease cannot create the proposal. The audit actor is the initiating agent ID (for example, `curator`); direct owner API proposals remain attributed to `owner`.

## Limits

This is not yet an autonomous AI agent platform. It does not generate plans, call a model, execute multi-step workflows, run tools in an OS sandbox, or handle external side effects. Tool allowlists reduce capability but do not replace OS-level process isolation, host hardening, or deployment controls.


## Operational hardening note

Event listing is bounded to 100 records per request, and run completion is accepted only once while the run is in the `running` state. Worker IDs and lease expiry are operational metadata and are excluded from portable workspace schema 1.5.0. Runs and events are filtered by the resolved workspace on HTTP reads; additional human principals remain behind the application's fail-closed non-owner gate. Multi-worker support is limited to same-host processes sharing one local SQLite database on a filesystem with reliable locking. Multi-host deployments, network filesystems, and mixed-version rolling upgrades are unsupported. Stop all application processes before upgrading to the lease-aware version. Independent security review is not a project release gate. The worker token rotates if a preloaded app is forked after store construction. Leases use the shared host's UTC wall clock without skew compensation: forward clock steps may expire leases early and backward steps may delay recovery. Keep time synchronization healthy; after a detected clock step, stop all workers and inspect active runs before restarting.


## Recovery and operator runbook

### Supported recovery model

Agent Runtime runs are explicit, synchronous one-tool invocations. There is no autonomous scheduler or background queue to restart. A run left in `running` after its worker disappears is an interrupted invocation, not a request to replay the tool.

Each worker owns a random process-specific ID and a finite UTC lease. The default lease is 60 seconds and the heartbeat interval is 20 seconds. A worker may renew or finish only while it still owns an unexpired lease. Recovery is transactional under SQLite `BEGIN IMMEDIATE`; concurrent observers must produce at most one interrupted terminal transition and one failure event.

### Routine startup and recovery

1. Stop any old application processes before upgrading the runtime. Mixed-version rolling upgrades and multi-host operation are unsupported.
2. Keep the database on a local filesystem with reliable SQLite locking. Do not use a network filesystem or shared multi-host database.
3. Start the application normally. Runtime initialization creates/migrates its lease schema and recovers orphaned legacy or expired `running` rows before accepting a new invocation.
4. Inspect `GET /v1/agents/runs` for failed runs with `error_code=interrupted`. Run history listing also performs expired-lease recovery.
5. Inspect the corresponding events with `GET /v1/agents/events?run_id=...`. The expected recovery history is a start event followed by exactly one failure event.
6. Treat the interrupted tool as **not replayed**. Review its intended effect and source state, then submit a new explicit invocation only if it is still required and safe.

### Failure interpretation

- `interrupted`: the lease expired or a legacy running row had no lease metadata. The runtime records failure; it does not retry automatically.
- Lease ownership/expiry error: the worker no longer has authority to renew or complete that run. Do not force completion or reuse its worker identity.
- SQLite busy/locking or migration error: stop competing processes, preserve the database and logs, verify local filesystem/SQLite health, then restart one process. Do not delete lease columns or bypass migration locks.
- Clock discontinuity: leases use the shared host UTC wall clock without skew compensation. After a detected forward/backward clock step, stop all workers, inspect active runs and event history, and restart only after time synchronization is healthy.

### Backup and restore

Use the documented encrypted backup and guarded restore commands in the repository README/operator documentation. Preserve the original database and create the required safety backup before restore. Stop all application processes before replacing/restoring the database. After restoring a **SQLite database backup**, start one process and inspect run history. A SQLite backup preserves the operational `worker_id` and `lease_expires_at` columns: a restored `running` row with an unexpired lease may remain `running` until that lease expires, after which normal startup or run-history access recovers it as `interrupted`. Do not assume restore itself invalidates a preserved lease; do not manually clear lease fields. By contrast, a **portable workspace export/import** intentionally excludes worker IDs and lease expiry, so imported active runs have no live worker lease and are recovered as interrupted. Do not copy operational worker IDs or lease expiry into portable exports; they are intentionally excluded.

### Recovery safety constraints

- Never automatically replay an interrupted tool call: even a currently read-only tool may have changed behavior in a future version.
- Do not mark a run completed unless the original worker still owns a live lease.
- Do not manually edit run/event rows to make the UI appear healthy.
- Do not run multiple hosts against one SQLite file.
- Keep recovery transactional and exactly-once under concurrent same-host workers.

### Verification

Run the targeted runtime suite and full repository checks:

```sh
python -m pytest -q tests/test_agent_runtime.py
python -m pytest -q
```

The runtime tests include expired-lease recovery, concurrent exactly-once recovery, forked-worker identity, heartbeat renewal, legacy-row migration, export/import behavior, and recovery of imported running rows. Confirm the exact commit SHA has a fully successful CI run before treating the change as integration-ready.
