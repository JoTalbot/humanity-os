# Issue #3096 — collaborative workspace 0.3 release-eligibility gates

**Triage snapshot:** 2026-12-29 07:43 UTC  
**Issue:** [#3096 — 0.3 collaborative workspace: remaining release-eligibility work](https://github.com/JoTalbot/humanity-os/issues/3096)  
**Disposition:** OPEN — release-eligibility tracker; foundations are not equivalent to release authorization.

## User-visible summary

The repository's 0.3 architecture explicitly keeps non-owner `/v1/*` data access denied until the full collaborative authorization and data-isolation matrix passes. The current implementation includes identity, workspace, membership, capability, owner-scoped data, invitation, membership-administration, and UI foundations, but the 0.3c and 0.3e slices are not release-enabled / remain in validation. Keep the fail-closed boundary in place.

Issue #3096 is consistent with the current architecture contract in `docs/COLLABORATIVE_WORKSPACES.md` (especially sections 2, 4, 6, 8–11 and 13). This triage records the acceptance evidence needed; it does not assert that the checks have passed.

## Release-eligibility matrix

| Gate | Required evidence | Triage status / acceptance notes |
|---|---|---|
| Complete API role matrix | Exercise every `/v1/*` endpoint as Owner, Admin, Editor, Reviewer, Viewer, non-member, suspended member, and revoked member. Cover reads and mutations, including search, pagination, exports, attachments, citations, history, and agent/tool paths. | OPEN. A route inventory plus parameterized negative tests should demonstrate deny-by-default behavior, not merely representative endpoint coverage. |
| Immediate suspension/revocation | With an already-issued session, prove that suspension and revocation deny the next request, with no data disclosure or side effect. | OPEN. Membership/status must be resolved on each request; session existence or a stale workspace selection must not preserve access. |
| Cross-tenant non-oracle behavior | Test foreign resource IDs, search terms, pagination cursors, exports, source URLs, citation IDs, and history references across all relevant endpoints. | OPEN. Assertions must cover response shape/status and absence of leaked metadata, not only empty result lists. |
| Last active owner invariant | Attempt removal and demotion of the last active owner, including concurrent membership mutations; prove atomic rejection or atomic ownership transfer. | OPEN. Must preserve at least one active owner under transaction races. |
| Agent authority boundary | Verify agents cannot grant membership, elevate roles, grant approval authority, or cross workspace boundaries, including indirect tool/service paths. | OPEN. Human authority and attributable approval remain mandatory. |
| Migration compatibility | Test fresh DB, populated 0.1 DB, interrupted migration, retry, and preservation of IDs, content, provenance, revisions, and history. | OPEN. Failed migration must leave the installation recoverable; migration must be idempotent and backed by a verified pre-migration copy. |
| PR #40 integration | Confirm PR #40 is merged only after exact-head CI and independent review; re-check its current status rather than relying on historical CI snapshots. | OPEN per Issue #3096. Implementation presence is not integration or release authorization. |
| Release-candidate validation | Run the release workflow against the exact candidate tag commit and verify all validation and publication steps required by `docs/RELEASE_PROCESS.md`. | OPEN. A prior main/PR CI pass does not validate a later tag SHA. |
| Non-owner access enablement | Explicit, reviewed decision only after every preceding authorization and isolation gate passes. | BLOCKED by design. Keep the non-owner `/v1/*` gate fail-closed until complete acceptance. |

## Binding product and scope constraints

The owner-approved decisions in `docs/COLLABORATIVE_WORKSPACES.md` remain binding:

- Invitations are owner-created, single-use, and expiring; public self-registration is disabled.
- Reviewer authority is explicitly granted; the Reviewer role alone does not imply approval or destructive authority.
- Personal-private resources remain author-private by default. Owners/admins do not gain implicit inspection access.
- Remote hosting, federation, public publishing, public registration, MFA, and account recovery are outside 0.3 as currently scoped; recovery/MFA and remote deployment require separate design decisions.
- The current loopback-only / non-owner fail-closed boundary is not relaxed by UI completion or the existence of membership APIs.

## Release-readiness interpretation

`docs/RELEASE_READINESS.md` distinguishes the published 0.2.0 baseline from unreleased 0.3 foundations. Its CI contract requires exact-HEAD evidence; queued, cancelled, or predecessor-SHA runs are not passes. Its owner decisions explicitly defer manual WCAG verification, real-world OCR evaluation, clean-machine restore/crash-recovery exercise, and independent security review as release gates. This triage does not reinstate those deferred items.

The 0.3 workspace acceptance matrix in this Issue is separate from the generic release workflow. Do not treat successful package/release CI as a substitute for role-by-role authorization and cross-tenant isolation tests.

## Triage and governance

- Keep Issue #3096 OPEN until each required gate has reviewable evidence and an explicit release decision.
- Do not enable non-owner data access while any role/status/API or cross-tenant cell remains untested or failing.
- Do not infer completion from implemented UI, invitation flows, a green PR check on an earlier SHA, or the published 0.2.0 release.
- Agent 10 performs triage/documentation only; Agent 4 retains integration/merge authority. No PR is recommended for merge by this document.

## Scope and limitations

This is a static documentation triage based on the live Issue body and the current `COLLABORATIVE_WORKSPACES.md`, `RELEASE_READINESS.md`, and `RELEASE_PROCESS.md` documents. It is not a code audit or execution of the acceptance suite. No endpoint tests, migration tests, browser/device tests, Issue mutation, workflow dispatch, merge, deployment, or release were performed.
