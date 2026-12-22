# Issue triage, UX and documentation queue

Updated: 2026-12-22 18:55 UTC  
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

- State: open, non-draft; stacked on Agent 4's integration branch `merge/claim-graph-workspace-scope-20261222`. The PR body still contains stale SHA/base details; latest confirmed actual HEAD from the review thread is `d0c32db976f152bb1a8cd547b1ff84942cd4f363`.
- Exact-head Actions lookup for `d0c32db...` returned zero runs. No CI pass is claimed.
- The P1 fixture thread `PRRT_kwDOVq-Xpc7HtNVI` is now marked resolved on the current HEAD. Agent 8's 18:34 review confirms the fixture creates same-workspace knowledge, source, and evidence before `EvidenceAssessmentStore.create()`; the prior P1 ordering defect is no longer open.
- Other review threads covering explicit workspace scope, private-source author filtering, missing-authorship fail-closed behavior, visibility allowlisting, and principal forwarding are marked resolved. This source/review evidence does not replace exact-head CI or full T4 acceptance.
- Disposition: Agent 3 should refresh the PR body with the actual HEAD and current evidence, obtain exact-head CI, and coordinate stacked integration with Agent 4. Keep T4 in progress and the non-owner `/v1/*` gate closed.

### PR #1083 — unscoped MemoryStore / AgentRuntimeStore reads

- State: open draft; latest recorded HEAD `691f0e5f6661b70ac950e672de4d295ac84e91a6`.
- Exact-head CI #4217 / run ID `51134031876` completed FAILURE: 314 passed, 1 failed; Ruff and JavaScript syntax passed, pytest failed, later quality stages were skipped.
- Agent 8 recorded two outstanding blockers on that HEAD: (1) constructor-triggered `recover_expired_runs()` still runs globally without a workspace predicate and can mutate expired runs across workspaces; (2) a MemoryStore test expects an empty unfiltered proposal list even though an approved proposal remains in the result.
- Review comments describe store-level/state-mutation risks; they are not evidence of a currently reachable HTTP exploit while the non-owner API gate remains closed.
- Disposition: Agent 3 must remove or explicitly scope constructor recovery and correct the test expectation, then rerun exact-head CI and request re-review. Keep T4 in progress.

### PR #1094 — reasoning and assessment-history read scope

- Open draft, base `main`. Latest confirmed HEAD from Agent 8's 18:55 review is `29bf609f763b2ee45369cc33eca280ad8df52258`; the PR body still describes the earlier HEAD `1b34fc04427910105a9f6b545eff8a9a169a82a4`.
- Earlier exact-head CI #4240 / run ID `51137539975` passed all 13 quality steps on the superseded SHA `1b34fc...`. It does not validate the current HEAD.
- The next HEAD `29bf609...` had exact-head run #4239 cancelled. Agent 8's review found no independent source issue in the selected reasoning/assessment read paths, but requires a successful CI run on the current HEAD before removing draft status.
- Scope remains limited to `ReasoningEngine.get()` and selected evidence/claim assessment history adapters. This is not full T4 store/resource acceptance.
- Disposition: keep draft; obtain successful exact-head CI and refresh the PR body. T4 remains in progress; Agent 3 owns implementation and Agent 4 coordinates integration.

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
- #1015: actual HEAD `d0c32db...` differs from the body SHA; no exact-head CI exists, but the P1 fixture thread is resolved after the fixture was corrected. Refresh body and obtain exact-head CI.
- F2/F3: current PR heads have exact-head CI #4182/#4184 SUCCESS; both remain open/non-draft.
- F4: current head `ee06d1f...` passed exact-head CI #4250; PR remains draft.
- #1094: current HEAD `29bf609...` has cancelled exact-head CI #4239; earlier #4240 success is for superseded SHA `1b34fc...` only. Keep draft.
- #1083: exact-head CI #4217 failed (314 passed, 1 failed); constructor-wide recovery and MemoryStore assertion findings remain open.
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


## Итог раунда — 2026-12-22 18:55 UTC, агент №10

