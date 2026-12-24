# FTS5 candidate parity against the real DocumentStore

## Question

Does an ephemeral FTS5 trigram candidate index preserve the exact observable
result contract of the current `DocumentStore.search()` implementation when
compared against the real class, including workspace and authorship filtering?

This addresses the next evidence gate from the Agent 5 research portfolio:
candidate completeness and ACL parity, rather than another synthetic timing
comparison.

## Method

Run from the repository root:

```bash
python benchmarks/probe_document_search_fts5_parity.py
```

The probe:

1. creates a temporary SQLite database and initializes the actual
   `DocumentStore` class from the checked-out source;
2. installs a minimal `resource_authorship` registry before store creation;
3. inserts real DocumentStore documents/chunks spanning ASCII, Ukrainian,
   Unicode casefolding, hyphenated and underscored terms, punctuation, FTS
   operators, combining marks, emoji, substring collisions, and over-12-term
   queries;
4. adds workspace-visible, private, cross-workspace, and missing-chunk-
   authorship fixtures;
5. builds an ephemeral FTS5 trigram shadow index over casefolded chunk text;
6. runs the production `DocumentStore.search()` and the FTS candidate path for
   the same queries and limits (1, 5, 20, 50);
7. compares the complete ordered result payloads, not only counts.

The FTS path retains the production workspace predicates and both authorship
EXISTS checks before returning candidates. It delegates registry availability
to `DocumentStore._has_authorship_registry()` rather than checking only whether
the table exists, preserving the migrated-database and non-owner fail-closed
guard. A dedicated missing-registry case requires both the production search
and FTS candidate path to raise `PermissionError`. It then applies the exact
Python casefold + all-term substring predicate. Terms shorter than three code
points fall back to the actual production search implementation. Empty-token
queries must raise the same `ValueError`.

## Evidence interpretation

A successful run establishes parity only for the enumerated fixtures and the
current checked-out source revision. It is not a corpus-level precision/recall
evaluation, proof of general Unicode completeness, production latency, or
evidence that FTS5 should be adopted. Any mismatch is a correctness blocker,
even if the earlier synthetic benchmark showed lower candidate counts.

## Adoption gates not covered

- representative multilingual corpus and query relevance labels;
- persistent index creation, backfill, update/delete synchronization, and
  transaction atomicity;
- behavior when the index is absent, stale, partially rebuilt, or corrupted;
- disk-backed index size, write amplification, concurrent readers/writers,
  migration/recovery, and operational rebuild cost;
- exact-head CI, independent review, and owner approval before any runtime
  adoption.

## Follow-up: missing-authorship fail-closed parity

Static source comparison found that the first probe revision checked only for
the presence of `resource_authorship`. That was weaker than the production
`DocumentStore._has_authorship_registry()` contract: a migrated database with a
missing registry, or a non-owner principal on a legacy database, must be denied
rather than treated as an unrestricted legacy fallback. The probe now calls
the production helper and includes a deterministic missing-registry denial
case for both paths. This is an authored regression, not an executed result;
the checked-in probe, Ruff, repository tests, and exact-head CI still need to run.

## Scope

Research-only. The probe imports the actual `DocumentStore` and builds only
temporary database state. No production code, schema, API, tests, dependencies,
auth/ACL policy, CI workflow, or runtime search behavior is changed.


## Follow-up: public search contract validation

The candidate helper now preserves two observable `DocumentStore.search()` edge contracts that were outside the original 17-query × 4-limit matrix:

- `workspace_id=None` returns an empty result before query and limit validation;
- for a concrete workspace, limits outside 1..50 raise `ValueError` rather than silently returning an unbounded candidate list.

The checked-in probe asserts both paths against the actual `DocumentStore`. These are authored assertions only; the updated integration probe has not yet been executed in the connector-only environment.


## Follow-up: exact-head Ruff closure

The first CI run for the updated parity probe identified two Ruff B023 findings: validation lambdas captured the loop variable `invalid_limit` late. Both lambdas now bind the current value through a default argument, so each negative-limit assertion executes with its intended case (0 or 51). This is a narrow benchmark-only lint correction. The new HEAD still requires exact-head CI and execution of the parity probe; no PASS is implied by this source correction.


## Follow-up: make the checked-in probe executable in CI

Added `tests/test_document_search_fts5_parity.py`, a pytest adapter that
executes the checked-in CLI probe via `runpy`, captures its JSON report, and
asserts all 68 query/limit comparisons completed with parity. This closes the
previous validation gap where the repository CI ran Ruff and pytest but never
invoked the standalone research probe.

The adapter does not change production search behavior, schema, or runtime
configuration. An exact-head CI SUCCESS after this addition is required before
the enumerated fixture parity can be reported as executed; it still does not
establish corpus-wide recall or justify production FTS5 adoption.
