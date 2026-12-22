# Store/resource scope acceptance matrix

Status: **audit in progress — not an enablement approval**.

This matrix records the evidence required before the transitional non-owner `/v1/*` denial can ever be reconsidered. A route-level 403 proves the HTTP boundary; it does not prove that direct store calls, background jobs, exports, or resource relationships are tenant-safe. No collaborative access is authorized by this document.

## Acceptance rules

For every adapter below, acceptance requires all of the following:

1. Reads, list/search/context, revisions/events, source retrieval, exports, and pagination are filtered by an explicit validated `workspace_id`.
2. Personal-private resources additionally require the recorded human `principal_id`; service/worker identity must not impersonate a human author.
3. Create/update/delete and state transitions reject a mismatched workspace before mutation. Negative tests must assert both the denial result and unchanged persisted state.
4. Parent/child and relationship edges cannot cross workspace boundaries, including bulk operations and imported data.
5. Owner-path positive controls, legacy-schema migration behavior, and immutable history are covered.
6. Tests exercise the adapter directly as well as the HTTP route where applicable. A route-level middleware denial alone is not adapter acceptance.

## Evidence matrix

| Adapter / resource family | Required scope surface | Evidence visible in current regression suite | T4 disposition |
|---|---|---|---|
| Knowledge and revisions (`store.py`) | list/get/search, create/update/delete, private visibility, revision history after privatization/deletion | `test_knowledge_store_scopes_reads_updates_deletes_and_private_visibility`; `test_deleted_private_revision_history_keeps_author_scope`; `test_private_knowledge_hides_all_historical_revisions_even_after_deletion`; authorship migration/create tests | Partial evidence present; review all conflict/evidence/decision edges separately |
| Documents, chunks, source blobs (`documents.py`) | list/get/search/context, source chunk lookup/verification, delete cascade, workspace-local uniqueness | `test_document_reads_search_context_and_source_verification_are_workspace_scoped`; document/chunk authorship assertions | Partial evidence present; inspect source binary and duplicate-content behavior under distinct workspaces |
| Memory proposals, items, events (`memory.py`) | proposal CRUD/review, item lifecycle, event history, source references | `test_memory_proposals_items_and_events_are_workspace_scoped`; memory authorship assertions | Partial evidence present; inspect every event transition and source-link edge |
| Decisions, conflicts, evidence assessments (`store.py`) | workspace-scoped list/get/create/resolve/assess; all referenced knowledge IDs must share scope | Direct regressions prove decision/conflict get/list return no data without workspace scope and conflict resolution has no effect without scope. New direct tests reject cross-workspace knowledge references in conflict creation and decision creation before either domain or authorship rows are written; a same-workspace decision positive control remains functional. Evidence-assessment list/latest return no data without workspace scope. Direct create-path tests now reject missing/foreign knowledge, a source not declared by the selected knowledge record, and evidence not attached to that source before either assessment or authorship rows are written; a same-workspace positive control verifies the valid path. | **Partial evidence; decision/conflict and evidence-assessment create references hardened; exact-head CI/review pending** |
| Claims, claim relations, claim assessments | claim CRUD/list, relation endpoints, assessment history; reject cross-workspace edges; hide private-source assessments from non-authors | Supplemental direct tests reject claim creation against foreign-workspace knowledge, relation endpoints spanning workspaces, and assessments against foreign-workspace claims; private-source assessment list/latest reads require an explicit matching principal_id; missing or non-author identity fails closed. Existing adapter tests cover append-only behavior. | **Partial evidence; not yet accepted; exact-head CI/review pending** |
| Reasoning runs and derived reports | source snapshot, run history, report retrieval and pagination scoped to workspace | `ReasoningEngine.get` requires explicit `workspace_id`; `run` and `compare` reject omitted/empty workspace scope; `list_runs` returns no rows without scope or when a legacy schema lacks the workspace column, and filters by workspace with stable `(created_at, id)` keyset pagination. Direct regression covers unscoped denial, owner/foreign workspace isolation, and cursor continuation/validation. | **Partial evidence; scoped creation, get-by-ID, and history pagination now have direct coverage; report/export/import and exact-head CI/review remain open** |
| Agent runs and events | initiating principal/workspace, worker identity separation, leases/events/history, event-to-run parent integrity | Direct regressions prove unscoped `list_runs` and `list_events` return no rows; unscoped listing also performs no expiry-recovery writes/events. Scoped listing recovers only expired runs in its selected workspace; explicit workspace filters isolate owner and foreign runs/events, including run-ID lookups. Recovery itself is a no-op without explicit workspace scope. Existing lease ownership, append-only event and atomic completion tests remain separate evidence. | **Partial evidence; scoped read and recovery side effects hardened; write/event-parent and legacy migration acceptance still pending** |
| Authentication audit events | actor/workspace filtering and owner/admin policy; no credential/session secret exposure | Direct `AuthStore.list_audit_events` regression proves unscoped and foreign-workspace reads return no rows, explicit owner/foreign workspace reads are isolated, and legacy schemas without `workspace_id` fail closed. Existing append-only and secret-exclusion tests remain separate evidence. | **Partial evidence; actor attribution/write-path scope and exact-head CI/review remain open** |
| Export/import and portable snapshots | selected workspace only; preserve authorship; reject foreign IDs/edges; never export credentials/live sessions | Migration inventory describes owner-scoped export/import behavior; dedicated adversarial cross-workspace import/export tests must be re-audited against current HEAD | **Not yet accepted by this matrix** |

