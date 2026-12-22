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

Event listing is bounded to 100 records per request, and run completion is accepted only once while the run is in the `running` state. Worker IDs and lease expiry are operational metadata and are excluded from portable workspace schema 1.5.0. Runs and events are filtered by the resolved workspace on HTTP reads; additional human principals remain behind the application's fail-closed non-owner gate. If invocation is interrupted by cancellation or process shutdown before terminal commit, its run remains `running` until its lease expires and scoped recovery records it as `failed` with `error_code=interrupted`. Side effects performed inside the lease transaction roll back with the interruption; the runtime does not claim completion. A Linux subprocess regression also terminates a worker process abruptly, waits for its lease to expire, and verifies restart-time recovery records exactly one failed event. Separate process-level regressions race lease renewal and terminal completion against expiry recovery across five independent local SQLite databases each; their shared test helper joins workers normally, then escalates to terminate/kill on timeout and skips processes that were never started. Unit tests cover each cleanup path. Multi-worker support is limited to same-host processes sharing one local SQLite database on a filesystem with reliable locking. Multi-host deployments, network filesystems, and mixed-version rolling upgrades are unsupported. Stop all application processes before upgrading to the lease-aware version. Independent security review is not a project release gate. The worker token rotates if a preloaded app is forked after store construction. Leases use the shared host's UTC wall clock without skew compensation: forward clock steps may expire leases early and backward steps may delay recovery. Keep time synchronization healthy; after a detected clock step, stop all workers and inspect active runs before restarting.


## Owner-gated plan proposals (first increment)

A plan proposal contains one to ten explicit tool steps for a registered agent profile. Each step is checked against that profile's tool allowlist and the existing 20,000-byte argument bound. The plan and its ordered steps are stored with a SHA-256 digest; audit events record proposal, approval, and cancellation decisions without copying raw arguments into event metadata.

New plans begin in `awaiting_approval`. Only the owner principal may create, inspect, approve, or cancel plans; the existing non-owner `/v1/*` fail-closed boundary remains in force. Approval and cancellation are mutually exclusive terminal decisions from the pending state and are serialized in a SQLite `BEGIN IMMEDIATE` transaction. Audit events are append-only and reads are workspace-scoped.

**Approval does not execute a plan.** This increment adds a durable human checkpoint and cancellation of a not-yet-executed proposal only. There is no plan scheduler, autonomous loop, step executor, resume/retry behavior, or side-effect execution through plan endpoints. Existing one-tool invocation remains a separate explicit operation. The next execution increment must introduce per-step execution control, cancellation semantics, lease fencing, and a human checkpoint before any side-effecting step; it must not infer approval from plan creation.


## Lease-fenced execution control foundation (non-executing)

The next stacked increment adds an internal `AgentPlanExecutionStore` for approved plans. It verifies the approved plan's stored SHA-256 digest and revalidates the current agent tool grants and approval policy before materializing ordered step-control records. A plan may have only one execution record, preventing accidental duplicate runs. The store enforces sequential claims, binds each lease to both a worker identity and an unguessable lease token, supports renewal only by that same worker while the lease is live, and accepts completion only while that exact lease is live. Expired leases fail the execution closed; they are not automatically retried. Lease transitions and terminal decisions are serialized with SQLite `BEGIN IMMEDIATE`.

A step marked `requires_separate_approval` starts in `awaiting_confirmation`. The owner must explicitly confirm that checkpoint before the step can be claimed. Earlier steps must be completed before a later step can be confirmed or leased. Owner cancellation marks all unfinished steps cancelled and revokes their stored lease tokens. Execution events are append-only and all reads and mutations require the owner principal and matching workspace.

**This is control-plane state only.** The store is not exposed through HTTP routes and does not invoke tools, start workers, run a scheduler, or perform side effects. A successful `complete_step` call records an executor's reported completion; it does not itself prove or perform the tool operation. Cancellation revokes the lease in the database but cannot stop an external process; any future executor must cooperatively check cancellation and lease ownership around side effects. No plan execution should be considered operational until that executor integration, API authorization, crash recovery, and process-level tests are implemented.
