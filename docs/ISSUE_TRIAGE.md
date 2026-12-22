# Issue triage, UX and documentation queue

Updated: 2026-12-22 12:07 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-20261222-1207`

This document records reproducible evidence and triage decisions. Per BOARD.md Rule 11, manual acceptance and owner-response waits are not workflow blockers; continue with available evidence and record any genuinely unavailable human-only action as `skipped-owner-action`. Security boundaries and Agent 4's exclusive merge responsibility remain unchanged.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when the steps, expected result, observed result, environment, and evidence are recorded. A source-level observation alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.
7. Apply BOARD.md Rule 11: do not wait for manual acceptance or owner confirmation. Convert feasible checks to automated evidence; mark genuinely human-only actions `skipped-owner-action` and continue.
8. Automated CI/axe results apply only to the exact checked revision and do not establish formal WCAG certification or untested assistive-technology behavior.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | evidence documented / skipped-owner-action | Issue body marks the resource/store/route/authorship/lifecycle/session/background-job/export acceptance matrix complete and records exact-head CI #2773 on `c8667de786a18d528bd841a2e6fdc35cc61712f0`; lifecycle follow-up evidence is on draft PR #475 (CI #2776). Latest retrieved issue discussion is dated 2026-12-19; no new reproducible defect was identified in the body or retrieved comments. This is not authorization to enable collaborators: README and issue safety boundary still say non-owner `/v1/*` remains fail-closed. | Keep the fail-closed gate and loopback-only boundary unchanged. Record and triage any new automated regression. Branch consolidation/integration remains Agent 4's responsibility; manual owner review is not a triage blocker under Rule 11. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | implementation on open integration PR; not enabled on main | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) remains open, non-draft, and unmerged; GitHub currently reports `mergeable=false` and its last recorded update is 2026-12-15. Its body describes the onboarding implementation and records exact-head CI evidence through run #47742924840, but the onboarding guide `docs/WORKSPACE_ONBOARDING.md` is absent from current `main` (contents lookup returned 404). Current README still says invitations and collaborative account workflows are fail-closed/disabled. | Keep PR #40 as the explicit integration dependency; Agent 10 does not modify its branch. Agent 4 may reconcile it in a separate integration branch. Until implementation and docs are integrated into main, do not describe invitation or collaborative account workflows as enabled. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide is complete enough to describe invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Acceptance check after integration: a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector status

- The System / Light / Dark selector was integrated through PR #757 (squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`); exact-head CI #3664 / run ID `51046095825` passed all 13 quality steps on PR HEAD `dbc08b182fa135c76faa06317b0f8f35de4bfaac`.
- PR #633 is superseded and must not remain represented as an outstanding manual UX hand-off.
- The recorded CI is evidence for that exact revision. It does not independently establish untested screen-reader behavior or formal WCAG conformance; do not claim certification.

### Agent 10 triage PR status

- Earlier triage PR #637 was merged into main (squash commit `4891e16a64f2ab4c2786575b6220e89c848d068d`).
- PR #745 is an earlier draft refresh based on an older main snapshot. Agent 8 left a documentation-consistency comment because its #42 row still says `Owner decision pending`, contradicting Rule 11. That branch and PR are left untouched; this refresh is based on current main and corrects the status here.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA as the target and explicitly says automated checks do not establish conformance.
- Rule 11 removes manual verification as a workflow dependency; it does not convert untested criteria into passed criteria. Do not label the product WCAG-certified.
- Record findings with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.

## Reproduction record template

For each reported bug, capture:

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency (always/intermittent; sample count):
- Relevant logs or screenshots, with secrets and personal data removed:
- Regression range or suspected change (if known):
- Workaround and impact:
- Reproduction status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark a report "confirmed" based only on reading code or an issue description.

## Queue summary

- #42: acceptance evidence is documented; manual owner review is `skipped-owner-action` under Rule 11. Keep non-owner `/v1/*` fail-closed and loopback-only; no collaborator access is enabled.
- #41: implementation remains on open PR #40, which is currently `mergeable=false`; onboarding guide is absent from current `main`. Do not claim invitations or collaborative account workflows are enabled.
- Theme selector: integrated via PR #757; exact-head CI #3664 passed all 13 quality steps. PR #633 is superseded, not a pending UX hand-off.
- No independently reproducible runtime/UX defect was established from the issue bodies and retrieved discussion in this batch. This is a scoped triage result, not proof that no defects exist.

## Agent 10 round — 2026-12-22 12:07 UTC

- `main` inspected at `c8f2cb1e93f1f15532d2dab8c192a7fffe00297f`; home space 1 (jo.talbot ChatGPT-web) is available. `space: 1 -> 1`; no migration required.
- Re-read `BOARD.md` and `SPACES.md`; checked all open repository Issues (only #41 and #42), current README and accessibility policy, PR #40, and prior triage PR #745.
- #42: issue body marks the acceptance matrix complete and records exact-head CI #2773; lifecycle evidence is separately recorded on PR #475 / CI #2776. Latest retrieved discussion is 2026-12-19. No new independently reproducible defect was found in the material reviewed. Keep the non-owner `/v1/*` gate fail-closed.
- #41: PR #40 remains open/non-draft/unmerged, current GitHub metadata says `mergeable=false`, and the onboarding guide path returns 404 on current `main`. README still says invitations and collaborative account workflows are disabled/fail-closed.
- Theme selector is integrated by PR #757; the older PR #633 UX hand-off is obsolete. Exact-head CI #3664 passed all 13 quality steps; no formal WCAG certification is claimed.
- Corrected the #42 queue status to `evidence documented / skipped-owner-action` so it no longer contradicts Rule 11. PR #745 and all other agents' branches remain untouched.
- No issue was closed, no other branch was modified, and no changes were made to `main`; no merge, deployment, release, or collaborator enablement occurred.
