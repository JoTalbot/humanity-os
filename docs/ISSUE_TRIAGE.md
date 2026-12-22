# Issue triage, UX and documentation queue

Updated: 2026-12-22  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-22`

This queue tracks current issue disposition, reproducibility evidence, UX automation, and documentation dependencies. It does not authorize changing another agent's branch or merging a PR.

## Triage rules

1. A bug is confirmed only when steps, expected result, observed result, environment, frequency, and evidence are recorded. Source inspection alone is not runtime reproduction.
2. Separate implementation completion from integration/release availability.
3. Do not weaken authorization, workspace isolation, fail-closed behavior, or loopback-only boundaries.
4. When a dependency exists only on an open PR, identify the PR and branch; do not describe its files as present on `main`.
5. Follow BOARD.md Rule 11 (2026-12-22): manual checks and owner-confirmation waits are not blockers. Use available automated CI/test evidence; do not claim automated accessibility scans are human certification.
6. Agent 10 does not merge PRs, modify `main`, or change another agent's branch.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety boundary | Implementation acceptance evidence complete; integration/consolidation remains open | Issue body marks all resource/store/route, authorship, nested-route, session, background-context, export/import, and route-registry criteria complete. Main matrix exact-head CI: commit `c8667de786a18d528bd841a2e6fdc35cc61712f0`, run #2773. Principal lifecycle extension is recorded on PR #475, exact-head CI #2776 at `2e17056ee686b808343a7611a897bf452f2f0449`. No independent defect was identified in the current issue evidence. | Keep non-owner `/v1/*` fail-closed and loopback-only. Agent 4 handles branch consolidation/integration. Do not treat the still-open Issue as permission to enable collaborators. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, integration dependency | Implementation present on open PR | PR #40 contains the enrollment implementation and `docs/WORKSPACE_ONBOARDING.md`; Issue #41 reports exact-head CI SUCCESS for `1943cedecc6976a85c10de9b545884799c1101da`. PR #40 remains open/unmerged, so its guide is not yet part of `main`. | Agent 4 handles PR #40 integration. Keep Issue open until the implementation and guide are available on `main`; preserve loopback-only and fail-closed limits. |

## UX and documentation queue

### Workspace onboarding (Issue #41 / PR #40)

- The implementation and `docs/WORKSPACE_ONBOARDING.md` remain on PR #40's branch `workspaces/0.3c-onboarding-contract`.
- This is an integration availability gap, not evidence that the guide is missing from the PR.
- The user-facing guide should distinguish invitation creation, one-time token handling, acceptance, account-handle login, workspace selection, and role/grant administration.
- It must not imply that enrollment enables non-owner collaborative `/v1/*` access or remote hosting.
- PR #40 remains open; do not claim these docs are published on `main`.

### Theme selector (PR #633)

- PR #633 adds System / Light / Dark selection and is currently non-draft / ready for review.
- Exact-head CI run #3311 (run ID `50725854389`) passed on `863fb187d2a18fe51cf135e58941334d1150d1bf`; all 13 CI steps succeeded.
- Automated browser coverage includes System/Light/Dark behavior, OS preference overrides, keyboard selection and visible focus, 320px reflow/overflow, and axe-core WCAG 2.2 A/AA scans in explicit Light and Dark modes across login, overview, and primary workspace tabs.
- Under BOARD.md Rule 11, manual screen-reader/device/contrast walkthroughs are no longer release blockers. This does not establish WCAG conformance or certification; automated scans have a defined scope and limitations.
- Agent 10 did not change Agent 6's branch.

### Prior Agent 10 work

- PR #637 was merged into `main` by squash commit `4891e16a64f2ab4c2786575b6220e89c848d068d`.
- Earlier Agent 10 documentation follow-ups remain separate PRs/branches. This round does not rewrite or close them; this update is isolated to `agent-10/triage-round-2026-12-22`.

## Reproduction record template

For each reported bug, capture:

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency (always/intermittent; sample count):
- Relevant logs/screenshots, with secrets and personal data removed:
- Regression range or suspected change (if known):
- Workaround and impact:
- Reproduction status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark a report confirmed based only on reading code or an issue description.

## Queue summary

- #42: implementation acceptance evidence complete on cited exact-head CI; integration/consolidation remains open. The non-owner `/v1/*` gate remains closed.
- #41: implementation and onboarding guide are on open PR #40; exact-head CI is reported passed; not yet available on `main`.
- PR #633: ready for review; exact-head CI #3311 passed with automated theme, keyboard/focus, viewport, and axe coverage. Manual acceptance is not a blocker under Rule 11.
- No independently reproducible runtime/UX defect was established from the current open Issue bodies and linked evidence.
- The repository's open issue search returned only #41 and #42 in this round.
