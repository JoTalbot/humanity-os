# Memory keyset pagination under concurrent mutation

Date: 2026-12-28

## Research question

Does the Memory library's keyset cursor provide a stable traversal when records
are updated between HTTP page requests?

## Code-path observation

`MemoryStore.list_memories_page` orders rows by
`updated_at DESC, id DESC`. The cursor stores the last returned
`(updated_at, id)` pair, and subsequent pages apply a strict less-than
predicate to that pair. This is a correct keyset boundary for a static ordered
set. It is not a snapshot identifier: `updated_at` is mutable between requests.

## Deterministic reproduction

`tests/test_memory_pagination_mutation_probe.py` uses a disposable SQLite
database and the real `MemoryStore` methods. It seeds three active memories
with deterministic timestamps, fetches page one, mutates one row between page
requests, and then follows the returned cursor.

Two schedules are covered:

1. **Unseen row moves ahead.** The middle row's `updated_at` advances beyond
   the first-page boundary. The next-page predicate excludes it, so a row that
   existed before traversal is omitted from that traversal.
2. **Seen row moves behind.** The first-page row's `updated_at` moves behind
   the boundary. A later page can return that same row again, producing a
   duplicate across pages.

These are inter-request mutation schedules, not thread-race or SQLite
isolation failures. Each page query is individually valid and applies the
existing workspace and authorship predicates. The issue is traversal
consistency, not authorization or cross-workspace disclosure.

## Interpretation

Keyset pagination alone does not promise snapshot consistency across separate
requests when its ordering key is mutable. Cursor authentication, workspace
binding, principal binding, and filter binding do not change this property.

The current API should not describe a multi-request walk as a point-in-time
snapshot. The product must choose and document one of these semantics:

- **Live traversal:** retain `updated_at` ordering and explicitly accept that
  concurrent updates can move rows across page boundaries. Clients may need
  refresh/restart behavior.
- **Stable traversal order:** paginate by an immutable creation sequence/time
  plus a unique tie-breaker. This avoids update-driven movement, but does not
  freeze membership when rows are inserted, deleted, or change filter status.
- **Snapshot traversal:** introduce a durable snapshot/revision boundary and
  evaluate every page against it. A timestamp high-water mark alone is
  insufficient if existing rows can mutate or change filter membership.
  Snapshot retention, invalidation, and storage cost must be designed.

## Recommendation

Keep the current behavior explicit as live keyset traversal unless product
requirements demand point-in-time pagination. Before changing the sort key,
measure whether users expect recently updated memories to rise to the top.
If snapshot semantics are required, use a versioned snapshot/revision model;
do not imply that a signed or expiring cursor by itself freezes the result set.

## Limits

- The probe uses one local SQLite database and sequentially inserts mutations
  between page requests; it does not measure throughput or lock contention.
- It covers the mutable `updated_at` ordering used by the Memory library, not
  every paginated collection.
- It does not change production code, schema, cursor format, API behavior, or
  authorization predicates.

Decision: close

Close this research item with the live-traversal semantics documented above.
Defer snapshot implementation until a product requirement and retention policy
are approved.
