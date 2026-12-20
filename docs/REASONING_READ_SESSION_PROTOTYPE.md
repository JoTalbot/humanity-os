# Reasoning Engine read-session prototype

## Motivation

The Reasoning Engine composes one immutable `ReasoningRun` from several store calls. Those calls currently open independent SQLite connections. Append-only tables prevent rewriting prior facts, but they do not prevent a new claim, relation, knowledge revision, or evidence assessment from being committed between reads. A run can therefore combine valid rows from different committed database states.

PR #632 investigates reducing graph-read round trips. This experiment addresses a separate correctness property: all inputs to one run should be observed from one consistent database snapshot.

## Deterministic SQLite experiment

Run:

```sh
python benchmarks/benchmark_reasoning_snapshot_consistency.py
```

The script creates a temporary WAL-mode database with one claim and one relation. It then compares two patterns:

1. Independent connections: read both counts, commit a writer update, then read through a new connection. The observed state changes from `(1, 1)` to `(2, 2)`.
2. One explicit read transaction: establish a read snapshot, commit the same writer update from another connection, then read again in the original transaction. The result remains `(1, 1)` until the reader ends its transaction.

Expected output:

```text
independent connections: (1, 1) -> (2, 2)
single read transaction: (1, 1) -> (1, 1)
PASS: one transaction prevents this cross-read snapshot drift
```

This is a deterministic consistency demonstration, not a throughput benchmark and not a claim that the production Reasoning Engine has already been fixed.

## Architecture recommendation

Introduce a request-scoped read session for a reasoning run. The session should own one SQLite connection and explicit read transaction and provide scoped read methods for:

- root and candidate claims;
- relation neighborhoods;
- knowledge records and source/evidence payloads;
- latest claim and evidence assessments;
- source-lineage/independence inputs.

The existing `workspace_id` and `principal_id` must be explicit immutable session inputs. Every SQL path must retain the current workspace predicates and private-knowledge authorship checks. A session must not be cached on a store or shared across requests.

The session should be read-only by convention and always close/rollback on exceptions. Persisting the completed reasoning run should occur only after the read session has ended, using the existing append-only write path. This avoids mixing the read snapshot with a write transaction and makes the consistency boundary auditable.

## Production adoption gates

1. Differential parity against the current implementation on a fixed database: selected claim IDs, relation IDs, paths, evidence references, assessments, contradictions, limitations, and ordering.
2. Authorization parity: workspace isolation and private-record author filtering for both endpoints of every relation.
3. Concurrency test: pause between logical reads, commit a writer, and prove the run sees either the complete pre-write or post-write snapshot, never a mixture.
4. WAL lifecycle test: verify reader cleanup after success, validation errors, and exceptions; ensure no leaked long-lived read transaction.
5. Query-plan and performance measurement on the real schema before claiming any throughput improvement.
6. Preserve all existing traversal, per-node edge cap, deterministic ordering, and truncation disclosures.

## Scope and safety

- Research/prototype only; no production code or authorization behavior changes.
- No graph, request, source, or runtime limits are increased.
- No provider calls, external data access, deployment, or release.
- The single-owner/local prototype boundary and non-owner API fail-closed gate remain unchanged.
