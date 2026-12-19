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

No shell, arbitrary Python, filesystem browsing/writes, network fetch, credential access, provider activation, external integration, memory approval, or permission escalation tool exists. The runtime API requires an explicit authorization callback for every invocation; there is no implicit allow path for internal callers. The invocation route rechecks the active workspace membership and `agents:invoke` capability immediately before tool execution. The `memory.propose` write path repeats that check while holding the same SQLite write transaction used for the proposal, so a concurrent membership or capability revocation cannot slip between the final authorization check and proposal persistence.

## Input/output and audit

Tool arguments are capped at 20,000 UTF-8 bytes. Search limits, context limits, and memory fields have additional per-tool bounds. Results are capped at 20,000 serialized bytes. Knowledge search returns bounded excerpts. The SQLite-backed runtime enforces workspace-local quotas inside the same `BEGIN IMMEDIATE` transaction as run creation: by default, at most four concurrently running invocations and 100 invocation starts per UTC calendar day. Completed and failed attempts both consume the daily allowance; rejected attempts do not create audit runs. Expired leases are recovered before concurrency is counted. Both limits can be configured through `create_app()` using `agent_max_active_runs_per_workspace` and `agent_max_runs_per_workspace_per_utc_day`, or for the standard application entry point with `HUMANITY_OS_AGENT_MAX_ACTIVE_RUNS_PER_WORKSPACE` and `HUMANITY_OS_AGENT_MAX_RUNS_PER_WORKSPACE_PER_UTC_DAY`. Explicit `create_app()` arguments take precedence over environment variables. Values must be positive integers; invalid values fail application startup rather than silently falling back. HTTP quota rejection is `429`.

The runtime persists only agent ID, tool name, run status/timestamps, SHA-256 digests of input/result, an error class code, and scoped idempotency receipts for side-effecting tools. Receipts retain the bounded response required to replay a successful request. Raw arguments are not persisted, and tool results are stored only inside these scoped receipts for side-effecting invocations. Append-only events record invocation start and completion/failure with a strict metadata allowlist. Each process has a random worker ID; each active run stores that worker ID and a UTC lease expiry. The default lease is 60 seconds and the invocation renews it every 20 seconds while the tool is executing. Lease durations must be finite positive numbers; zero, negative, NaN, infinity and boolean values are rejected at store construction. A worker can renew or finish only while it still owns an unexpired lease. Expired runs are recovered transactionally under SQLite `BEGIN IMMEDIATE` only by operations carrying an explicit workspace scope, including run creation, history listing, and direct recovery. Store construction never performs global or cross-workspace recovery. Only one concurrent worker can record the interrupted transition. Legacy running rows without lease metadata are treated as orphaned when their workspace is explicitly selected for scoped recovery, not during initialization. First-start schema creation and legacy lease-column migration run under a SQLite `BEGIN IMMEDIATE` write lock so concurrent same-host workers cannot race duplicate `ALTER TABLE` operations.

Agent runs and events are included in workspace export schema 1.5.0. Their live workspace columns are scoped in the active database, while worker IDs and lease expiry remain operational fields excluded from portable JSON. Import validates run/event linkage and rejects event details outside the metadata allowlist. Legacy workspace schemas 1.0.0–1.2.0 remain importable with empty agent audit tables.

Every run creation requires an explicit `workspace_id` and an explicit `principal_id` argument. A non-null principal must be a non-empty identifier and is recorded as the human author of the run and its start event. `principal_id=None` is reserved for an explicitly system-originated run; it never falls back to the owner principal. When the identity schema is installed, a non-null human principal is checked for existence, human kind, and active status before expired-run recovery can mutate any existing run. The same checks, including the optional principal-lifecycle projection, are repeated inside a SQLite `BEGIN IMMEDIATE` transaction immediately before the run, start event, and authorship record are written. This closes the revocation race between preflight/recovery and run creation. A missing identity schema is tolerated only for standalone legacy-store use; normal application startup installs the identity migrations.


## API

- \`GET /v1/agents\`
- \`GET /v1/agents/tools?agent_id=researcher\`
- \`POST /v1/agents/{agent_id}/invoke\` with \`tool_name\` and an \`arguments\` object; `memory.propose` additionally requires a caller-stable `idempotency_key` (1-128 printable characters).
- \`GET /v1/agents/runs\`
- \`GET /v1/agents/events?run_id=...\`

Every endpoint uses the existing authentication boundary. The UI exposes a manual one-tool runner. The curator can submit a pending memory proposal but cannot approve it. Proposal creation and run completion execute inside one SQLite `BEGIN IMMEDIATE` transaction that first verifies and renews the invoking worker's live lease. The proposal, its `proposal_created` audit event, the completed run state, its terminal event, and a durable idempotency receipt commit atomically. The receipt is scoped by workspace, principal, agent, tool, and caller-provided key. A retry with the same key and identical arguments returns the original response without creating another proposal; reuse with different arguments is rejected. Concurrent retries serialize under SQLite's write lock. A crash before commit rolls back both proposal and receipt; a crash after commit leaves the original response available for retry. An expired or reassigned lease cannot create the proposal. The audit actor is the initiating agent ID (for example, `curator`); direct owner API proposals remain attributed to `owner`.

## Limits

This is not yet an autonomous AI agent platform. It does not generate plans, call a model, execute multi-step workflows, run tools in an OS sandbox, or handle external side effects. Tool allowlists reduce capability but do not replace OS-level process isolation, host hardening, or deployment controls.


## Operational hardening note

Event listing is bounded to 100 records per request, and run completion is accepted only once while the run is in the `running` state. Worker IDs and lease expiry are operational metadata and are excluded from portable workspace schema 1.5.0. Lease expiry timestamps for renewal, recovery, completion, and the creation transaction are sampled only after the operation acquires SQLite's `BEGIN IMMEDIATE` write lock; time spent waiting for database contention therefore cannot resurrect an expired lease or consume a new run's lease before insertion. If invocation is interrupted by cancellation or process shutdown before terminal commit, its run remains `running` until its lease expires and scoped recovery records it as `failed` with `error_code=interrupted`. Side effects performed inside the lease transaction roll back with the interruption; the runtime does not claim completion. Runs and events are filtered by the resolved workspace on HTTP reads; additional human principals remain behind the application's fail-closed non-owner gate. Multi-worker support is limited to same-host processes sharing one local SQLite database on a filesystem with reliable locking. Multi-host deployments, network filesystems, and mixed-version rolling upgrades are unsupported. Stop all application processes before upgrading to the lease-aware version. Independent security review is not a project release gate. The worker token rotates if a preloaded app is forked after store construction. Leases use the shared host's UTC wall clock without skew compensation: forward clock steps may expire leases early and backward steps may delay recovery. Keep time synchronization healthy; after a detected clock step, stop all workers and inspect active runs before restarting.
