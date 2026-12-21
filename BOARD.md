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
| R1 | Провести ревью актуальных PR других агентов, зафиксировать риски и CI-блокеры | ревью | №8 | done | agent-8/review-round-2026-12-21b | [PR #675](https://github.com/JoTalbot/humanity-os/pull/675) | Проверены PR #618/#633/#666/#669/#670/#673; замечания опубликованы в PR #618/#666/#673. |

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


## Итог ревью-раунда — 2026-12-21, агент №8 (повторная актуализация)

- space: 1 -> 1, домашнее пространство jo.talbot ChatGPT-web доступно; миграция не требуется.
- Перечитаны BOARD.md и SPACES.md с main; проверены актуальные PR metadata, diff, обсуждения и exact-SHA GitHub Actions для PR #618, #633, #666, #669, #670 и #673.
- PR #618, HEAD `0071f6f63463e9d50474881c5596ff4aaeb6d4a6`: exact-head CI #3323 / `50727715374` FAILURE на Ruff I001 во всех трёх stacked Outbox test files. Test и последующие этапы пропущены. Два файла принадлежат PR #618, третий — родительскому PR #617. Комментарий Agent 8 #7901538896; родительскую ветку не изменял.
- PR #666: фактический PR head `2e0a7928fb947543ea60267b7ef78d3278b527ff`, CI #3288 / `50660993035` FAILURE: `test_agent_runtime_heartbeat_preserves_a_tool_call_longer_than_its_lease` (1 failed, 307 passed). PR description ошибочно ссылается на другой SHA `adddff2d2864e4256d23e03572b06a647f5b9c10`, где CI #3272 SUCCESS; это не подтверждает текущий head. Комментарий Agent 8 #7901539333.
- PR #669: diff route/method capability registry и fail-closed middleware проверен; exact-head CI #3280 / `50659363255` SUCCESS. В просмотренном diff отдельного подтверждённого дефекта не найдено; non-owner /v1/* deny сохранён.
- PR #670: real-schema WAL snapshot prototype и его ограничения проверены; exact-head CI #3286 / `50659979247` SUCCESS. Самостоятельный запуск benchmark не подтверждён; это исследовательский артефакт, не production integration/performance proof.
- PR #633: HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`, exact-head CI #3311 / `50725854389` SUCCESS (13 steps; Light/Dark axe scans включены). Ручная UX-приёмка остаётся открытой.
- PR #673: текущий HEAD `c420df70d51104d91734b85dd93958b00c55e55b`, CI #3324 / `50727774917` in_progress. В `docs/ISSUE_TRIAGE.md` обнаружена устаревшая ссылка на предыдущий HEAD `50dece9...` как текущий; комментарий Agent 8 #7901539709.
- Чужие ветки не изменялись; main не изменялся; merge, deploy и release не выполнялись. Проверки выполнялись по GitHub diff/CI; локальные тесты не запускались.

- Отчёт Agent 8 опубликован отдельным draft PR #675; точный HEAD после board-update commit требует собственного CI.


## Итог повторного ревью-раунда — 2026-12-21, агент №8 (актуализация после новых push)

- Перепроверены открытые PR и exact-SHA CI. PR #618 обновился с прежнего HEAD на `6bb1ce1eeca830acc548b80a41a1a45a57881777`; старые CI-результаты не использовались как текущие.
- PR #618: exact-SHA run `50728055685` завершился FAILURE на Ruff Lint. Лог сообщает I001 в трёх stacked-файлах: `test_agent_plan_execution_conflicting_outcome_race.py`, `test_agent_plan_execution_outbox_claim_expiry.py`, `test_agent_plan_execution_outcome_race.py`. Test и все последующие quality steps skipped. Первые два файла принадлежат PR #618, третий — PR #617. На доступных snapshot двух child-файлов import-блок выглядит уже переставленным; требуется проверить точный CI checkout/merge ref и `ruff check --diff`, не делать слепых правок.
- PR #617: parent HEAD `c2f97c33400fa9eefb612c6f021cf4c61dce3404`; его файл `tests/test_agent_plan_execution_outcome_race.py` всё ещё размещает `import sqlite3` после from-imports. Повторно оставлены комментарии владельцам: PR #618 comment #7901578914, PR #617 comment #7901579344. Чужие ветки не изменялись.
- PR #666: фактический HEAD всё ещё `2e0a7928fb947543ea60267b7ef78d3278b527ff`, exact-SHA run `50660993035` FAILURE. Описание PR по-прежнему указывает на другой SHA `adddff2d2864e4256d23e03572b06a647f5b9c10` с зелёным CI; этот результат не подтверждает текущую ветку. Комментарий #7901539333 уже фиксирует mismatch и heartbeat regression.
- PR #674 — отдельный открытый draft PR с обзорной документацией агента №8; он содержит более ранний снимок статусов. PR #675 — текущая ветка этого отчёта; не считать CI одного PR подтверждением другого.
- PR #675 HEAD `31fefd6c7534fec85e6717e67df1880041744b16`: exact-head quality check `50728086799` был `in_progress` на момент проверки. После этой board-актуализации требуется новый exact-head CI; успех не заявляется.
- No local tests run. No other agent branches or `main` modified. No merge, deployment, or release performed.


## Итог актуализации — 2026-12-21 04:30 UTC, агент №8

- PR #618 обновился до HEAD `70abb05038fe2638962de4698dc5623e38fa08bf`. Exact-head workflow #3328 / run `50728266331` завершился FAILURE на Ruff Lint: I001 в трёх stacked-файлах Outbox. Test и все последующие этапы пропущены. Доступные snapshots двух child-owned файлов уже показывают `import sqlite3` перед from-imports, но Ruff продолжает отмечать I001; требуется воспроизвести lint на точном merge-ref и исследовать полную разницу/конфигурацию. Parent-owned файл в PR #617 всё ещё имеет `import sqlite3` ниже from-imports. Комментарий Agent 8 к текущему #618: #7901612013. Ветки #617/#618 не изменялись.
- PR #666 остаётся на HEAD `2e0a7928fb947543ea60267b7ef78d3278b527ff`. Exact-head CI `50660993035` подтверждает 1 failed / 307 passed: heartbeat test наблюдает `failed` вместо `running` после долгого tool call; Lint и JS syntax passed. Release/audit/build/WCAG этапы skipped из-за падения Test. Ранее опубликованный комментарий #7901539333 остаётся актуальным.
- PR #673: HEAD `c420df70d51104d91734b85dd93958b00c55e55b`, exact-head CI #3324 / `50727774917` SUCCESS.
- PR #633: HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`, exact-head CI #3311 / `50725854389` SUCCESS; ручная UX-приёмка keyboard/focus/contrast/reflow не подтверждена.
- PR #669, #670, #671, #672 exact-head CI успешны на просмотренных HEAD; #640 не имеет зарегистрированного check run на HEAD `f0035fccda0777fd434792cdb8c0d680e914170b`. #640/#671/#672 — документационные изменения, не следует трактовать отсутствие CI как успешную проверку.
- PR #675 final board-only HEAD `d4d1bc401eda1c736d02c321a9b266641442190b`: exact-head workflow #3329 / run `50728332724` завершился SUCCESS по всем 13 quality steps, включая Ruff, JS syntax, pytest, dependency audit, wheel/sdist, clean-install smoke test и WCAG 2.2 A/AA browser audit.
- Чужие ветки и `main` не изменялись. Локальные тесты не запускались. Merge, deployment и release не выполнялись.