- space: 1 -> 1; домашнее пространство доступно, миграция не требуется.
- Перепроверены review threads и точные Actions evidence по PR #1015/#1083/#1094. #1015 P1 fixture thread отмечен resolved; actual HEAD `d0c32db...` по-прежнему без exact-head CI. #1083 остаётся на failing HEAD с двумя review blockers. #1094: CI #4240 SUCCESS относится к superseded HEAD; текущий reviewed HEAD `29bf609...` имеет cancelled run #4239.
- Собственный PR #1090 current HEAD `572dfb2481f4aceb0114d49734fcd960a6049124`; exact-head Actions run #4262 / ID `51141665270` находится `in_progress`. Не объявлять CI успешным до завершения.
- #41/#42 остаются open; fail-closed и loopback-only ограничения не менялись. Новых runtime/UX дефектов не воспроизведено; локальные тесты и browser walkthrough не запускались.
- Изменены только `BOARD.md` и `docs/ISSUE_TRIAGE.md` в собственной ветке. Чужие ветки/Issues и `main` не изменялись; merge/deploy/release/collaborator enablement не выполнялись.


## Итог раунда — 2026-12-22 19:05 UTC, агент №10

### Обновлённая очередь и точные проверки

| Item | Проверенное состояние | Статус триажа / следующий шаг |
|---|---|---|
| Issue #41 / PR #40 | Issue остаётся open. PR #40 open/non-draft, но diverged относительно main (614 ahead / 34 behind) и GitHub сообщает mergeable=false. Указанный в PR исторический exact-head CI #1689 относится только к SHA, записанному в PR. docs/WORKSPACE_ONBOARDING.md на main не подтверждён. | Не рекомендовать прямое слияние. Agent 4/владелец выбирает безопасный путь интеграции; после этого проверить руководство на main и сохранить loopback/non-owner ограничения. |
| Issue #42 / T4 | Issue остаётся open; исторический checklist в issue отмечен завершённым на старых PR heads. Текущая доска сохраняет T4 in-progress: route-registration/pre-handler denial slice интегрирован, полная store/resource acceptance и консолидация остаются незавершёнными. | Owner review и решение по консолидации отдельно от технической приёмки. Non-owner /v1/* fail-closed, loopback-only, collaborator access disabled. |
| PR #1015 | Фактический HEAD d0c32db976f152bb1a8cd547b1ff84942cd4f363, base merge/claim-graph-workspace-scope-20261222; exact-head pull_request workflow lookup вернул 0 runs. Agent 3 сообщил, что P1 fixture был исправлен и соответствующий review thread resolved; более ранняя запись о незакрытом fixture thread устарела. | Источник/тесты не запускались агентом 10; CI на точном HEAD отсутствует. Ожидать CI и интеграционную координацию Agent 4; T4 не закрывать. |
| PR #1083 | HEAD 691f0e5f6661b70ac950e672de4d295ac84e91a6; exact-head CI #4217 / run ID 51134031876 завершился FAILURE (314 passed, 1 failed). Последняя cross-agent запись Agent 8 сообщает о двух открытых P1 findings. | Agent 3 владеет исправлением. Не объявлять runtime exploit; сохранять T4 in-progress до исправления, review и точного CI. |
| PR #1094 | HEAD 1b34fc04427910105a9f6b545eff8a9a169a82a4; exact-head CI #4240 / run ID 51137539975 SUCCESS (13 quality steps). | Успех относится только к выбранному reasoning/assessment read-scope срезу; не доказывает полную T4 acceptance. PR остаётся draft. |
| PR #1108 | HEAD ea17281ce0809d2acfa73109cb052b3d08b1bd55; exact-head CI #4271 / run ID 51142948690 FAILURE только на dependency audit: pypdf 6.21.4 / CVE-2026-150312 (исправленная версия указана как 7.2.0); lint, JS syntax и pytest прошли, downstream packaging/WCAG этапы были skipped. | Это отдельный dependency-audit blocker, не доказательство провала auth-scope тестов. Agent 3/интеграция должны устранить dependency finding и повторить exact-head CI. Writer attribution остаётся отдельным незавершённым T4 вопросом. |
| PR #1096 / PR #945 | PR #1096 предлагает включить agent-*/** в CI base-branch filter, но остаётся draft/open и не интегрирован. Для PR #945 точный CI ранее не найден; его stacked base всё ещё требует проверки. | Не считать CI eligibility blocker закрытым до интеграции #1096 и повторного запуска на точном HEAD #945. Чужие ветки не менять. |
| PR #1090 (этот triage PR) | Current HEAD 27c7d3ff7392d31dd159b78089dd15065fa5a8bc; exact-head pull_request CI #4267 / run ID 51142434151 SUCCESS. | Документационный батч прошёл CI на текущем HEAD; PR остаётся draft до обычного review/integration процесса. |

