

## Current-main non-owner role/status route-denial evidence — T286

PR #3237 is integrated on `main` at source/merge checkpoint `2986bef10e13ebf53a8c7539278336d94342fb42`. Exact-SHA push CI run #52721333150 completed **SUCCESS** for that commit. The regression adds seven non-owner role/status combinations (admin, editor, and reviewer in suspended and revoked states, plus an active viewer) across every registered `/v1/*` route/method. Each case expects HTTP 403 before the probe handler executes.

This is bounded route-middleware evidence only. It does not prove direct store/adapter authorization, cross-tenant non-observability, the complete owner/member/resource-operation matrix, or T4 acceptance. Keep the route-wide non-owner gate enabled; collaborators remain disabled and networking remains loopback-only. Issue #3096 remains OPEN/P1 and release-blocking.

The cited CI result belongs only to the exact source commit above. This documentation branch has not yet received exact-head CI or independent review. No local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual WCAG checks were performed for this docs-only checkpoint. WCAG 2.2 AA remains the target, not manual conformance certification.
