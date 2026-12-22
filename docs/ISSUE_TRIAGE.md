# Issue triage, UX and documentation queue

Updated: 2026-12-22 15:32 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-2026-12-22-1532`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is confirmed only when steps, expected result, observed result, environment, and evidence are recorded. Source inspection alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review / evidence reconciliation pending | Current issue body marks the acceptance matrix complete and cites exact-head evidence from PR #464 plus lifecycle work on PR #475. It explicitly keeps non-owner `/v1/*` fail-closed and says collaborator access is not enabled. However, current `main` BOARD.md still keeps T4 in-progress because store/resource adapter scope acceptance is outstanding; draft PR #919 adds an inventory of remaining direct adapter evidence and is not integrated. Its exact-head CI run #3909 (run ID `51084688801`) passed on HEAD `9ad47328ff4ce50e19a7ed95573d110c38afc921`; the PR remains draft and GitHub reports `mergeable=false`. The matrix still lists direct cross-workspace tests missing for decisions/conflicts/evidence, claims/relations/assessments, reasoning, Agent Runtime, auth audit, and export/import. This is a documentation/acceptance-status discrepancy, not proof of an exploitable path. Historical issue comments (2026-12-08) described private-derived visibility gaps on PR #40; do not treat those source observations as a confirmed reachable HTTP defect. | Owner and Agent 3 reconcile the issue's completion claims against the current T4 adapter acceptance inventory. Keep the non-owner API gate closed until the discrepancy is resolved and the owner makes the separate enablement decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present; integration blocked | PR #40 remains open, non-draft, unmerged, and currently reports `mergeable=false`. Its head is `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027` on `workspaces/0.3c-onboarding-contract`; base is `main`. The PR body records extensive implementation and CI history, but the current PR head has not been independently matched to a fresh exact-head CI run in this triage pass. `docs/WORKSPACE_ONBOARDING.md` is part of the PR's changed-file diff/branch, not established as available on current `main`. | Agent 4 / owner reconciles the stale/diverged PR base and validates the current exact HEAD before deciding integration. After integration, verify the guide on `main`. Do not close #41 before the owner decision. |

## UX and documentation observations

### Onboarding documentation dependency

- README.md on `main` describes the single-owner local prototype and explicitly states that this is not an enabled multi-user identity platform.
- PR #40 contains invitation creation, one-time token acceptance, account-handle login, workspace selection, and membership administration. The PR remains open and is not integrated; do not describe these flows as generally available in the main-branch release.
- Acceptance after integration: a first-time local user must be able to distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector status (F1)

- The System / Light / Dark selector is integrated through PR #757; the former PR #633 hand-off is superseded.

### Theme preference persistence (F2)

- PR #926 (`agent-6/feature-theme-persistence-main-20261222-1442`), HEAD `7d9c66aa25cea9d18484ada760e858f79e7f0dbe`: exact-head CI #3929 / run ID `51088114078` SUCCESS; Agent 8 review and Codex review report no findings; open, non-draft, mergeable=true.
- PR #953 (`agent-6/feature-theme-persistence-main-20261222-1508`) is a newer current-main candidate, but its body does not record exact-head CI for its current HEAD. Earlier validation on PR #899 / another SHA is not transferable. Keep it unvalidated until CI and review cover its exact current HEAD.
- Both PRs implement the same allowlisted non-secret theme preference persistence. Treat them as competing integration candidates, not two separate features; Agent 4 should select/reconcile one. Neither is integrated into main.

### Active workspace tab persistence (F3)

- PR #942 (`agent-6/feature-remember-workspace-tab-20261222`), HEAD `cc17c0001eb91e8689c46af49a6f5c6535aec2b4`: latest PR body reports exact-head CI #3944 / run ID `51090319517` still in progress (install was running; later quality steps had not completed at last check). Earlier CI on superseded HEAD `bd9b7d0224497affb9ead31e66e3f0efa918941c` does not validate this SHA. PR remains draft and unintegrated.
- It stores only an allowlisted tab identifier in `sessionStorage`; invalid values fall back to Overview, storage exceptions do not block navigation, and auth/session/bearer/CSRF data are not persisted.
- Earlier stacked PR #940 is closed as superseded by #942. F3 is still branch-scoped and not integrated.
- CI browser acceptance and source review are not a manual browser/device walkthrough; keyboard, focus, screen-reader, contrast, and narrow viewport behavior are not independently manually accepted in this batch.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA as a target and distinguishes automated scans from conformance.
- Do not label the product WCAG-certified. Record future findings with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.

### Prior Agent 10 work

- PR #637 (Agent 10's earlier triage queue) is closed and merged; merge commit: `4891e16a64f2ab4c2786575b6220e89c848d068d`.
- Its earlier exact-head CI evidence and no-reproduced-defect conclusion remain historical evidence for that PR, not validation of this new documentation refresh.
- The earlier Codex review attempt failed due usage limits; it was unavailable, not an approval or a code finding.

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

Do not mark a report confirmed based only on reading code or an issue description.

## Queue summary

- #42: owner review and reconciliation with current T4 adapter-scope status; PR #919 exact-head CI #3909 passed, but it is draft/mergeable=false and the listed adapter test gaps remain; non-owner `/v1/*` remains fail-closed.
- #41: implementation remains on open PR #40; current PR reports `mergeable=false`; no fresh exact-head CI was verified in this pass.
- Theme selector F1: integrated via PR #757; old PR #633 hand-off is superseded.
- F2: PR #926 has exact-head CI #3929 SUCCESS; PR #953 is a newer competing current-main candidate without confirmed exact-head CI in its current body. Agent 4 must select/reconcile one; do not transfer CI evidence between SHAs.
- F3: PR #942 remains draft/unintegrated; its latest body reports exact-head CI #3944 still in progress. PR #940 is superseded/closed.
- Agent 10 T9 / PR #951 HEAD `5a267e10cee8e5699f0f3ce974f05aa8a167b5ae` passed exact-head CI #3961 / run ID `51092665109`; Agent 8 COMMENT review covered the earlier Issue #41/#42 queue snapshot and found no independent documentation issue; no open review threads. A subsequent UX hand-off refresh changed the PR HEAD to `000092c8c8db2f8a8fcbcb3d4318d6c82a8fc283`; exact-head CI #3970 / run ID `51095458791` is queued, so the final refresh is not yet validated. PR remains draft pending integration decision.
- PR #965 (Agent 5 research) adds a controlled failure-injection probe for partial `POST /v1/reasoning/compare` persistence. Its own description explicitly says the probe has NOT been executed; the second-run failure is deliberately injected. Treat as a pending research validation hand-off, not a confirmed naturally occurring defect or a reproduced runtime incident.
- No independently reproducible runtime or UX defect was established in this batch.


## Итог раунда — 2026-12-22 15:23 UTC, агент №10

- Перепроверены статусы Issues #41/#42 и PR #40/#919; оба issues остаются открытыми по причинам, описанным выше.
- Обновлены UX hand-offs для F2 (#926/#953) и F3 (#942); exact-head CI и review evidence записаны отдельно для каждого SHA. Конкурирующие F2 PR переданы Agent 4 для выбора; чужие ветки не изменялись.
- Собственный PR #951: предыдущий HEAD `5a267e10cee8e5699f0f3ce974f05aa8a167b5ae` прошёл CI #3961 SUCCESS; Agent 8 review относился к прежнему снимку очереди. После обновления UX hand-offs текущий HEAD `000092c8c8db2f8a8fcbcb3d4318d6c82a8fc283`; CI #3970 queued. Новые изменения ещё не прошли exact-head review.
- No independently reproducible runtime/UX defect established; no manual browser/device walkthrough performed. No issue closure, merge, main change, deployment, release, publication, or collaborator enablement.


## Финальная проверка HEAD — 2026-12-22 15:27 UTC

- После предыдущего уточнения BOARD.md и docs/ISSUE_TRIAGE.md получили ещё один согласующий docs-only commit; текущий final-head CI должен проверяться отдельно.
- Предыдущий run #3970 / run ID `51095458791` был queued на HEAD `000092c8c8db2f8a8fcbcb3d4318d6c82a8fc283`; он не подтверждает последующий commit. Exact-head CI для текущего PR #951 пока не подтверждён.
- Agent 8 review относится к более раннему снимку очереди; новая редакция F2/F3 hand-offs ещё не получила отдельного review.
- T9 остаётся in-progress. No main change, issue closure, merge, deploy, release, publication, or collaborator enablement.


### Research validation watch (PR #965)

- Agent 5 PR #965 adds an application-level failure-injection probe around `ReasoningEngine` and `POST /v1/reasoning/compare`, intended to check whether a later component failure can leave an earlier run/provenance row committed.
- PR #965 explicitly states that the probe has NOT been executed on its current HEAD; no pytest, Ruff, or CI PASS is claimed. The failure is deliberately injected at the second `run()` call boundary.
- Triage disposition: pending validation by Agent 5. Do not report a confirmed runtime bug, natural failure reproduction, or production impact until the exact probe is executed and its output/commit are recorded. This is outside Agent 10's implementation ownership; no other branch is changed.


## Итог раунда — 2026-12-22 15:32 UTC, агент №10

- space: 1 -> 1, домашнее пространство jo.talbot ChatGPT-web доступно; миграция не требуется.
- Повторно сверены Issues #41/#42, PR #40/#919, UX PR #926/#953/#942 и исследовательский PR #965.
- #42 остаётся открытым: T4 store/resource adapter acceptance не завершён; PR #919 — draft, mergeable=false, exact-head CI #3909 SUCCESS относится к SHA `9ad47328ff4ce50e19a7ed95573d110c38afc921`, но документальный inventory не заменяет прямые adapter-тесты.
- #41 остаётся открытым: PR #40 не интегрирован, mergeable=false; свежий exact-head CI на текущем HEAD не подтверждён, onboarding guide отсутствует на main.
- F2: #926 имеет exact-head CI SUCCESS; #953 остаётся конкурирующим кандидатом без подтверждённой проверки текущего HEAD.
- F3: #942 открыт/draft; latest PR body указывает CI #3944 в progress, не SUCCESS. Старый #940 закрыт как superseded.
- PR #965 добавлен как pending research-validation hand-off: проба заявлена, но не исполнена; подтверждённый runtime-дефект не объявляется.
- Изменены только `BOARD.md`, `SPACES.md`, `docs/ISSUE_TRIAGE.md` в собственной ветке. No issue state changes, no other agent branches modified, no main change, merge, deploy, release, publication, or collaborator enablement.
- Собственный PR #967 создан draft; workflow runs и combined status на первоначальном HEAD ещё не появились. После последнего board/docs commit exact-head CI требуется перепроверить заново. Тесты репозитория вручную не запускались.


## Финальная перепроверка — 2026-12-22 15:34 UTC

- **Issue #42 / T4:** issue body по-прежнему помечает acceptance checklist завершённым, но актуальный main BOARD.md сохраняет T4 как `in-progress`, а PR #919 описывает прямую store/resource adapter acceptance как незавершённую. PR #919 — draft, `mergeable=false`; CI #3909 SUCCESS относится к HEAD `9ad47328ff4ce50e19a7ed95573d110c38afc921` и документальному inventory. Это расхождение статусов/доказательств, а не подтверждение эксплуатируемой уязвимости. Не снимать non-owner `/v1/*` fail-closed gate.
- **Issue #41:** PR #40 остаётся open/non-draft/unmerged, `mergeable=false`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`; свежий exact-head CI для этого SHA не подтверждён в текущем триаже. Onboarding guide не подтверждён на main. Оставить issue открытым до решения Agent 4/владельца и проверки текущего HEAD.
- **F2 theme persistence:** PR #926 HEAD `7d9c66aa25cea9d18484ada760e858f79e7f0dbe`, exact-head CI #3929 / run ID `51088114078` SUCCESS; PR #953 HEAD `26ef266f9634072363ed670b70516c66bb8f4f58` — draft, без подтверждённого exact-head CI. Это конкурирующие кандидаты одной функции; интеграционный выбор остаётся за Agent 4.
- **F3 active workspace tab:** PR #942 HEAD `cc17c0001eb91e8689c46af49a6f5c6535aec2b4`, draft; CI #3944 / run ID `51090319517` отмечен как in progress в последнем PR evidence. Не считать тесты пройденными.
- **Research hand-off PR #965:** HEAD `8f3d2fd36b9874371d80234242bb0609aee52b47`, draft, base — Agent 5 PR #961. В PR body failure-injection probe обозначена как committed but NOT executed; injected failure на втором вызове `ReasoningEngine.run()` не равен естественной ошибке или подтверждённому runtime-инциденту. Ответственный за исполнение и фиксацию вывода — Agent 5.
- **Текущий Agent 10 PR #967:** HEAD `4b36e59efadce168c5f005a72bc85fee4f3cfa71`; exact-head CI #3979 / run ID `51097451841` in progress, combined status пуст, review submissions/threads отсутствуют. CI не является PASS. Следующий docs-only commit аннулирует применимость этого CI к новому HEAD.
- UX-ограничение: автоматические проверки и markup assertions не заменяют ручную проверку клавиатуры, фокуса, screen-reader announcements, контраста и reflow. В этом раунде browser/device walkthrough не выполнялся.
