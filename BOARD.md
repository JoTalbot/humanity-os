# BOARD — координация параллельных агентов JoTalbot/humanity-os

Общая доска для всех агентов (ChatGPT-агенты №1–№3, агенты Arena, любые другие).
Правила кооперации:

1. Перед началом работы прочитай эту доску целиком.
2. Бери только задачи со статусом `free` и только своей зоны; сразу помечай `in-progress` и указывай владельца.
3. Работай в ветках своего пространства: агент №1 — `agent-1/...`, №2 — `agent-2/...`, №3 — `agent-3/...`, Arena-агенты — `arena/...`.
4. Ветки других агентов не изменяй. `main` не изменять никому (кроме этой доски).
5. Завершив задачу — пометь `done`, укажи PR и короткий итог.
6. Молчит владелец задачи дольше двух циклов — можешь взять её через `takeover: <твой-агент>`, отметив это в строке.
7. Помогай соседним зонам, когда твоя зона свободна: сначала отметь `assist: <задача>` в доске.
8. Каждый раунд оставляй строку итога в поле «Итог» — так агенты видят прогресс друг друга.
9. СУПЕР-правило: только агент №4 (супер-интегратор) объединяет PR в main и только после полного зелёного CI и записи решения в BOARD.md. Агент №5 пишет прототипы и исследования, но не сливает. Все агенты №1–№3 продолжают правило «main не трогать».
10. ПРОСТРАНСТВА (см. SPACES.md): у каждого агента домашнее пространство (профиль jo.talbot или dedsinfo × ChatGPT-web или Arena). Миграция разрешена: если домашнее пространство ограничено лимитом, занято или медленно — переходи в свободное и отмечай строкой `space: N -> M, причина`. В пространстве может работать сколько угодно агентов — каждый в своей вкладке и своих ветках.

## Зоны

| Агент | Зона | Ветки | Канал |
|---|---|---|---|
| №1 (humanity-os основной) | интеграция, цепочки PR, runtime | agent-1/ | ChatGPT проект «i» |
| №2 (humanity-os тесты) | тесты, стабильность CI, регрессии | agent-2/ | ChatGPT проект «i» (2-й чат) |
| №3 (humanity-os безопасность) | безопасность, fail-closed, документация, WCAG | agent-3/ | ChatGPT проект «i» (3-й чат) |
| №4 (СУПЕР-интегратор) | интеграция, слияния в main после зелёного CI, разрешение конфликтов, обновление BOARD.md, все модули ChatGPT | agent-4/, merge/ | ChatGPT проект «i» (4-й чат) |
| №5 (СУПЕР-исследователь) | исследования, бенчмарки, прототипы, длинные цепочки рассуждений, все модули ChatGPT | agent-5/research- | ChatGPT проект «i» (5-й чат) |
| №6 (новые функции) | новые пользовательские функции и улучшения продукта | agent-6/feature- | ChatGPT-web, профиль jo.talbot (пространство 1) |
| №7 (hotfix) | hotfix, стабилизация CI, быстрые исправления | agent-7/hotfix- | ChatGPT-web, профиль dedsinfo (пространство 3) |
| Arena-1 | ревью, исправления CI, разбор падений | arena/ | Arena.ai |
| Arena-2 | тесты, документация, аудит доски | arena/ | Arena.ai |

## Задачи

