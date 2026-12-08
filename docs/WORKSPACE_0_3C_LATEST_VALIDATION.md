# 0.3c workspace acceptance — latest validation

Date: 2026-12-09

## Current candidate

- Repository: `JoTalbot/humanity-os`
- Candidate branch: `workspaces/0.3c-onboarding-contract`
- Candidate head: `948d05fc4f940d5994b20e8e2d82dbba362a9338`
- Base: `main` at `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`
- Pull request: [#40](https://github.com/JoTalbot/humanity-os/pull/40), open and unmerged
- Candidate is 178 commits ahead and 0 behind `main`.

## Exact-head validation

GitHub Actions [run #48170166887](https://github.com/JoTalbot/humanity-os/actions/runs/48170166887) completed successfully for the PR merge ref containing candidate head `948d05f`.

All 13 quality steps passed:

1. Runner and dependency setup, including bubblewrap/OCR prerequisites
2. Ruff lint
3. Workspace JavaScript syntax
4. Pytest: **354 passed, 1 warning**
5. Dependency vulnerability audit: no known vulnerabilities
6. Wheel and source distribution build
7. Distribution content verification
8. Clean virtual-environment wheel install and packaged-app smoke tests
9. Automated axe-core WCAG 2.2 A/AA browser audit across login and primary workspace tabs

The single warning is the existing Starlette/httpx TestClient deprecation warning. The automated accessibility audit recorded incomplete `aria-prohibited-attr` checks on Notes and Memory Review; this is not a manual WCAG conformance claim. Manual WCAG acceptance and independent security review remain deferred by owner decision.

## Review finding disposition

An older inline review finding alleged that enrollment audit inserts omitted `workspace_id`. The current enrollment implementation explicitly writes the workspace for invitation creation, acceptance, revocation, reviewer capability changes, and membership updates. `tests/test_enrollment_audit_scope.py` verifies that all seven enrollment/membership event types are visible only in the correct workspace and are not attributed to the local owner workspace. The review thread is marked outdated.

## Remaining acceptance work

The successful CI run does not complete the 0.3c collaboration boundary. Keep the non-owner `/v1/*` denial and loopback-only network boundary in place while completing:

- Explicit second-workspace coverage for every remaining store operation, including writes, updates, deletes, latest-per-resource reads, pagination, and every import/export variant.
- Known-foreign-parent and known-foreign-child negative tests for nested claims/relations/assessments, memory lifecycle, documents/sources, and agent runs/events.
- Workspace propagation through search indexes, caches, citation resolution, prepared/generated context, background work, and cursor pagination.
- Full role/status matrix for Owner, Admin, Editor, Reviewer with and without each grant, and Viewer.
- Session behavior across workspace switching, suspension, revocation, and inactive principal identity.
- Side-effect-free denial assertions for every rejected cross-workspace request.

Any failure must be fixed while the non-owner API gate remains closed. Passing these tests is a prerequisite to considering collaborative API enablement, not automatic authorization to enable it.

## Change and release boundaries

- No change to `main`.
- PR #40 remains open and unmerged; no merge is authorized by this validation note.
- No public release, remote hosting, federation, or deployment is authorized.
