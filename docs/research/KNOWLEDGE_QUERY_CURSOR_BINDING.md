# Knowledge pagination cursor query binding

Date: 2026-12-28

## Research question

Can a valid KnowledgeStore.list cursor be replayed with a different search
query while retaining the same workspace and principal?

## Finding

Yes. The current v2 cursor payload binds the record position, workspace ID,
and principal ID. KnowledgeStore.list independently applies an optional
payload LIKE predicate, but encode_cursor / decode_cursor do not bind the
query. The cursor is therefore accepted under a different query.

The disposable SQLite regression creates three shared knowledge records in
descending timestamp order: a newest beta record, an alpha record, and an
oldest beta record. It obtains a one-row page for alpha, then reuses that
cursor for beta. The replayed page returns only the oldest beta record;
the newest matching beta record is silently skipped. A fresh beta query
returns both rows.

This is a pagination completeness/correctness defect. The experiment uses the
same workspace and principal for both requests. It is not evidence of
cross-workspace access, cross-principal disclosure, or authorization bypass.
The SQL workspace and personal-private authorship predicates remain
independently applied.

## Reproduction

- tests/test_knowledge_query_cursor_binding_probe.py
- Uses the real AuthStore and KnowledgeStore methods against a temporary
  SQLite database.
- Uses explicit timestamps to make the ordering and omission deterministic.
- Asserts that the cross-query cursor replay is accepted and omits the newest
  matching row.

## Prototype

research_prototypes/knowledge_query_cursor_scope.py computes a canonical
SHA-256 digest over the effective collection and exact query string. It
preserves current query semantics (None and empty string mean no filter; other
strings are passed verbatim to SQLite LIKE).

This digest is a query-context binding, not a cryptographic authenticator.
An attacker who can edit a cursor can recompute an unkeyed digest. It must not
replace request authentication, workspace/principal binding, SQL predicates,
or resource authorship checks. If the production cursor later needs tamper
resistance, use an authenticated envelope (for example, a keyed MAC) over the
complete canonical payload, with key rotation and strict payload validation.

## Adoption requirements

1. Add the effective query scope to a new cursor version; do not silently
   reinterpret existing v2 cursors.
2. Reject a cursor when collection or query scope differs from the request.
3. Preserve the existing workspace/principal checks and SQL predicates.
4. Add positive continuation tests for the same query and negative replay
   tests for a different query, empty/no-filter equivalence, and special
   characters (% , _ , !) without changing LIKE escaping behavior.
5. Decide whether old v2 cursors should be accepted only for unfiltered
   requests or rejected uniformly during a bounded compatibility window.
6. Verify API behavior and cursor-length limits before release.

## Limits

- One disposable local SQLite database and one owner workspace/principal.
- The probe isolates query binding; it does not exercise HTTP routing,
  concurrent writes, multi-process behavior, or production data volumes.
- The test demonstrates a deterministic omitted-row case, not every possible
  filter ordering.
- No production source, schema, API, dependency, or runtime behavior changes.

## Decision

Decision: implement

Implement query-context binding in a separately reviewed production change.
Keep this research patch isolated until compatibility policy, authenticated
cursor format, and API regression coverage are agreed.
