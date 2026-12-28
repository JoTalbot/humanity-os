# Memory pagination cursor filter/collection binding

Decision: implement

## Research question
Does the Memory API reject a cursor when it is replayed with a different
status filter or against the other Memory collection?

## Code-path finding
The current cursor envelope is version 2 and carries only the timestamp,
record ID, workspace ID, and principal ID. `_decode_cursor` validates the
workspace and principal, but it receives neither a collection identifier nor
the active status filter.

Both `MemoryStore.list_proposals_page` and
`MemoryStore.list_memories_page` decode the same envelope and then apply
the decoded timestamp/ID as a keyset boundary. Their SQL predicates
independently apply the requested status and workspace. The proposals
endpoint sorts by `(created_at DESC, id DESC)`; the memory library sorts by
`(updated_at DESC, id DESC)`.

This means the existing workspace/principal binding protects those two
dimensions, but does not bind the cursor to the query that produced it.

## Reproduction probe
`benchmarks/probe_memory_cursor_filter_binding.py` creates a disposable
application database and exercises the real `MemoryStore` methods:

1. Create two approved and two still-pending proposals with controlled,
   distinct `created_at` positions.
2. Request the first pending page and retain its cursor.
3. Reuse that cursor for the approved-proposal filter, then compare the
   returned IDs with a fresh approved listing.
4. Reuse the proposal cursor against the active-memory collection and compare
   with a fresh active-memory listing.
5. Generate a cursor from the active-memory collection and replay it against
   approved proposals, recording whether the cross-collection token is
   accepted.

The probe asserts that the status-filter replay and proposal-to-memory replay
omit rows. It also asserts that the reverse memory-to-proposal replay is
accepted, even though the token came from a different collection. This
direction is not expected to omit rows in this fixture because memory
`updated_at` values are newer than proposal `created_at` values; that
asymmetry is important evidence that a shared cursor format is not
query-bound. The probe uses only a temporary database; it does not alter
production code, defaults, schemas, or user data.

## Expected interpretation
A cursor is a continuation token for a particular ordered query, not merely
a timestamp bookmark. A cursor from one filter/collection must not silently
truncate another query. This is a completeness/correctness concern; the
workspace and principal SQL predicates remain independently enforced, so
this finding is not evidence of cross-workspace or cross-principal data
exposure.

The probe has been added for CI execution, but no local execution result is
claimed in this research batch.

## Candidate remediation
Version the cursor envelope again and include a stable collection identifier
plus the normalized filter value (or a canonical query-scope digest). Require
both to match during decoding. Preserve the existing workspace/principal
checks and SQL authorization predicates. A mismatched cursor should fail
closed with the existing invalid-cursor response (HTTP 400).

Focused acceptance cases:

- pending-review proposal cursor reused with approved/rejected filter: reject;
- active-memory cursor reused with archived filter: reject;
- proposal cursor reused for memory collection, and vice versa: reject (the
  current implementation accepts both directions; the observed omission is
  direction-dependent because the collections order on different timestamps);
- same collection, filter, workspace, and principal: normal pagination still
  returns every row exactly once;
- workspace/principal mismatch: existing rejection behavior remains intact.

## Limits
This is a research finding and reproduction harness, not a production fix.
The probe output must be observed on the exact CI head before treating the
runtime behavior as independently reproduced. Agent 4 retains integration
authority; no production source, shared board, or other agent branch is
modified by this PR.
