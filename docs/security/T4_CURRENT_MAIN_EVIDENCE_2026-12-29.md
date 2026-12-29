# T4 security evidence: current-main checkpoint

Snapshot date: 2026-12-29 23:57 UTC  
Observed `main` HEAD: `55cc8186891d3ace5f499b4fcf6b03d2b5c49687`  
Exact-SHA push CI: run `52638318367`, conclusion `success`.

This checkpoint records evidence boundaries. A green repository workflow is not blanket security acceptance, and a test added for one operation does not prove every route or store is safe.

## Changes integrated since the previous security snapshot

The previous checkpoint in `docs/FAIL_CLOSED_SECURITY.md` was anchored to `daab0976dfe2537abd121734cfb51c5f7387b31e`.

- **Memory event-read integrity (PR #3152):** event reads now validate the resource-authorship migration history and registry before querying. Duplicate migration versions are rejected alongside malformed or missing marker history. Evidence is limited to this MemoryStore event-read integrity boundary.
- **Existing-session authorization (PR #3160):** regressions cover denial after membership revocation or principal suspension for an already-issued session, plus selected owner-read/write and stale-role downgrade cases. This is not exhaustive route-by-role or tenant-isolation coverage.
- **Workflow trigger allowlists (PR #3151):** tests pin selected CI, release, and branch-audit event and branch-filter boundaries. They do not replace review of repository settings, branch protection, secrets, or GitHub organization policy.
- **Client-side agent-run JSON export (PR #3153):** export is a projection of already-loaded metadata onto six explicit fields. It does not add server-side authorization, tenant isolation, or a new T4 acceptance.
- **Security evidence documentation (PR #3167):** records the above bounded evidence and preserves the existing fail-closed release posture.

## Release and deployment posture

Issue [#3096](https://github.com/JoTalbot/humanity-os/issues/3096) remains OPEN / P1. The complete role-by-route and resource/operation matrix remains incomplete, including:

- owner, admin, editor, reviewer, viewer, non-member, suspended, and revoked behavior across every `/v1/*` route;
- next-request revocation and suspension across all relevant read and write paths;
- cross-tenant non-observability for direct IDs, search, cursors, exports, source URLs, citation IDs, and history;
- last-active-owner protection across all lifecycle operations;
- agent authority boundaries and human attribution;
- fresh, populated, interrupted, and retried migration preservation;
- independent review and integration of PR #40; and
- validation on the exact final release candidate.

Until those gates are complete, non-owner `/v1/*` access remains denied, collaborator access remains disabled, and the service remains loopback-only. Do not infer remote-deployment readiness or release enablement.

## Accessibility and evidence limits

WCAG 2.2 AA remains the design target. Manual WCAG verification was explicitly deferred by the owner; this checkpoint does not claim manual conformance or certification.

The exact-main CI success above validates only the recorded SHA. It does not validate this branch's eventual HEAD, and no CI result transfers across commits. This documentation checkpoint performs no runtime probe, penetration test, manual accessibility check, or independent security audit.

## Acceptance rule

Keep T4 **in progress** until every resource/operation family has current-main implementation evidence, focused positive and negative regressions, denied-mutation state-preservation checks, exact-final-HEAD CI, and independent review. Keep the non-owner API gate, loopback-only boundary, and disabled collaborator access unchanged until the owner-approved release conditions are met.
