# Documents keyset pagination under concurrent mutation

**Status:** research-only. This note defines observable consistency semantics; it does not propose a production query or API change.

## Question

The Documents pagination candidate orders rows by `created_at DESC, id DESC` and advances with the last observed pair. The cursor binds workspace and principal, while the query reevaluates workspace and authorship visibility on every request. The index experiments measure query cost, but do not establish what users should expect when the collection changes between page requests.

## Model

The probe uses a deterministic SQLite fixture with a unique ID tie-breaker, workspace equality, visibility filtering, and two-row pages. It compares keyset continuation against offset pagination under controlled mutations between page one and page two.

Run:

```bash
python benchmarks/probe_document_pagination_mutation_consistency.py
pytest -q tests/test_document_pagination_mutation_consistency.py
```

## Findings

- **Insert before the cursor:** a newly inserted newest row does not shift the keyset continuation. Offset pagination can repeat a row from page one because its numeric offset now points at a different row.
- **Delete before the cursor:** keyset continuation still begins after the last observed key. Offset pagination can skip an unvisited row because the collection became shorter before its offset.
- **Backfill after the cursor:** a newly inserted row whose sort key falls below the cursor can appear on a later page. Therefore keyset pagination is not a snapshot.
- **Visibility revocation:** the next page excludes a row whose visibility was revoked after page one. Re-evaluating authorization is the safe behavior, but it means a multi-page traversal is not a frozen result set.
- **Timestamp ties:** the ID tie-breaker gives a deterministic total order for equal timestamps, preventing ambiguity at page boundaries.

These are deterministic logical outcomes, not measured latency or a concurrent stress benchmark.

## Contract recommendation

Describe this API as **live keyset pagination**, not snapshot pagination:

1. A cursor means “continue strictly after this last observed `(created_at, id)` key in the current authorized view.”
2. It does not freeze membership or visibility across requests.
3. New rows sorting before the cursor will not appear in the current traversal; backfilled rows sorting after it may appear.
4. Deleted or newly private rows disappear from subsequent pages.
5. The client should reset to page one after its own create/delete/upload/refresh/workspace actions, as the pending UI feature already intends.
6. If product requirements later demand a consistent export or audit snapshot, implement a separate explicit snapshot mechanism with bounded lifetime and storage cost. Do not hold a SQLite read transaction open across browser requests.

## Security and scope

Authorization predicates must remain in every page query. A cursor is a continuation marker, not an authorization grant or snapshot token. Workspace/principal binding prevents accidental cross-scope reuse but does not make the cursor a signed capability. Any later cursor-hardening work must not be described as a substitute for server-side access checks.

## Limitations

- The probe is a single-connection, in-memory deterministic schedule, not a multi-process race or production endpoint test.
- It does not measure HTTP serialization, browser request ordering, cursor tampering, index cost, disk I/O, WAL behavior, or ACL transaction linearization.
- It does not assert that the pending Agent 6 branch has merged or that this behavior is currently shipped.
- The exact query in the feature branch uses the same workspace/order/cursor semantics; this fixture intentionally isolates collection mutation behavior.
- No production source, schema, API, UI, or runtime behavior is changed.

## Decision

The current keyset design is suitable for a live, mutable library view if the non-snapshot semantics are explicit. It is not suitable as a guarantee of point-in-time completeness for exports, audits, or multi-page evidence capture.
