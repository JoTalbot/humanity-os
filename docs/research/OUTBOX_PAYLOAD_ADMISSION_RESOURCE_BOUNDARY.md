# Outbox payload admission: resource-boundary research

Status: research-only static candidate audit. This note does not describe current `main`, a deployed system, or an enabled delivery worker. No payload limit is selected as a product contract.

## Scope and source evidence

Reviewed the unmerged Agent Plan Execution candidate PR #616, branch `test/agent-concurrent-outbox-outcome-20261219`, observed HEAD `6d6af91aea630d411f0042dfd59f4f73262eca51`. The candidate source file is `src/humanity_os/agent_plan_execution.py`.

The audited `main` is `85933a99a4a6ed38e419b97cc6f9b0e5169e8fb4`. The candidate implementation is absent from that snapshot; all findings below are candidate-only and must not be reported as defects in current `main` or production.

## Finding: no explicit payload resource envelope

The candidate `enqueue_external_operation()`:

1. Accepts an arbitrary Python payload object.
2. Calls `json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)`.
3. Computes a SHA-256 digest from the complete UTF-8 encoding.
4. Inserts the complete JSON text into `agent_plan_execution_outbox.payload_json`.

There is no byte, nesting-depth, node-count, collection-width, or per-string limit in this path. The existing 20,000-byte bound on approved plan tool arguments is a separate boundary and is not enforced here.

The payload is subsequently materialized in full by both `claim_outbox_operation()` and `get_outbox_operation()` through `json.loads(row["payload_json"])`. A future dispatcher therefore pays both persistence and read-side memory costs. The enqueue path also serializes the full payload before it checks whether an idempotency key already exists, so an otherwise harmless duplicate enqueue can repeat the serialization cost.

This creates a multiplicative resource surface:
- caller-owned object graph;
- canonical JSON string;
- UTF-8 bytes used for the digest;
- SQLite page/WAL writes;
- decoded object graph when a worker claims or reads the row.

The exact peak depends on payload shape, Python allocator behavior, SQLite page/WAL configuration, and concurrency. No production RSS or throughput measurement is claimed here.

## Why a single byte cap is not the whole contract

A maximum serialized byte count is necessary but not sufficient as a complete resource policy:

- A deeply nested but small JSON value can hit recursion/decoder limits.
- A wide object/array can create large Python object overhead relative to encoded bytes.
- A single very large string may be emitted as one large encoder chunk; switching from `json.dumps()` to `JSONEncoder.iterencode()` alone does not prove a strict peak-memory bound.
- The caller may already have materialized a huge object before the enqueue API is called.
- Loading one large row into a worker can cause head-of-line memory pressure even if total queue size is modest.
- Multiple concurrent workers multiply per-payload decode and adapter buffers.

The resource contract should therefore distinguish admission size, structural complexity, storage retention, and dispatch concurrency.

## Recommended design boundary

Do not choose a numeric limit from this static audit. First identify the maximum legitimate payload required by the first owner-approved side effect, then choose explicit limits with margin and document the compatibility contract.

Recommended layered policy:

1. **Typed operation payloads.** Prefer operation-specific schemas over arbitrary JSON. Reject unknown fields and unsupported value types. Large binary/document content should be stored through an existing bounded object/blob path and referenced by immutable ID plus digest, not copied into the Outbox row.
2. **Admission envelope.** Define maximum canonical UTF-8 bytes, nesting depth, total nodes, object members/array elements, and individual string bytes. Validate structural counts before canonical serialization. The byte limit must apply to the exact canonical representation whose digest is persisted.
3. **Bounded serialization.** Avoid constructing multiple full-size copies. A streaming/capped sink can cap accumulated output, but a single huge scalar can still produce a large chunk; pair it with per-field string limits or a typed streaming input contract. Do not claim a hard memory bound from `iterencode()` alone.
4. **Duplicate-key fast path.** Where correctness permits, look up the existing workspace/idempotency key before expensive canonicalization, then verify the existing execution, step, and payload digest safely. Preserve transaction serialization and do not weaken the current same-key/different-payload rejection. If digest comparison requires canonicalizing the retry payload, the same bounded admission checks still apply.
5. **Read-side limits.** Ensure claim/get APIs return only payloads that passed admission. Consider explicit bounded payload retrieval or immutable blob references for large data. Never silently truncate a payload.
6. **Queue and retention budgets.** Define per-workspace pending-byte/count budgets, terminal-row retention, and dead-letter/unknown inspection limits before enabling a worker. Admission must fail closed when the configured budget cannot be established.
7. **Concurrency budget.** Bound in-flight dispatch count and per-worker decoded payload bytes. A per-row cap without a concurrency cap does not bound aggregate worker memory.

## Required implementation-level acceptance tests

These tests must target the real candidate store/API, not a separate synthetic model:

| Scenario | Required result |
| --- | --- |
| Payload exactly at configured canonical-byte limit | Accepted; persisted digest matches exact canonical UTF-8 bytes |
| Payload one byte over limit | Rejected before any row or enqueue event commits |
| Excessive nesting | Rejected deterministically; no partial row/event |
| Excessive node/member/array count | Rejected deterministically; no partial row/event |
| Oversized individual string | Rejected without constructing a second unbounded serialized copy |
| Duplicate idempotency key with same payload | Returns the existing operation; no duplicate row/event; resource checks still enforced |
| Duplicate idempotency key with different payload/scope | Rejected; no mutation |
| Claim/get of admitted payload | Exact payload round-trips; digest remains stable |
| Multiple concurrent claims | Aggregate in-flight payload budget remains bounded |
| Workspace queue budget exhausted | New enqueue fails closed and leaves the database unchanged |

For every rejected enqueue, compare complete execution/step/outbox/event snapshots and run SQLite integrity checks. Include payloads with non-ASCII text, escaped control characters, many short fields, one long scalar, deep nesting, and wide arrays; byte length must be measured after UTF-8 encoding, not by Python character count.

## Measurement plan (not executed)

A future full-checkout benchmark should compare at least:
- small realistic typed payloads;
- many short fields versus one large string at equal encoded size;
- nested and wide structures;
- duplicate enqueue with an existing idempotency key;
- one, four, and sixteen concurrent claim/decode workers.

Record canonical UTF-8 bytes, serialization/decode wall time, peak RSS in isolated child processes, SQLite database/WAL growth, and rejection behavior. Keep Python-process RSS separate from cgroup aggregate memory. Repeat on the supported local filesystem and report distributions, not a single best run. No numeric production limit should be inferred from synthetic microbenchmarks alone.

## Decision and safety boundary

Recommendation: add a payload resource envelope before any future Outbox worker or provider adapter is enabled. Keep the first integration narrow and typed; use references for large content. Do not treat the plan-argument limit as an implicit Outbox limit.

This is a static audit of unmerged PR #616 only. No production code, schema, tests, workflow, runtime, Issue, access setting, worker, provider, deployment, or release was changed. No local pytest/Ruff, full-checkout benchmark, provider call, or live delivery was performed. T2 remains blocked.
