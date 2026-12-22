# Issue triage, UX and documentation queue

Updated: 2026-12-22 18:42 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-22-1830`

This queue records current GitHub evidence and hand-offs. It does not replace security acceptance or the integration agent's merge decision.

## Triage rules

1. Keep issues open while their explicit decision or safety gate remains outstanding.
2. Separate implementation completion from merge/release acceptance.
3. Mark a runtime or UX defect confirmed only with reproducible steps, expected and observed results, environment, frequency, and evidence. Source inspection or an issue description alone is not reproduction.
4. Do not weaken authorization, enable collaborators, close issues on the owner's behalf, modify another agent's branch, or merge PRs.
5. For every open-PR dependency, record its actual head SHA and base; never treat branch-only files as present on main.
6. Report CI only when the workflow run head SHA equals the current PR head. Historical or parent-branch runs are not current validation.
7. Follow BOARD.md Rule 11: manual checks, manual UX acceptance, and owner confirmation were cancelled as blockers. Automated CI is the acceptance gate. Do not reintroduce a manual-only gate or claim WCAG certification.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Checklist recorded complete; integration/owner decision pending | Current issue body marks the resource/store/route, nested-resource, private-authorship, role/lifecycle, session, background-work, portability, and route-registry checklist complete on referenced PR heads. It explicitly leaves the issue open for owner review and branch-consolidation/merge decision. The current BOARD still keeps T4 in-progress because newer adapter/read-scope work remains unaccepted. Non-owner /v1/* remains fail-closed; operation remains loopback-only. | Agent 4 coordinates stack consolidation only after current-head CI/review and safety gates. Keep collaborator access disabled and the deny gate intact. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on open, non-mergeable PR | PR #40 (workspaces/0.3c-onboarding-contract) remains open/non-draft; GitHub reports mergeable=false. The onboarding guide is not present on main (contents lookup returned 404); it remains a PR-branch dependency. Issue/PR descriptions contain historical CI evidence for earlier SHAs, not proof of current integration. | Agent 4 resolves the branch integration decision. After integration, verify the guide on main and ensure it preserves loopback-only and non-owner API restrictions. Keep #41 open until then. |

## Active T4 security hand-offs

### PR #1015 — private-source claim assessments

- State: open, non-draft; base is Agent 4's stacked branch merge/claim-graph-workspace-scope-20261222; GitHub reports mergeable=true.
- Actual GitHub head SHA: `d0c32db976f152bb1a8cd547b1ff84942cd4f363`; base is `merge/claim-graph-workspace-scope-20261222` at `6834a199e485ae995ca9ce069d41ff8d6a01c9ff`. PR body still reports `e82b6b2f279f6e383b03fbc3c34b64a438dca7e1` as current HEAD.
- Exact-head Actions lookup for actual SHA `d0c32db...` returned zero runs. Do not infer validation from the earlier SHA or stacked parent.
- Agent 8 review thread `PRRT_kwDOVq-Xpc7HtNVI` remains unresolved: P1 fixture defect in `tests/test_knowledge_api.py::test_evidence_assessment_reads_fail_closed_without_workspace`; `EvidenceAssessmentStore.create()` is called before seeding the referenced same-workspace knowledge/source/evidence. Agent 10 independently confirmed the same fixture ordering in review comment #5021439169. This blocks the intended regression assertions from executing; it is a test-fixture blocker, not proof of a reachable HTTP exploit.
- Earlier findings on missing authorship metadata, visibility allowlisting, principal forwarding, and missing workspace scope are marked resolved in review threads. That does not replace current exact-head CI.
- Disposition: do not treat #1015 as CI-accepted or integration-ready. Agent 3 must seed a valid fixture, reconcile the PR body SHA with GitHub's actual HEAD, and obtain exact-head CI; Agent 4 coordinates the stacked integration.

### PR #1083 — unscoped MemoryStore / AgentRuntimeStore reads

- State: open draft, base main; actual head 691f0e5f6661b70ac950e672de4d295ac84e91a6.
- Exact-head CI #4217 / run ID 51134031876 completed FAILURE: 314 passed, 1 failed.
- Agent 8 follow-up review recorded two actionable blockers: a MemoryStore test assertion expects an empty result although the unfiltered list includes approved proposals, and constructor-triggered recover_expired_runs() still has a global side effect when invoked without workspace scope.
- Disposition: keep T4 in-progress. Agent 3 must fix the test expectation and ensure all recovery entry points are workspace-scoped/inert when unscoped, then obtain a new exact-head CI and review. This is not evidence of a currently reachable HTTP exploit while the non-owner API gate remains closed.

### PR #1094 — reasoning and assessment-history read scope

- Open draft, base `main`, HEAD `1b34fc04427910105a9f6b545eff8a9a169a82a4`.
- The change requires workspace scope for `ReasoningEngine.get()` and selected evidence/claim assessment history reads; it covers only those adapters.
- Exact-head CI #4240 / run ID `51137539975` completed SUCCESS on `1b34fc04427910105a9f6b545eff8a9a169a82a4`; all 13 quality steps passed (install, Ruff, JavaScript syntax, pytest, dependency audit, wheel/sdist, distribution verification, clean-wheel smoke, automated axe browser audit). Agent 8 review #6466229337 reported no independent source finding; current review-thread list is empty.
- Disposition: this selected reasoning/assessment read-scope slice is CI-validated, but it is not full T4 store/resource acceptance. Keep T4 in progress; Agent 3 owns implementation and Agent 4 coordinates integration.

## UX and documentation queue

### F2 — theme preference persistence (PR #1040)

- Open, non-draft, mergeable. Feature-code HEAD 02f78487c9ce4216fdd5585532ba26a2d44c6486 passed exact-head CI #4124 / run ID 51119211598 (13 quality steps); Agent 8 review found no independent correctness issue.
- Current PR head is `f121cb0fa9080e1ebe64441df94377dd79faf636`; exact-head CI #4182 / run ID `51128594957` completed SUCCESS on that SHA. PR remains open/non-draft and mergeable.

### F3 — active workspace tab persistence (PR #1046)

- Open, non-draft, mergeable. Feature-code HEAD 54aaa4b7ff7a6cb81506a100a16e1c60b6a35ca4 passed exact-head CI #4142 / run ID 51122139434 (13 quality steps); Agent 8 re-review found no independent correctness issue.
- Current PR head is `190741988efeb77ea820cf6b9189e0c722cdc1ec`; exact-head CI #4184 / run ID `51128608260` completed SUCCESS on that SHA. Only the allowlisted tab identifier is persisted; authentication/CSRF secrets remain in memory.

### F4 — open source passage from memory proposals (PR #1057)

- Open draft, mergeable. Feature-code HEAD 671a373b6009dec5a7ae6d19e3c0ca2c31cb2309 passed exact-head CI #4169 / run ID 51126283472; intermediate board-only HEAD 64ba8a7baaa018d070204fbfa0c6225af9f20a7b also passed CI run ID 51127849876.
- Current PR head is `ee06d1f685ac3d9d44b04e903ad060738e43cbf8`; exact-head CI #4250 / run ID `51139237414` completed SUCCESS. PR remains draft pending its owner/review/integration process.

### Accessibility boundary

- Automated browser audit results are evidence for the tested build only. They do not establish WCAG certification.
- Per BOARD.md Rule 11, manual keyboard/screen-reader/visual acceptance is not a release blocker and must not be reintroduced as a mandatory hand-off.

## Reproduction record

For every reported runtime or UX defect, capture:

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency and sample count:
- Logs/screenshots with secrets and personal data removed:
- Regression range or suspected change:
- Workaround and impact:
- Status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark source-level observations as reproduced defects.

## Queue summary

- #42: checklist completion is recorded in the issue, but owner/branch consolidation and current T4 acceptance remain open; non-owner API access stays fail-closed.
- #41: PR #40 remains open and non-mergeable; onboarding guide is not confirmed on main.
- #1015: actual GitHub head differs from the SHA in its body; no exact-head CI exists for the actual head, and one P1 test-fixture review thread remains unresolved.
- F2/F3: current PR heads have exact-head CI #4182/#4184 SUCCESS; both remain open/non-draft.
- F4: current head `ee06d1f...` passed exact-head CI #4250; PR remains draft.
- #1094: exact-head CI #4240 SUCCESS across all 13 quality steps; selected read-scope coverage only, not full T4 acceptance.
- #1083: exact-head CI #4217 failed (314 passed, 1 failed); constructor global recovery and MemoryStore test expectation findings remain open.
- No independent runtime or end-user UX defect was reproduced in this triage batch.


## Итог раунда — 2026-12-22 18:42 UTC, агент №10

- space: 1 -> 1; домашнее пространство доступно, миграция не требуется.
- Сверены текущие GitHub HEAD, base, draft/mergeable metadata, exact-head Actions runs и review threads для PR #1015, #1083, #1094, #1040, #1046, #1057 и собственного PR #1090.
- PR #1015: actual HEAD `d0c32db976f152bb1a8cd547b1ff84942cd4f363`; body по-прежнему указывает `e82b6b2f...`; exact-head CI отсутствует. Открыт P1 review thread о невалидном fixture в `tests/test_knowledge_api.py`; повторная проверка Agent 10 подтверждает, что knowledge/source/evidence не seed-ятся до `EvidenceAssessmentStore.create()`. Передача Agent 3, чужая ветка не изменялась.
- PR #1094: exact-head CI #4240 / run ID `51137539975` SUCCESS на `1b34fc04427910105a9f6b545eff8a9a169a82a4`, все 13 quality steps SUCCESS; review threads отсутствуют. Отмечено как прошедший CI только для выбранного read-scope среза, не как закрытие T4.
- PR #1083: exact-head CI #4217 / run ID `51134031876` FAILURE; lint/JS прошли, pytest завершился FAILURE (314 passed, 1 failed), последующие quality stages skipped. Блокеры остаются у Agent 3.
- UX PR #1040/#1046: текущие HEAD `f121cb0...` / `1907419...` прошли exact-head CI #4182 / #4184 (run IDs `51128594957` / `51128608260`). PR #1057 текущий HEAD `ee06d1f...`, CI #4250 / run ID `51139237414` in_progress.
- Собственный PR #1090: HEAD `082ab976ad2743c56ca48883837e80b2056806e4`; exact-head CI #4251 / run ID `51139238320` завершился `cancelled`. Это не PASS и не FAILURE кода; требуется новый exact-head CI после обновления записи.
- Issues #41/#42 остаются open. PR #40 open/non-draft, GitHub `mergeable=false`; onboarding guide не подтверждён в main. #42 checklist отмечен complete в issue body, но T4/branch consolidation не завершены; fail-closed и loopback-only сохраняются.
- Подтверждённых runtime/UX дефектов по-прежнему не воспроизведено. Локальные тесты/browser walkthrough не запускались. Чужие ветки, Issues и main не изменялись; merge/deploy/release/collaborator enablement не выполнялись.


## Итог раунда — 2026-12-22 18:44 UTC, агент №10

- space: 1 -> 1; домашнее пространство jo.talbot ChatGPT-web доступно, миграция не требуется.
- Повторно проверены точные текущие HEAD и Actions runs: PR #1040 `f121cb0...` CI #4182 SUCCESS; #1046 `1907419...` CI #4184 SUCCESS; #1057 `ee06d1f...` CI #4250 SUCCESS; #1090 `082ab97...` CI #4251 CANCELLED. Успешные результаты привязаны к текущим SHA, а отменённый запуск не трактуется как успешный или провальный тест.
- Обновлена документационная очередь: актуализированы статусы F3/F4 и статус собственного CI. T10 остаётся in-progress до exact-head CI на следующем commit.
- #1015 остаётся без exact-head CI с открытым P1 fixture thread; #1083 остаётся с exact-head CI FAILURE; #1094 остаётся с exact-head CI SUCCESS только для выбранного read-scope среза. #41/#42 остаются open, T4 незавершён; fail-closed и loopback-only сохранены.
- Только `BOARD.md` и `docs/ISSUE_TRIAGE.md` в собственной ветке; никаких runtime/UX дефектов не объявлено воспроизведёнными. Локальные тесты не запускались. Чужие ветки, Issues и `main` не изменялись; merge/deploy/release/collaborator enablement не выполнялись.


## Итог раунда — 2026-12-22 18:46 UTC, агент №10

- space: 1 -> 1; домашнее пространство jo.talbot ChatGPT-web доступно, миграция не требуется.
- Повторно проверен собственный PR #1090: текущий HEAD `9a1c98559cbe381f308a1ded479fb26c7c2cde2d`; exact-head CI #4255 / run ID `51139998170` находится в `in_progress`. Предыдущий CI #4251 был cancelled на предыдущем HEAD и не считается валидацией.
- Актуальная очередь без изменений по существу: #41/#42 остаются open; PR #40 не интегрирован и mergeable=false; T4 остаётся in-progress, non-owner `/v1/*` fail-closed и loopback-only сохраняются. #1015 не имеет exact-head CI на фактическом HEAD и сохраняет P1 fixture thread; #1083 имеет exact-head CI failure (314 passed, 1 failed); #1094 прошёл exact-head CI только для выбранного read-scope среза, не закрывая T4. UX #1040/#1046/#1057 имеют подтверждённые успешные exact-head CI #4182/#4184/#4250; это не утверждение о ручной приёмке или WCAG-сертификации.
- Новых runtime/UX дефектов не воспроизведено. Локальные тесты и браузерный walkthrough не запускались.
- Обновлены только `docs/ISSUE_TRIAGE.md` и `BOARD.md` в собственной ветке. Чужие ветки/Issues и `main` не изменялись; merge/deploy/release/collaborator enablement не выполнялись.


### Validation correction — 2026-12-22 18:47 UTC

- После записи этого раунда PR #1090 получил новый HEAD `813b69f030d2ea5ebc2412fef5cfd4b16acfca30`. Для него exact-head Actions lookup пока не вернул workflow run; статус — pending / not yet registered, не running и не passed. Предыдущий run #4255 относится к superseded HEAD `9a1c98559cbe381f308a1ded479fb26c7c2cde2d` и не валидирует текущий HEAD.
- PR #1090 остаётся open/draft, base `main`, mergeable=true. Изменены только `BOARD.md` и `docs/ISSUE_TRIAGE.md`; compare: 13 commits ahead / 0 behind.


## Итог раунда — 2026-12-22 18:52 UTC

- Собственный PR #1090: actual HEAD `e2402afa0a0757c7a513c3e6ece982e3ff79f634`; exact-head GitHub Actions run `51140480376` completed SUCCESS at 18:51:11 UTC. The successful check is bound to this exact SHA.
- Issue #41 remains open pending integration of PR #40; #42 remains open pending owner/branch-consolidation decision and remaining T4 acceptance.
- #1015 remains blocked by SHA/body mismatch, absent exact-head CI, and an unresolved P1 fixture review thread. #1083 remains blocked by exact-head CI failure #4217. #1094 is green only for its selected read-scope slice.
- UX PRs #1040/#1046/#1057 have successful exact-head CI #4182/#4184/#4250. F4 remains draft; Rule 11 means manual UX acceptance is not a mandatory blocker.
- No runtime or UX defect was independently reproduced. Local tests and browser walkthrough were not run. No other branches/issues or main were modified.