## Route boundary (separate control)

The registered `/v1/*` route/method matrix and non-owner probe test now establish that a non-owner request receives 403 before a registered endpoint handler executes. This is a necessary defense-in-depth control, not evidence that the adapter rows above are complete.

## Next acceptance batch

1. Complete authentication audit actor attribution/write-path scope and adversarial export/import; reasoning run creation, get-by-ID, and history/list pagination now have direct scoped regression coverage.
2. For each relationship, attempt a cross-workspace parent/child link and prove the database/service rejects it without partial writes.
3. Add two-workspace export/import tests for foreign resource IDs, authorship, revisions/events, and relationship edges.
4. Reconcile each test against the actual SQLite catalog and store public methods; do not infer coverage from the portable export table list alone.
5. Keep the non-owner `/v1/*` gate and loopback-only boundary unchanged until all rows have direct tests, exact-head CI, independent review, and an explicit integration decision.

## Non-claims

This is an evidence inventory, not a security certification, penetration test, or claim that untested adapters are vulnerable or safe. "Not yet accepted" means the evidence has not been established in this batch. Do not enable collaboration, change authorization policy, or mark T4 done based on this document.


### Authentication audit write-path findings — 2026-12-22

Source inspection of the current Agent 3 branch confirms that the read-side guard is not yet matched by a scoped/attributed append contract:

- `AuthStore.record_audit_event(event_type, subject)` inserts only `occurred_at`, `event_type`, and `subject`; it accepts neither `workspace_id` nor an actor identity.
- The domain workspace migration adds `workspace_id` to `auth_audit_events` with the local-owner default. Consequently, current app/auth call sites write implicitly into the owner workspace rather than proving the request's selected workspace.
- No `actor_id` column or actor value is written by the current auth audit append path. Existing subjects such as `"owner"`, a principal ID, or a hashed IP are not a substitute for a typed actor attribution field.
- `AuthStore.list_audit_events()` correctly requires an explicit workspace and fails closed when the workspace column is absent, but it selects only event ID/time/type/subject and cannot expose or verify an actor.
- Current producers include login success/failure/rate-limit, session creation/revocation, password changes, and revocation of other sessions. These paths must be reviewed individually: unauthenticated failures may legitimately have a null actor, while authenticated actions should bind the verified principal and selected workspace. Never store raw credentials, session tokens, CSRF values, or token digests in audit rows.

Acceptance work still required: add an additive migration for typed actor attribution (with conservative legacy handling), make audit writes require explicit workspace scope, thread the verified principal/workspace through authenticated producers, define null-actor semantics for pre-authentication events, and add direct plus HTTP regressions proving no implicit owner fallback, correct actor/workspace pairs, append-only behavior, and secret exclusion. This is a source-audit finding, not a claim that cross-workspace reads currently succeed.