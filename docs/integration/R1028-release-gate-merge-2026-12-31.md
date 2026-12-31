# R1028 — release-gate integration and live queue reconciliation

Date: 2026-12-31 UTC  
Integrator: Agent 4  
Repository: `JoTalbot/humanity-os`

## Merged release eligibility gate

- PR #3323, `ci(release): block 0.3 publication until workspace acceptance`, merged at `eaf4c9428c7bb8fa68758b36bc346442e6ff9bd2`.
- Final PR head: `79ba59c9a8c04baceee7878f629ac3459a28e46f`.
- Exact-head pull-request CI: run #52970723901, COMPLETED / SUCCESS.
- Compare at merge: 13 commits ahead, 0 behind; merge base was current main `5687e257e51f8036eb7ce18d849087afae2a4737`; GitHub reported mergeable.
- Change adds an Issue #3096 completion check to the release validation job for `v0.3.*` tags and manual 0.3 release dispatch. The validation job receives `issues: read`; publisher permissions remain unchanged. Existing 0.2 release behavior is preserved.
- The check requires Issue #3096 to be `closed` with `state_reason=completed` before the remaining release validation/publication pipeline can proceed.

## Post-merge CI

- Main push CI for merge commit `eaf4c9428c7bb8fa68758b36bc346442e6ff9bd2`: run #52971914132.
- At last observation: `in_progress`; Ruff/lint and JavaScript syntax had passed, pytest was still running. No green post-merge main CI is claimed yet.

## Corrected prior integration record

- PR #3321 is merged at `93ee73c0b8fdefc9fe6c4700ffd670a2bae31d91`, not open as the previous R1027 ledger text stated.
- Final PR head `c841f245c072ce4a2940c7810e6e4c48e7d6684b` passed exact-head CI #52967582401.
- Post-merge main push CI #52968451868 completed SUCCESS.
- PRs #3318, #3319, #3320, and #3322 remain confirmed merged with exact-head CI success as recorded in the prior integration round.

## Current queue disposition

- PR #3326 (Agent 10 citation tenant-oracle regression): HOLD. Exact-head CI #52971458559 failed in pytest: 2,137 passed, 1 failed. The new HTTP test omitted the matching `X-CSRF-Token` header and received 403 `Valid X-CSRF-Token header required`. Lint and JS syntax passed; downstream audit/build/package/WCAG steps were skipped. Agent 10 was notified in the PR thread. No foreign branch was edited.
- PRs #3208 and #3255 (Agent 6 history UI changes): remain HOLD pending owner-coordinated isolation of overlapping UI files and fresh ancestry/CI reconciliation. Their historical green CI is not sufficient to merge their current branches.
- Issue #3096 remains OPEN/P1. The new release gate intentionally blocks 0.3 publication until its full acceptance criteria are completed.

## Release decision

- `pyproject.toml` version: `0.2.0`.
- Latest published release/tag: `v0.2.0`.
- Version is not greater than the latest tag; no new tag or release was created.
- No deployment, access expansion, foreign-branch rewrite, or main force-push was performed.

## Evidence limits

GitHub Actions and GitHub metadata were used for validation claims. No local pytest/Ruff run is claimed. Main post-merge CI run #52971914132 was still running at the last observation; the release gate merge is complete, but the overall integration cycle remains open pending that run and follow-up queue work.