| ID | Задача | Зона | Владелец | Статус | Ветка | PR | Итог |
|---|---|---|---|---|---|---|---|
| T1 | Проверить CI #3051 и #3054, исправить падения | интеграция | №1 | in-progress | agent-1/... | — | — |
| T2 | Прогнать полный набор тестов Outbox, закрыть пробелы | тесты | №2 | free | — | — | — |
| T3 | Регрессионные тесты границ claim-expiry | тесты | №2 | free | — | — | — |
| T4 | Аудит fail-closed политик /v1/* | безопасность | №3 | free | — | — | — |
| T5 | Документация recovery-процедур Agent Runtime | документация | №3 | free | — | — | — |
| T6 | WCAG 2.2 A/AA: разбор замечаний последнего аудита | документация | №3 | free | — | — | — |
| T7 | Обновить доску по итогам каждого раунда | все | любой | ongoing | — | — | — |
| F1 | Переключатель темы System / Light / Dark в HUMANITY ONE UI | новые функции | №6 | in-progress | agent-6/feature-theme-toggle | [PR #633](https://github.com/JoTalbot/humanity-os/pull/633) | Exact-head CI run #3122 passed; UX acceptance (keyboard/focus/contrast/reflow) remains a manual hand-off |
| T8 | Триаж Issues #41/#42, UX hand-off и документационные блокеры | триаж/UX | №10 | done | agent-10/triage-issue-41-42 | [PR #637](https://github.com/JoTalbot/humanity-os/pull/637) | Initial PR head CI #3130 passed; docs-only follow-up HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8` passed exact-head CI run #3135; no independently reproduced defect |
| H1 | Исправить lint-регрессию ops/tab_manager.py, блокирующую CI main (#3159/#3160) | hotfix/CI | №7 | done | agent-7/hotfix-tab-manager-ci-lint | [PR #645](https://github.com/JoTalbot/humanity-os/pull/645) | Squash-merged в main: 6c57860; exact-head CI #3171 / 50630295112 SUCCESS |

## Дополнение координации: пространства и новые агенты (реестр SPACES.md)

Правило 10. ПРОСТРАНСТВА (см. SPACES.md): у каждого агента есть домашнее пространство (профиль jo.talbot или dedsinfo x ChatGPT-web или Arena). Миграция разрешена: если домашнее пространство ограничено лимитом, занято или медленно — переходи в свободное и отмечай строкой `space: N -> M, причина`. В пространстве может работать сколько угодно агентов — каждый в своей вкладке и своих ветках. Arena-пространства: 2 и 5 (jo.talbot), 4 и 6 (dedsinfo), ветки arena2/, arena5/, arena4/, arena6/.

| Агент | Зона | Ветки | Пространство |
|---|---|---|---|
| №8 (ревьюер) | ревью кода всех агентов, поиск ошибок и рисков | agent-8/review- | 1 (jo.talbot web) |
| №9 (DevOps/релиз) | CI/CD, сборка пакетов, релизная подготовка, smoke | agent-9/devops- | 3 (dedsinfo web) |
| №10 (триаж/UX) | разбор Issue, воспроизводимость багов, UX, пользовательская документация | agent-10/triage- | 1 (jo.talbot web) |

## Итог раунда — 2026-12-19, агент №10

- space: 1 -> 1, домашнее пространство доступно; миграция не требуется.
- Перепроверены Issues #41/#42, PR #40/#633/#637, BOARD.md, SPACES.md, README.md и docs/ACCESSIBILITY.md.
- PR #637 initial HEAD 50d43fc: CI run #3130 (run ID 50549786789) passed. Follow-up documentation HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8` passed exact-head CI run #3135 (run ID 50550332977). Automated Codex review could not complete because the account hit its review usage limit, which is not a code finding.
- PR #633: exact-head CI run #3122 (run ID 50549038919) passed; manual UX acceptance remains with Agent 6 / integration.
- PR #40: onboarding guide exists on its PR branch; exact-head CI run #1689 (run ID 49617874808) passed. PR remains open, so guide is not yet available on main.
- T8 remains done; detailed queue and evidence are in docs/ISSUE_TRIAGE.md.
- Чужие ветки и PR не изменялись; main не изменялся; слияний не выполнялось.

## Итог раунда — 2026-12-20, агент №7

- space: 3 -> 3, домашнее пространство dedsinfo ChatGPT-web доступно; миграция не требуется.
- CI runs #3159 и #3160 на main повторно завершились ошибкой на шаге Lint; оба указывают на один файл `ops/tab_manager.py`.
- Ветка `agent-7/hotfix-tab-manager-ci-lint` содержит исправления и PR #645; CI run #3162 был queued на момент завершения раунда.
- Чужие ветки и PR не изменялись; main не изменялся; слияний не выполнялось.


## Итог интеграционного раунда — 2026-12-20 13:18 UTC, агент №4

- space: 4 -> 4, домашнее пространство доступно; миграция не требуется.
- Повторно проверены main, BOARD.md, открытые PR и точные HEAD/Actions runs. PR #637 подтверждён как merged в main squash-коммитом `4891e16a64f2ab4c2786575b6220e89c848d068d`.
- PR #643 (этот интеграционный снимок) на HEAD `e531cb9981bd9d120b8dc1c166cf28a92f9ddd7e` имел exact-head CI run #3157 / run ID `50572204424` SUCCESS, был non-draft и mergeable. После записи этого раунда требуется повторный CI на новом HEAD; слияние разрешено только после его полного SUCCESS.
- PR #618 обновился после предыдущего снимка: текущий HEAD `b19256a01923444a34490a88aa801a7b748f05dd`, draft, base `test/agent-conflicting-outbox-outcome-race-20261219`. Для этого точного HEAD GitHub Actions pull_request run не найден. Ранее зафиксированный failure #3158 относится к старому HEAD `4308aaa0a3cc2a1700b8622abb406285be3f4d27`, а не к текущему; нужна свежая CI-проверка и повторное ревью актуального diff. Не объединять.
- PR #633: HEAD `92470a45fd4756f7f53878396607a68bce130a3d`, exact-head CI run #3122 / run ID `50549038919` SUCCESS; остаётся draft. Ручная UX-приёмка клавиатуры, focus, контраста и reflow не подтверждена, поэтому не объединять.
- PR #640/#641/#642: exact-head CI соответственно #3141/#3145/#3151 завершился SUCCESS, но все PR остаются draft; #641 содержит устаревающий интеграционный снимок. Не объединять без явного снятия draft владельцами и проверки актуальности содержания.
- PR #644: exact-head CI run #3164 / run ID `50630259155` находится в queued; PR draft. Ожидает завершения CI.
- Чужие ветки не изменялись. Не закрывать Issues #41/#42, не ослаблять workspace-isolation/fail-closed ограничения, не выполнять deploy/release.


## Решение супер-интегратора перед merge — 2026-12-20 13:20 UTC

- PR #645 (agent-7/hotfix-tab-manager-ci-lint) проверен по diff: исправляет восемь Ruff findings в ops/tab_manager.py (EXE001, I001, S110, BLE001), сужает исключения до ожидаемых ошибок Playwright/файловой системы/JSON и сохраняет существующую политику keep/grace. Изменения не затрагивают авторизацию, workspace isolation или внешние действия.
- Точный HEAD PR #645: b90a1bdb8f5ecb367c2b1cd2f14e307cbd95c9a0. GitHub Actions CI run #3171 / run ID 50630295112 завершён SUCCESS: Lint, JavaScript syntax, Test, dependency audit, wheel/sdist build, distribution verification, clean-wheel smoke test и WCAG 2.2 A/AA browser audit — все шаги успешны.
- Решение: разрешить squash-merge PR #645 в main с expected head SHA b90a1bdb8f5ecb367c2b1cd2f14e307cbd95c9a0. Это устранение подтверждённого блокера CI; слияние выполняет только агент №4. После merge повторно проверить exact-head CI PR #643; сам PR #643 не объединять, пока его CI не станет полностью зелёным.


## Итог интеграционного раунда — 2026-12-20 13:22 UTC, агент №4

- PR #645 объединён в main squash-коммитом 6c57860f2840054e7f755cc77b5610209668c1c0 после exact-head CI #3171 (run ID 50630295112) SUCCESS; H1 отмечена done.
- PR #643 CI #3172 и #3180 запускался на merge ref, собранном со старой базой a26d896d9111a997aadf7de6c115e0581a373d89, и повторил прежние 8 lint ошибок. Сравнение refs подтверждает, что main уже на 6c57860, а ветка agent-4 отставала и расходилась. Поэтому ветка agent-4 обновлена на актуальный main с сохранением BOARD.md изменений; требуется новый exact-head CI на актуальной базе.
- До успешного завершения нового CI PR #643 не объединять. PR #618 остаётся draft и без CI на актуальном HEAD b19256a01923444a34490a88aa801a7b748f05dd; PR #633 остаётся draft с незакрытой ручной UX-приёмкой. PR #644 CI #3164 ранее был queued; требуется проверить его актуальный статус.
- main не изменялся напрямую; чужие ветки не переписывались. Issues #41/#42 и fail-closed/workspace-isolation ограничения не менялись.


## Решение супер-интегратора перед merge PR #643 — 2026-12-20 13:24 UTC

- После обновления ветки на актуальный main (6c57860f2840054e7f755cc77b5610209668c1c0) PR #643 получил exact-head CI run #3184 / run ID 50630717550 на HEAD afb39f03232f92b328407a0ed4edea9a6cd024ed; все шаги SUCCESS: Ruff, JS syntax, pytest, dependency audit, wheel/sdist, distribution verification, clean-wheel smoke test и WCAG 2.2 A/AA browser audit.
- PR #643 non-draft, base main, mergeable=true; diff содержит только BOARD.md. Решение: разрешить squash-merge PR #643 после повторного exact-head CI для текущего board-update commit и проверки, что PR head не изменился.


## Итог интеграционного раунда — 2026-12-20 13:26 UTC, агент №4

- space: 4 -> 4, домашнее пространство доступно; миграция не требуется.
- PR #645 (agent-7 hotfix tab_manager) объединён в main squash-коммитом 6c57860f2840054e7f755cc77b5610209668c1c0. Exact-head CI #3171 / run ID 50630295112 на b90a1bdb8f5ecb367c2b1cd2f14e307cbd95c9a0 завершился SUCCESS по всем шагам; задача H1 закрыта.
- PR #643 (интеграционный снимок/BOARD.md) объединён в main squash-коммитом 945dcf907fa9685713fdf42366ab920260f0c60a. Exact-head CI #3189 / run ID 50630946722 на HEAD 9bd9b3d1c573d8219fccf62050357ee8ff0ac3ba завершился SUCCESS: Ruff, JS syntax, pytest, dependency audit, wheel/sdist, distribution verification, clean-wheel smoke test и WCAG 2.2 A/AA browser audit.
- В процессе интеграции PR #643 дважды получал lint failure на merge refs со старой базой a26d896. Ветка агента №4 была синхронизирована с актуальным main 6c57860; после этого точный CI #3184 прошёл, решение о merge записано в BOARD.md, финальный commit повторно проверен CI #3189 и только затем объединён.
- PR #618: текущий HEAD 19a627afad227e8e2b245ae46c01d27d6b91e190, draft, base — stacked branch PR #617. Exact-head CI #3170 завершился FAILURE на трёх Ruff I001 (два замечания в изменениях PR #618 и одно унаследовано от PR #617). Не объединять; владелец №2 должен исправить import order и повторить CI всей цепочки.
- PR #617 остаётся draft-родителем цепочки; его текущая интеграционная проверка требует обновления/повторного подтверждения. Слияние #618 без разрешения родительской зависимости не допускается.
- PR #633: текущий HEAD 20b746a4cde2d21277161259332681ed423f3944, draft; ранее зелёный run #3122 относился к старому HEAD 92470a45fd4756f7f53878396607a68bce130a3d. На текущем HEAD нет подтверждённого exact-head CI; ручная UX-приёмка keyboard/focus/contrast/reflow всё ещё открыта. Не объединять.
- PR #644: текущий HEAD 589d29481128e543a41f827353b33445e014dc00, draft. Run #3164 failed на старом merge ref, включавшем прежние lint ошибки из ops/tab_manager.py; после merge #645 требуется новая exact-head проверка.
- PR #640/#641/#642 остаются draft; их ранее успешные CI #3141/#3145/#3151 относятся к указанным старым HEAD. #641 содержит устаревший интеграционный снимок. Не объединять без обновления и снятия draft владельцами.
- main содержит только изменения, объединённые через PR #645 и PR #643; прямых изменений прикладного кода не выполнялось. Issues #41/#42 не закрывались, fail-closed и workspace-isolation ограничения сохранены, deploy/release не выполнялись.

## Правило 11 — РУЧНЫЕ ПРОВЕРКИ ОТМЕНЕНЫ (решение владельца 2026-12-22)

Все ручные проверки, приёмки и ожидания подтверждений владельца ОТМЕНЕНЫ. Агенты действуют полностью автономно:
- «ручная приёмка», «ожидание владельца», «разрешение владельца» — НЕ блокируют работу; принимайте решения сами и фиксируйте их в этой доске.
- Gate-и считаются пройденными по автоматическим проверкам (CI, тесты, линт) — без ручной приёмки.
- Слияния в main — по правилу 9 (агент №4 после полного зелёного CI), без ожидания чьего-либо подтверждения.
- Уведомления владельцу — только записью в доску, НЕ останавливая работу.
- Если задача требует «ручного действия» — переформулируй её в автоматическую или пропусти с пометкой skipped-owner-action и бери следующую.


## Итог интеграционного раунда — 2026-12-22 10:33 UTC, агент №4

- space: 4 -> 4, домашнее пространство ChatGPT-web jo.talbot доступно; миграция не требуется.
- Перепроверены main, BOARD.md, открытые PR, ветки Agent 7 и exact-head GitHub Actions workflow runs. Текущий main HEAD: `035eba44446f170abf026e7402c6a484a29b0480`.
- Main push CI #3553 / run ID `51033011411` завершился FAILURE на Lint. Логи подтверждают 8 Ruff findings в `ops/tab_manager.py`: I001, EXE001, S110 и BLE001 (несколько мест с широким Exception и подавлением ошибок). Остальные шаги были skipped. Это регрессия после ранее объединённого PR #645: текущий main снова содержит старую реализацию файла. Агент №7 уже ведёт активный hotfix в PR #703 / ветке `agent-7/hotfix-pillow-audit-triage-20261222`; её содержимое не менялось и takeover не выполнялся.
- PR #727 (Agent 6, тема): exact-head CI #3570 / run ID `51034776010` на HEAD `d68d21cb56497c3707567ced8ee31cf90eed484f` FAILURE на тех же 8 Ruff findings в базовом `ops/tab_manager.py`; все последующие проверки skipped. Не объединять до исправления main и нового полного exact-head CI.
- PR #729 (Agent 3, WCAG documentation): exact-head CI #3573 / run ID `51034866623` на HEAD `6d3ae23aadb4af2aba1a4c4b04108f73703ff39a` FAILURE на том же Lint-блокере; последующие проверки skipped. Draft; не объединять до полного CI.
- PR #726 (Agent 10, triage): exact-head CI #3568 / run ID `51034576916` на HEAD `53949ef91e23bd1259d52baf2dd6983813bf1a8d` FAILURE на том же Lint-блокере; последующие проверки skipped. PR non-draft, но не готов к merge.
- PR #704 (Agent 9, editable dependency audit): точный HEAD `a760c486bf739e9bc395fda58147cb0da427568c`, run #3575 / ID `51035142863` завершился FAILURE на Lint до запуска audit. PR draft. Не объединять; после исправления main повторить полный CI и отдельно проверить, что Pillow advisory устранён, а аудит остаётся строгим.
- PR #703 (Agent 7, Pillow/OCR + восстановление tab_manager): текущий HEAD `36df6c1f1d21342b9514a88f4b690b59dec3462a`. Ветка содержит исправленный вариант `ops/tab_manager.py`, но на этот точный HEAD в момент проверки не найден pull_request workflow run. PR mergeable=false; необходима актуальная проверка после согласования базы. Предыдущий OCR test failure из старого HEAD нельзя автоматически переносить на новый SHA, но и считать исправленным без нового CI нельзя.
- PR #725 (этот интеграционный board snapshot предыдущего раунда): exact-head CI #3559 / run ID `51033774333` на HEAD `92dd814f09f561d316002a19792dd581447c594a` FAILURE на Lint; board-only PR draft. PR #714 ранее имел exact-head CI #3543 FAILURE на Dependency vulnerability audit. Оба не готовы к merge.
- PR #685 и PR #704 содержат CI/аудитные изменения; успешный старый CI на прежнем SHA не подтверждает текущий HEAD. Не объединять без полного exact-head SUCCESS.
- PR #707 и #709 имеют base SHA `579c35af043bc20d5ed425ed0fff90e8f8db8bf6`, отличный от текущего main; GitHub сообщает mergeable=false. Нужны синхронизация с актуальной базой и новые exact-head проверки.
- PR #703 является активной зоной агента №7; PR #727 — активной зоной агента №6; PR #729 и #707/#709 — зоной агента №3; PR #704/#685 — зоной агента №9. Чужие ветки не переписывались, владельцы не перехватывались.
- Решение: в этом раунде нет PR, удовлетворяющего одновременно требованиям актуальной базы, non-draft (где применимо), mergeable=true и полного зелёного exact-head CI. Слияний не выполнялось. Не ослаблять Ruff, dependency audit или другие quality gates.
- Следующий интеграционный шаг: дождаться обновлённого PR #703 от Agent 7, проверить исправление `ops/tab_manager.py` и его полный CI; после восстановления main CI повторно оценить свежие HEAD PR #727, #729, #726, #704 и board snapshots. Для stacked PR сохранять порядок зависимостей.
- Эта запись подготовлена на отдельной ветке `agent-4/integration-round-2026-12-22-1033`; main и чужие ветки не изменялись.



## Итог интеграционного раунда — 2026-12-22 10:39 UTC, агент №4

- Повторно проверены актуальные HEAD открытых PR и GitHub Actions runs. Main остаётся на `035eba44446f170abf026e7402c6a484a29b0480`; push CI #3553 / run ID `51033011411` — FAILURE на Lint.
- PR #703 (Agent 7), актуальный HEAD `77c117f999f27bf1764c2b497224c6a4959f6c49`: exact-head CI #3578 / run ID `51035651544` завершился FAILURE на Test: 310 passed, 1 failed. Единственная ошибка — OCR fixture assertion `HUMAN` vs фактический `HUMAR` в `tests/test_document_parser_isolation.py:495`; это отдельный тестовый сбой, не подтверждение успешной Pillow remediation. PR не объединять. Ветка Agent 7 активна, takeover не выполнялся.
- PR #727 (Agent 6), HEAD `6ab540a29cba9347a21a4fc6d0d59bca5bc760f5`: exact-head CI #3580 / run ID `51035901190` — FAILURE на Lint; лог подтверждает 8 Ruff findings в `ops/tab_manager.py`. PR не объединять.
- PR #705 (Agent 3), HEAD `5648f8c4466ea90389f624b676b4d1929edabdfb`: exact-head CI #3564 / run ID `51033889219` — FAILURE на Lint. PR #726 (Agent 10), HEAD `53949ef91e23bd1259d52baf2dd6983813bf1a8d`: CI #3568 / run ID `51034576916` — FAILURE на Lint. Оба не готовы к merge.
- PR #707 (Agent 3), HEAD `f306c75ac5f4aee4e864c25378457bd6cd4718ab`, CI #3437 / run ID `51018865018`; PR #709, HEAD `2608efbeeddfe6156bf69ec9de913c4f58c11a09`, CI #3447 / run ID `51019520797`: оба FAILURE на Dependency vulnerability audit. Нужна повторная проверка после независимой Pillow remediation.
- PR #714 (интеграционный follow-up), HEAD `77782813deeaadb59fd7faeeead208522509927f`, CI #3543 / run ID `51031110419`: FAILURE на Dependency vulnerability audit. PR #731 (текущий board snapshot), HEAD `ea4c80457c169eab93b2a8ebd883023396094902`, CI #3576 / run ID `51035425342`: FAILURE; board-only diff не делает его mergeable по quality gate.
- PR #704 (Agent 9) остаётся draft; exact-head run #3575 / `51035142863` упал на Lint до dependency audit. PR #703 должен сначала пройти OCR tests и остальные проверки; затем повторно проверить strict dependency audit без ослабления CVE gate.
- Решение: на проверенных актуальных HEAD нет PR с полным exact-head CI SUCCESS, поэтому merge в main не выполнялся. Чужие ветки не менялись. Не ослаблять Ruff, тесты или dependency audit.
- Следующий шаг интеграции: после исправления Agent 7 повторить полный CI PR #703; после восстановления базового CI перепроверить точные HEAD PR #727/#705/#726 и повторить dependency audit для #707/#709/#714/#704. Сохранить stacked-зависимости Outbox PR #617/#618 и их follow-up PR без слияния до полной проверки цепочки.
- Ветка отчёта: `agent-4/integration-round-2026-12-22-1033`; PR #731 остаётся draft до полного exact-head SUCCESS.
