# Constrained Local Agent Runtime 0.1

## Design

The initial Agent Runtime is a capability registry and one-tool invocation boundary. An owner explicitly submits each invocation through an authenticated API request. There is no background scheduler, autonomous loop, model-driven tool planner, or automatic chain of tool calls.

Built-in profiles:

- `researcher`: `knowledge.search`, `documents.search`, `documents.context`.
- `curator`: `documents.search`, `documents.context`, `memory.propose`.

The tool catalog classifies each capability by risk and side effects. Unknown agents, unknown tools, and tools not granted to a profile are denied.

## Tool boundary

| Tool | Capability | Effect |
|---|---|---|
| `knowledge.search` | Read local owner knowledge | Read-only, bounded summaries |
| `documents.search` | Search local text/Markdown chunks | Read-only, bounded source excerpts |
| `documents.context` | Prepare source-cited context | Read-only, local-only |
| `memory.propose` | Create a memory proposal | Writes only `pending_review`; owner approval remains separate |

No shell, arbitrary Python, filesystem browsing/writes, network fetch, credential access, provider activation, external integration, memory approval, or permission escalation tool exists.

## Input/output and audit

Tool arguments are capped at 20,000 UTF-8 bytes. Search limits, context limits, and memory fields have additional per-tool bounds. Results are capped at 20,000 serialized bytes. Knowledge search returns bounded excerpts.

The runtime persists only agent ID, tool name, run status/timestamps, SHA-256 digests of input/result, and an error class code. It does not persist raw arguments or tool results. Append-only events record invocation start and completion/failure with a strict metadata allowlist. Each process has a random worker ID; each active run stores that worker ID and a UTC lease expiry. The default lease is 60 seconds and the invocation renews it every 20 seconds while the tool is executing. Lease durations must be finite positive numbers; zero, negative, NaN, infinity and boolean values are rejected at store construction. A worker can renew or finish only while it still owns an unexpired lease. Expired runs are recovered transactionally under SQLite `BEGIN IMMEDIATE` during runtime initialization, before a new invocation starts, and when run history is listed. Only one concurrent worker can record the interrupted transition. Legacy running rows without lease metadata are treated as orphaned and recovered during runtime initialization. First-start schema creation and legacy lease-column migration run under a SQLite `BEGIN IMMEDIATE` write lock so concurrent same-host workers cannot race duplicate `ALTER TABLE` operations.

Agent runs and events are included in workspace export schema 1.5.0. Their live workspace columns are scoped in the active database, while worker IDs and lease expiry remain operational fields excluded from portable JSON. Import validates run/event linkage and rejects event details outside the metadata allowlist. Legacy workspace schemas 1.0.0–1.2.0 remain importable with empty agent audit tables.

## API

- `GET /v1/agents`
- `GET /v1/agents/tools?agent_id=researcher`
- `POST /v1/agents/{agent_id}/invoke` with `tool_name` and an `arguments` object
- `GET /v1/agents/runs`
- `GET /v1/agents/events?run_id=...`

Every endpoint uses the existing authentication boundary. The UI exposes a manual one-tool runner. The curator can submit a pending memory proposal but cannot approve it. Proposal creation and run completion execute inside one SQLite `BEGIN IMMEDIATE` transaction that first verifies and renews the invoking worker's live lease. The proposal, its `proposal_created` audit event, the completed run state, and its terminal event commit atomically; an expired or reassigned lease cannot create the proposal. The audit actor is the initiating agent ID (for example, `curator`); direct owner API proposals remain attributed to `owner`.

## Limits

This is not yet an autonomous AI agent platform. It does not generate plans, call a model, execute multi-step workflows, run tools in an OS sandbox, or handle external side effects. Tool allowlists reduce capability but do not replace OS-level process isolation, host hardening, or deployment controls.

## Operator recovery procedure

This procedure covers an interrupted invocation or an expired worker lease. It does not authorize an operator to mark a run complete manually or to replay a tool call automatically.

1. **Stop admission of new work.** Stop the local HUMANITY OS service using the same service manager or terminal session that started it. Do not start a second copy against the same database as a workaround.
2. **Preserve evidence.** Before any recovery attempt, take a consistent SQLite backup using the documented `humanity-os --backup-to PATH` operation. Keep the original database and backup unchanged while investigating.
3. **Check the supported topology.** Recovery is supported only for same-host processes sharing one local SQLite database on a filesystem with reliable SQLite locking. Do not attempt this procedure on a network filesystem or across hosts.
4. **Restart one service instance.** Runtime initialization recovers expired and legacy lease-less running rows transactionally. It records one interrupted terminal transition; it does not resume the interrupted tool or repeat its side effects.
5. **Verify state through the authenticated API.** Use `GET /v1/agents/runs` and, for affected run IDs, `GET /v1/agents/events?run_id=...`. Confirm the affected run is no longer `running` and that its terminal event is an interruption/recovery event. Do not expose raw database contents or event metadata publicly.
6. **If recovery does not complete, fail closed.** Stop the service, retain the database and backup, capture the service error and run/event IDs, and investigate the SQLite lock, schema, and host-clock condition. Do not delete lease columns, edit worker IDs, extend expiry values, or directly rewrite run/event rows to force progress.
7. **Resume deliberately.** After the database and service are healthy, an owner may submit a new invocation as a distinct run. Review the previous run's status first; the runtime intentionally does not automatically retry a tool whose completion is uncertain.

A heartbeat/SQLite failure, process kill, or database-busy error can leave a run for recovery on the next initialization or run-history read. A former worker cannot renew or finish after its lease expires or ownership is reassigned. If the host clock moved substantially forward or backward, stop all workers and inspect active runs before restarting: leases use UTC wall-clock time without skew compensation. Keep host time synchronization healthy.

## Operational hardening note

Event listing is bounded to 100 records per request, and run completion is accepted only once while the run is in the `running` state. Worker IDs and lease expiry are operational metadata and are excluded from portable workspace schema 1.5.0. Runs and events are filtered by the resolved workspace on HTTP reads; additional human principals remain behind the application's fail-closed non-owner gate. Multi-worker support is limited to same-host processes sharing one local SQLite database on a filesystem with reliable locking. Multi-host deployments, network filesystems, and mixed-version rolling upgrades are unsupported. Stop all application processes before upgrading to the lease-aware version. Independent security review is not a project release gate. The worker token rotates if a preloaded app is forked after store construction. Leases use the shared host's UTC wall clock without skew compensation: forward clock steps may expire leases early and backward steps may delay recovery. Keep time synchronization healthy; after a detected clock step, stop all workers and inspect active runs before restarting.
