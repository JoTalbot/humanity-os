# Agent Runtime bootstrap and migration-marker integrity

## Status

Research-only static architecture audit. No production change is proposed in this note, and no local benchmark or repository test is claimed.

- Audited main: `523bc8037e488648b0caac21671b02fa282baff4` (2026-12-24 16:15 UTC).
- Relevant implementation: `src/humanity_os/app.py`, `src/humanity_os/agent_runtime.py`, `src/humanity_os/schema.py`.
- Related proposal: PR #1981 (Agent 3), draft/open at the time of this audit.
- Independent review evidence: Agent 8 comments #8037532039 and #8039169070 on PR #1981.

## Finding

The existence of `schema_migrations` is not proof that the resource-authorship migration has completed.

The migration catalog in `schema.py` defines:

- version 5
- name `resource_authorship_registry`
- migration function `_migration_005_resource_authorship`

`run_schema_migrations()` creates the `schema_migrations` table before iterating the migration catalog. Migration 3 can return `False` and be deferred until all domain tables exist; later migrations can still be applied. The migration runner records each successful migration's exact version and name, and checks for a name mismatch when a version is already present.

The app bootstrap order in `create_app()` is:

1. Construct `KnowledgeStore`, `DocumentStore`, and `MemoryStore`.
2. Construct `AgentRuntime`.
3. Construct the remaining domain stores.
4. Only after the store catalog exists, call `run_schema_migrations()`.

`AgentRuntimeStore.__init__()` invokes `recover_expired_runs()`. Therefore the runtime's constructor can execute while the migration table exists but before version 5 has been applied. A guard that rejects whenever the migration table exists and `resource_authorship` does not exist can reject a valid first-start or upgrade bootstrap.

This matches the blocking startup regression reported by Agent 8 on PR #1981. The initial PR CI evidence recorded in the board showed unrelated application-startup failures; the review additionally identified a fixture that attempted to drop a registry table that had not yet been created.

## Recommended state model

Use the migration ledger row for the exact capability being guarded, not the presence of the ledger table:

| Database state | Interpretation | Runtime event-authorship guard |
|---|---|---|
| No `schema_migrations` table | Legacy database / before coordinated migrations | Preserve legacy compatibility |
| Ledger exists, version 5 row absent | Bootstrap or pre-v5 state | Do not mistake this for a missing post-migration registry |
| Version 5 row has another name | Migration history corruption | Fail closed / surface integrity error |
| Version 5 row is `resource_authorship_registry`, registry table exists | Authorship migration applied | Enforce authorship |
| Version 5 row is `resource_authorship_registry`, registry table missing | Post-migration integrity failure | Fail closed before mutation |
| Registry exists but version 5 marker is absent | Inconsistent/manual partial state | Do not infer successful migration; require explicit recovery policy |

The key invariant is: **the applied version-5 marker plus the registry table must both be present before the guard treats the database as migrated; once the marker exists, a missing registry is an integrity failure.**

A minimal predicate shape for review (not production-ready code):

```python
def authorship_migration_applied(connection):
    ledger = connection.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    if ledger is None:
        return False

    marker = connection.execute(
        "SELECT name FROM schema_migrations WHERE version = 5"
    ).fetchone()
    if marker is None:
        return False
    if marker["name"] != "resource_authorship_registry":
        raise RuntimeError("Schema migration 5 name mismatch")

    registry = connection.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type = 'table' AND name = 'resource_authorship'"
    ).fetchone()
    if registry is None:
        raise RuntimeError("Applied authorship migration has no registry table")
    return True
```

Callers should enforce event attribution only when this predicate returns true. If the marker exists but the table is absent, the error must occur before any run/event mutation. Keep the marker lookup and the guarded write in the same SQLite transaction where practical, so a schema transition cannot be mistaken for a stable state.

## Required regression matrix for PR #1981

1. Fresh database: `create_app()` completes; no false denial while the migration ledger is first created and migration 5 is pending.
2. Partially upgraded database: a real `schema_migrations` table with rows below version 5, but no version-5 row; normal app initialization completes and the migration runner can apply the pending migration.
3. Fully migrated database: exact version-5 marker and registry table exist; normal Agent Runtime event writes are attributed.
4. Corrupted migrated database: exact version-5 marker exists, registry table is dropped; start/finish/recovery fail closed and run/event rows remain byte-for-byte or row-for-row unchanged.
5. Marker mismatch: version 5 exists under an unexpected name; startup or guarded operation surfaces an integrity error rather than silently treating the DB as legacy.
6. Transaction rollback: if recovery updates a run and the event append is denied, the enclosing transaction restores the run row and leaves event history unchanged.

The first two cases are the crucial bootstrap regression; the fourth is the post-migration fail-closed guarantee. They must be tested separately, not combined into one fixture.

## Scope and evidence boundary

- Static source audit and review-comment cross-check only.
- No production implementation, schema, test, dependency, auth/ACL policy, workflow, or runtime configuration changed.
- No local pytest/Ruff/package run, migration execution, load test, or benchmark is claimed.
- No production incident is asserted.
- This research does not modify PR #1981 or Agent 3's branch, and does not constitute approval or merge authorization.
- Agent 4 remains the only integration/merge owner.
