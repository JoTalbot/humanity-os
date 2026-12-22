# Reasoning read-session: production migration boundary map

**Status:** implementation-planning research; no runtime changes.
**Owner:** Agent 5.
**Branch:** `agent-5/research-reasoning-read-phase-boundary`.
**Base:** `main` at `577d0e358bd53a44614527b04e8f2491524a418f`.

## Executive finding

The current code has a clear injection seam, but a correct migration is not just adding an optional `connection` argument to `ClaimGraphStore`. The read snapshot must be propagated through every transitive read dependency, while the resulting writes must remain outside the read transaction.

The most important lifecycle constraint is in `ReasoningEngine`: `run()` currently builds a result and then persists it; `compare()` validates roots, invokes `run()` once per root, and then derives comparison summaries. A comparison-wide snapshot therefore needs a read-only internal build phase separated from persistence. Reusing public `run()` unchanged from `compare()` would mix read and write lifecycles and make the session boundary difficult to prove.

## Current connection ownership map

Inspection of the current `main` implementation found these independently opened connections on the reasoning read path:

| Component | Current behavior | Migration requirement |
|---|---|---|
| `ClaimGraphStore.get_claim()` | Opens `self._connect()`; reads claim, knowledge visibility and authorship | Accept an optional caller-owned read session/connection; preserve all workspace and private-author predicates |
| `ClaimGraphStore.list_relations()` | Opens its own connection; joins both endpoint claims for principal visibility | Same; retain symmetric-vs-directed semantics and deterministic ordering |
| `KnowledgeStore.get()` | Store owns its connection path; returns knowledge/source/evidence payload | Add a read-only session path without changing writer methods |
| `ClaimAssessmentStore.latest_for_claims()` | Opens its own connection and uses `ROW_NUMBER()` ordered by assessed_at/id | Add session-aware read path; preserve tie-break ordering and workspace predicate |
| `EvidenceAssessmentStore.latest_for_knowledge()` | Opens its own connection and ranks source/evidence pairs | Add session-aware read path; preserve partition key, limit and latest-row semantics |
| `EvidenceIndependenceEngine` | Traverses knowledge/source lineage through KnowledgeStore | Must receive the same read context transitively; otherwise the run still mixes snapshots |
| `ReasoningEngine` | Root, traversal, evidence, assessments and lineage are read in separate calls | Own one session at operation boundary and pass it through all above components |

The schema/authorship checks are themselves reads and must use the same connection. A session-aware implementation must not leave metadata probes on a hidden store-owned connection.

## Recommended internal decomposition

Introduce a small operation-scoped read context, then split reasoning into read/build and write/persist phases:

1. **Session owner:** create a read-only connection for the same database file, enable and verify `PRAGMA query_only = ON`, explicitly begin a read transaction, establish the snapshot with an initial read, and guarantee rollback/close in a context manager.
2. **Read phase:** an internal `_build_run(..., read_session)` performs root lookup, bounded graph traversal, knowledge/evidence reads, claim/evidence assessment reads, and independence analysis. It returns a fully built `ReasoningRun` value but does not persist it.
3. **Single-run wrapper:** `run()` owns one session, calls `_build_run`, exits the session, and only then persists the completed run and authorship row using the existing write path.
4. **Comparison wrapper:** `compare()` owns one session around *all* root validations and all calls to `_build_run`; it derives comparison summaries from those in-memory runs before closing the read phase. Only after the read session exits may it persist any run records (if preserving current per-run persistence is required).
5. **No hidden fallback:** once a session is supplied, a store must never silently call its own `_connect()` for that read. Existing self-managed behavior may remain when no session is supplied, for backward compatibility.

This decomposition keeps the SQLite snapshot lifetime bounded to database reads and avoids holding the oldest WAL reader while serializing/persisting outputs or doing unrelated work.

## Compatibility and safety invariants

- Session connection is caller-owned. A store must not commit, roll back, close, or change connection pragmas on it.
- Keep all existing writer methods on their existing write-connection path; do not pass a query-only session to `create_*`, assessment creation, or persistence.
- Preserve workspace scoping on every query and the exact private-knowledge authorship predicate. Do not treat a shared snapshot as an authorization decision.
- Preserve current row ordering, tie-breaks, limits (100 relations/claims, 500 lineage sources), traversal direction, symmetric edge handling, and truncation limitations.
- The connection is operation-local, not stored on a reusable store instance and not shared across concurrent tasks/threads.
- Provider/network calls, rendering, and persistence remain outside the read transaction.
- A failed/cancelled read phase must close the connection and persist no partial run.

## Differential test matrix for the first implementation slice

The first code PR should migrate only claims and relations and should compare the session-backed path with the current path on identical fixtures:

1. Root `get_claim`: present/missing claim; workspace match/mismatch; public/private knowledge; owner/other principal authorship.
2. `list_relations`: source endpoint, target endpoint, both endpoint directions; symmetric `contradicts`/`duplicates`; directed `depends_on`; workspace mismatch; stable `created_at DESC, id DESC` ordering; limit boundary.
3. Connection ownership: caller connection remains open after each store method; a deliberately invalid write fails under query-only; store does not commit caller transaction.
4. Snapshot interleaving: establish session snapshot, commit a relation/claim writer on another connection, verify session reads remain unchanged and a fresh session sees the commit.
5. Negative-path cleanup: injected exception during traversal closes the owned session; no reasoning result is persisted.

Only after this slice has exact ordered-payload parity should assessments, knowledge/evidence and lineage be migrated. Comparison-wide interleaving belongs after all individual read methods use the injected context.

## Open design decision

Prefer a narrow `ReadSession` protocol over exposing arbitrary `sqlite3.Connection` everywhere if it can remain a transparent, synchronous wrapper around one connection. The protocol must still provide the SQL execution surface required by existing stores and make ownership explicit. Avoid a generic repository rewrite or query batching in this change; those are independent concerns and would confound correctness evidence.

## Evidence and scope

This map is based on inspection of `src/humanity_os/claim_graph.py`, `reasoning.py`, `claim_assessments.py`, `evidence.py`, and `store.py` on `main`. Prior research PRs #658, #670 and #683 establish synthetic snapshot behavior, a real-schema/API-writer reader fixture, and comparison-wide snapshot requirements respectively. None of those prototypes wires the shared session into the production ReasoningEngine.

This is an architecture/migration map only. No runtime code, schema, API, authorization, graph limits, WAL settings, or other agent branches are changed. No benchmark or test result is claimed by this document.
