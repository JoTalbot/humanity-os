# Research: durable identity for reasoning comparisons

**Date:** 2026-12-22  
**Owner:** Agent 5 (research)  
**Status:** architecture finding and design proposal; no production change

## Executive summary

The comparison endpoint returns a `ReasoningComparison` response assembled from multiple immutable `ReasoningRun` records. The current model has no comparison identifier or durable parent record that binds those component runs to one logical request. The endpoint returns the aggregate directly; the persisted objects are the component runs.

This is distinct from partial-write atomicity. Even when every component run succeeds, a later reader of the run ledger cannot reliably reconstruct which runs were produced together as one comparison, the caller's original ordered root list, or the comparison-level result. A failed request that leaves one or more runs behind has the same ambiguity, but atomic batch persistence alone would not solve the missing parent identity.

## Source-level observations

- `ReasoningComparisonQuery.root_claim_ids` accepts 2–10 unique roots and preserves the request's ordered input.
- `ReasoningEngine.compare()` calls `run()` for each root, then builds shared/unique claim and source sets, evidence profiles, and coverage gaps in memory.
- `ReasoningRun` contains its own run ID and root claim ID, but no comparison ID.
- `reasoning_runs` persists individual run payloads; the comparison route returns the aggregate response and does not write a comparison-level record.
- Resource authorship is recorded for each reasoning run. That establishes the actor/workspace provenance of each run, not the logical grouping of runs into a comparison.

These observations come from the current `src/humanity_os/reasoning.py` and `src/humanity_os/app.py` implementation on main at the time of this research round.

## Why this matters

1. **Audit reconstruction:** component runs cannot be grouped with certainty after the response is lost.
2. **Retry semantics:** a retry creates new immutable run IDs, but there is no durable request/batch identity to distinguish retry attempts from unrelated runs.
3. **Partial failures:** a subset of runs may remain committed after a later failure; the ledger has no parent record that can mark the comparison as failed or incomplete.
4. **Retention/export:** run-level export can preserve each component while losing the fact that they were one comparison and the ordering of roots.
5. **Snapshot provenance:** even a durable group ID would not prove that all component traversals observed the same graph snapshot. Snapshot identity is a separate invariant.

## Design sketch (not an implementation instruction)

If product semantics require durable comparison history, evaluate a separate append-only `reasoning_comparisons` parent record with:

- opaque comparison ID;
- workspace and initiating actor identity, governed by the same authorship policy as component runs;
- canonical request parameters and ordered root claim IDs;
- ordered component run IDs;
- explicit terminal state such as `completed` or `failed`, plus a bounded failure classification;
- creation/completion timestamps and optional retry/parent linkage.

The parent and all component run/authorship rows should be committed atomically after all component runs have been built. If failures must be durably recorded, define a separate transaction/state machine carefully: a failed attempt record must not accidentally make uncommitted component runs appear complete. Avoid storing raw exception text, credentials, or sensitive request content unnecessarily.

## Acceptance gates before adoption

- Successful comparison: one parent record references exactly the ordered component runs returned by the API.
- Injected build failure before persistence: no component run or success parent is committed.
- Injected insert/authorship failure: all component rows and the parent roll back together.
- Retry: each attempt has a distinct attempt identity while an optional stable idempotency key is scoped safely to actor/workspace.
- Export/import: preserve parent-child links and validate every referenced run exists in the same workspace.
- Authorization: parent lookup, child enumeration, and export preserve workspace/principal visibility predicates; no cross-workspace identifiers are disclosed.
- Snapshot consistency: test separately under a concurrent writer; a grouping record is not a substitute for a read transaction or snapshot token.
- Backward compatibility: existing standalone reasoning runs remain readable and do not require a fabricated comparison parent.

## Evidence boundary

This is a source-level architecture finding, not a runtime reproduction, performance benchmark, schema migration, or production defect severity assessment. No repository tests, Ruff, or CI were run for this note. It does not claim that users currently rely on durable comparison history. The proposal should be validated against product requirements before schema work begins.

## Relationship to atomicity research

The atomicity investigation asks whether a failed comparison can leave earlier component runs committed. This note asks whether component runs have durable group identity even when a comparison succeeds. The two controls are complementary:

- atomicity prevents a partially committed successful batch;
- a comparison parent/manifest makes a complete batch reconstructable and auditable;
- a shared read snapshot ensures all component runs describe one consistent view of the graph.

None implies either of the others.
