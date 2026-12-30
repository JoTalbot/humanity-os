# Agent Runtime migration marker storage-class evidence — 2026-12-30

## Integrated change

PR [#3215](https://github.com/JoTalbot/humanity-os/pull/3215) merged as commit
`5e6d4888fc9e80490c83e96d899851e55205c7c8`.

`AgentRuntimeStore._require_event_authorship_registry()` now reads SQLite's
`typeof(version)` for every schema-migration row and rejects any row whose
storage class is not `integer`. It no longer coerces migration versions with
`int()`. This prevents a damaged REAL value (for example, `5.5`) or numeric
BLOB (for example, `b"5"`) from impersonating the v5 authorship migration.

## Regression and CI evidence

The merged regression rebuilds a damaged migration ledger and inserts both
fractional REAL and numeric BLOB values. For each damaged storage class, it
requires `PermissionError` from both `list_runs()` and `list_events()` for
the owner and an unknown principal.

- Exact-head pull-request CI run `52699894657`: COMPLETED / SUCCESS.
- Exact merge-commit push CI run `52700513451`: COMPLETED / SUCCESS on
  `5e6d4888fc9e80490c83e96d899851e55205c7c8`.

These are workflow results for the named commits, not blanket security
certification.

## Scope and remaining limits

This is a focused migration-ledger integrity guard for Agent Runtime history
reads. It does not establish the complete T4 role-by-route/resource-operation
matrix, cross-tenant non-observability, all-route revocation/suspension,
last-active-owner lifecycle, agent-authority boundaries, migration
preservation/retry, independent PR #40 review, or exact-release-candidate
acceptance.

Issue #3096 remains OPEN / P1. Keep non-owner `/v1/*` access fail-closed,
collaborator access disabled, and networking loopback-only. WCAG 2.2 AA
remains the design target; no manual conformance certification is claimed.