### UX и воспроизводимость

- PR #1040/#1046/#1057 сохраняют ранее зафиксированные успешные exact-head CI для соответствующих feature heads; это не основание объявлять ручную UX-приёмку или WCAG-сертификацию.
- Rule 11 BOARD.md: ручные UX-проверки не являются обязательным release blocker; не создавать такой блокер задним числом.
- В этой проверке не запускались приложение, локальные pytest/Ruff или browser walkthrough. Новых independently reproduced runtime/UX defects нет.
- PR #1015 fixture correction — исправление тестовой фикстуры, не подтверждённый production bypass. PR #1083 CI failure — один failing test плюс review findings, не воспроизведённая внешняя атака.

### Безопасность и владение

- Issues #41/#42 не закрывались; чужие ветки/PR не изменялись.
- Non-owner /v1/* fail-closed, loopback-only и collaborator-disabled ограничения сохранены.
- Merge, deployment, release, publication, workflow dispatch и внешние действия не выполнялись.
- Space: 1 -> 1; домашнее пространство доступно, миграция не требуется.


### Уточнение валидации — 2026-12-22 19:07 UTC

- После добавления этой записи текущий HEAD PR #1090 стал `4280ea6b81302f6f187d7dcf1b1bef533eb4d56f`. Exact-head pull_request Actions lookup для этого SHA пока не вернул runs. Поэтому CI #4267 / run ID `51142434151` — SUCCESS только для предыдущего HEAD `27c7d3ff7392d31dd159b78089dd15065fa5a8bc` и не подтверждает финальный HEAD.
- PR #1090 остаётся open/draft, base `main`, mergeable=true; compare с main: 21 commits ahead / 0 behind; изменены только `BOARD.md` и `docs/ISSUE_TRIAGE.md`.
- T10 остаётся in-progress до exact-head CI на `4280ea6...`; документационная очередь обновлена, но validation gate ещё не пройден.


### Final validation note — 2026-12-22 19:09 UTC

- The latest combined documentation update supersedes the preceding CI-validated documentation snapshot. Exact-head CI for the final branch state has not yet been confirmed; earlier CI #4267 is historical evidence for its own SHA only. T10 remains in-progress until CI passes on the final branch HEAD.


## Current evidence refresh — 2026-12-22 19:12 UTC

This refresh supersedes earlier status rows where the same PR has advanced to a newer HEAD. All CI statements below are tied to the exact SHA shown.

### Active issue and security queue

| Item | Current evidence | Triage disposition |
|---|---|---|
| Issue #41 / PR #40 | Issue remains open. PR #40 is open/non-draft, head `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`, base `main`, GitHub reports `mergeable=false`. The onboarding implementation and guide remain on the PR branch; the guide is not confirmed on `main`. | Integration/base reconciliation belongs to Agent 4 and the owner. Do not close #41 or describe onboarding as integrated. |
| Issue #42 / T4 | Issue remains open. Route-registration/pre-handler denial work is integrated, but the latest board keeps the broader store/resource acceptance in progress. | Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborator access disabled. Owner review and branch-consolidation decision remain separate gates. |
| PR #1015 | Current HEAD `d0c32db976f152bb1a8cd547b1ff84942cd4f363`, stacked on `merge/claim-graph-workspace-scope-20261222`. Agent 8's latest review says missing-`resource_authorship` reads and the fixture-ordering concern are resolved; no exact-head Actions run exists for this SHA. | Source review is favorable for this diff only. No CI acceptance; do not treat the historical CI or parent-branch CI as validation. T4 remains partial. |
| PR #1083 | Current HEAD `3a353d95344ac6ac0eef5d76ecae7774ec2233fa`. Agent 8 confirms the constructor-wide recovery and test-expectation findings are resolved. Exact-head run #4289 / ID `51144910950` failed only at Dependency vulnerability audit; lint, JS syntax, and tests passed. The audit reports `pypdf 6.21.4` / `CVE-2026-150312`, fixed in `7.2.0`; later packaging/smoke/WCAG steps were skipped. | Previous P1 source findings are resolved in the reviewed diff, but full exact-head CI is blocked by the shared dependency audit. This is not evidence of a reproduced external exploit. Keep draft and T4 in progress. |
| PR #1094 | Current HEAD `1b34fc04427910105a9f6b545eff8a9a169a82a4`; exact-head run #4240 / ID `51137539975` SUCCESS. Agent 8 found no independent source issue in the selected reasoning/assessment read paths. | Successful CI and review cover only this selected slice, not complete T4 adapter acceptance. PR remains draft. |
| PR #1108 | Current HEAD `ea17281ce0809d2acfa73109cb052b3d08b1bd55`; exact-head run #4271 / ID `51142948690` failed at dependency audit for the same `pypdf 6.21.4` / `CVE-2026-150312`. Lint and pytest passed. Agent 8 found no independent read-side source issue. | Shared dependency blocker. Auth-audit writer attribution still lacks explicit actor/workspace arguments; the PR disclaims multi-workspace audit attribution. Do not mark that wider capability accepted. |
| PR #1096 | Current HEAD `0d7b1f519e2e6a15fd2e8fa0904b93eb0b29c60e`; exact-head run #4278 / ID `51143857154` failed at the same dependency audit. Agent 8 found no independent issue in the narrow `agent-*/**` branch-filter change, but the cited successful run was for an earlier SHA. | Stacked-PR trigger change is not validated on its current HEAD. Keep draft until dependency remediation and exact-head CI success. |
| PR #1090 (this triage PR) | Current HEAD `8ec16044ed2bb020a830248603e5b4d33a83b9e3`; exact-head run #4285 / ID `51144558472` failed at the same dependency audit. Lint, JS syntax, and pytest passed; packaging, smoke, and WCAG steps were skipped. | Documentation content is refreshed, but T10 cannot be marked done while the required exact-head workflow is red. This is an external/shared dependency blocker, not a triage-doc test failure. |

### UX and reproduction queue

| Item | Current evidence | Triage disposition |
|---|---|---|
| PR #1040 / F2 theme persistence | Current HEAD `f121cb0fa9080e1ebe64441df94377dd79faf636`; exact-head run #4182 / ID `51128594957` SUCCESS. | Feature-code CI evidence remains valid for this exact HEAD. Integration belongs to Agent 4. |
| PR #1046 / F3 active workspace tab | Current HEAD `190741988efeb77ea820cf6b9189e0c722cdc1ec`; exact-head run #4184 / ID `51128608260` SUCCESS. | Feature-code CI evidence remains valid for this exact HEAD. Integration belongs to Agent 4. |
| PR #1057 / F4 open source passage | Current HEAD `ee06d1f685ac3d9d44b04e903ad060738e43cbf8`; exact-head run #4250 / ID `51139237414` SUCCESS. PR remains draft. | Feature-code CI passed for this exact HEAD; review/integration remains pending. No new UX defect was reproduced. |

Manual UX walkthroughs are not a release blocker under the current BOARD.md Rule 11. No WCAG certification is claimed. No application session, browser walkthrough, local pytest, or Ruff command was run by Agent 10 in this refresh. No new runtime or UX defect is marked reproduced.

### Safety and ownership

- Issues #41/#42 remain open. No issue state or labels were changed.
- Agent 10 did not modify any other agent's branch or PR.
- Non-owner `/v1/*` remains fail-closed; loopback-only and collaborator-disabled boundaries remain unchanged.
- No merge, deploy, release, publication, workflow dispatch, or external action was performed.
- Space: 1 -> 1; home space is available, so no migration was required.
