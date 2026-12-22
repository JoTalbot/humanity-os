# Authentication audit attribution

Authentication audit events are append-only, workspace-scoped records. New writes
must provide an explicit `workspace_id` and an explicit actor classification;
the writer must not silently infer either from a global owner default.

## Actor contract

- `human` and `service` events carry an `actor_id` that resolves to a principal
  whose stored kind matches the supplied actor kind and that has active membership
  in the event's workspace.
- `anonymous` events represent pre-authentication attempts such as failed or
  rate-limited login. They have no principal ID.
- `system` events have no principal ID.
- A null actor kind and null actor ID preserve events whose actor cannot be
  established, including password bootstrap before an authenticated session and
  historical rows migrated from the older schema. Attribution is never guessed.
- Subjects must remain bounded metadata (for example, a hashed IP bucket or
  event count); passwords, session tokens, CSRF values, and credential digests
  must never be recorded.

## Workspace and migration contract

Every producer supplies a workspace ID. During the transitional initialization
phase, the audit table can exist before the coordinated workspace migration adds
its workspace column. The writer still requires an explicit workspace argument,
rejects any non-owner workspace in this transitional state, and stores actor
provenance; the coordinated legacy migration assigns the local-owner workspace
to those pre-existing local-only rows. Once the workspace column exists, every
new insert persists the supplied workspace ID and the database workspace guard
validates it.

Reads require an explicit workspace ID and return no rows if the scope is absent
or the table has no workspace column. Pagination is applied only after the
workspace predicate. The read payload exposes actor kind and actor ID, never
credential or session material.

## Acceptance boundary

This change establishes explicit write inputs, typed actor attribution for
authenticated and anonymous login/session events, nullable attribution for
pre-authentication bootstrap events, and fail-closed workspace-scoped reads.
It does not enable non-owner `/v1/*` access, change loopback-only boundaries,
or complete the remaining store/resource adapter acceptance matrix.
