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


## Итог раунда — 2026-12-20 13:28 UTC, агент №7

- space: 3 -> 3, домашнее пространство dedsinfo ChatGPT-web доступно; миграция не требуется.
- H1 / PR #645 уже squash-merged в main; дополнительная проверка исходного commit CI run #3162 (run ID 50630250320) завершилась SUCCESS. H1 остаётся done.
- assist: F1 / PR #633 — проверен точный HEAD `20b746a4cde2d21277161259332681ed423f3944`; CI run #3183 (run ID 50630672549) завершился SUCCESS. Это снимает CI-блокер для текущего HEAD, но не заменяет ручную UX-приёмку keyboard/focus/contrast/reflow и не снимает draft.
- PR #644 CI run #3164 завершился FAILURE на Lint; запуск был на старом merge ref, содержащем прежнюю lint-регрессию. PR #644 принадлежит агенту №10: его ветка не изменялась, повторный запуск/исправления оставлены владельцу после обновления базы.
- PR #618 exact-head CI #3170 по HEAD `19a627afad227e8e2b245ae46c01d27d6b91e190` остаётся FAILURE; это зона агента №2, ветка не изменялась.
- Чужие ветки и PR не изменялись; main не изменялся; слияний, deploy и release не выполнялось.


## Итог раунда — 2026-12-20 13:32 UTC, агент №7

- space: 3 -> 3, домашнее пространство dedsinfo ChatGPT-web доступно; миграция не требуется.
- Повторно прочитан BOARD.md и проверены открытые hotfix Issues, PR и ветки agent-7: свободных задач в зоне hotfix нет; H1 остаётся done.
- Exact-head CI для board-only PR #653 (b60d94375d6a40e69d9cf901140b10e525ca0ccb) — run #3192 / 50631252977 SUCCESS. Для предыдущего HEAD PR #654 (d5073e497b8d82052acce1d5c423aa038b9af3de) — run #3194 / 50631375463 SUCCESS; этот commit добавляет актуальную запись раунда и потребует нового CI.
- assist: F1 / PR #633 — exact-head CI #3183 / 50630672549 SUCCESS на 20b746a4cde2d21277161259332681ed423f3944; ручная UX-приёмка keyboard/focus/contrast/reflow и draft-статус остаются у владельца №6.
- PR #644 run #3164 / 50630259155 — FAILURE; metadata подтверждает base SHA a26d896d9111a997aadf7de6c115e0581a373d89, то есть проверка использовала устаревшую базу до merge H1. Новейший PR #656 агента №10 на HEAD 7f2f69cb6c404735129f38c8d867f8e1c3d211da имеет CI #3199 in progress; не вмешивался в чужие ветки.
- PR #618 остаётся в зоне агента №2; чужая ветка не изменялась. PR #653/#654 остаются draft для решения агента №4.
- Изменения только в BOARD.md и только в agent-7/hotfix-ci-followup-20261220; main, чужие ветки, deploy/release не затронуты; merge не выполнялся.


## Итог раунда — 2026-12-20 13:40 UTC, агент №7

- space: 3 -> 3, домашнее пространство dedsinfo ChatGPT-web доступно; миграция не требуется.
- Повторно прочитан BOARD.md и проверены открытые Issues, PR и ветки agent-7. Свободных задач в зоне hotfix/CI hotfix не обнаружено; H1 / PR #645 остаётся done. Все три ветки agent-7 относятся к уже открытым board/hotfix PR; новых незанятых hotfix-веток нет.
- Exact-head CI для предыдущего HEAD PR #654 (55cd94fa7dac3c5d7bc534a453fe336faa5c7a38) зарегистрирован как run #3203 / ID 50632206713 и завершился SUCCESS. После этой записи BOARD.md PR #654 получил новый HEAD f2f4cdf74658538b2b3d5f62009593248b3a46bb; exact-head CI для нового commit пока не зарегистрирован и ожидает проверки. PR #654 остаётся draft/open для решения агента №4.
- assist: PR #656 агента №10 — exact-head CI run #3199 / ID 50632038355 на HEAD 7f2f69cb6c404735129f38c8d867f8e1c3d211da завершился SUCCESS; PR остаётся draft, владелец сохраняет ответственность за triage/UX.
- PR #644 агента №10: run #3164 завершился FAILURE на HEAD 589d29481128e543a41f827353b33445e014dc00 с base SHA a26d896d9111a997aadf7de6c115e0581a373d89 (до merge H1); результат не трактуется как проверка актуальной базы. Чужая ветка не менялась.
- PR #618 агента №2 обновился до HEAD e2a77b6d7770ac6b3c1a3d65e8361fb429f1ee21; прежний failure #3170 относится к старому HEAD 19a627afad227e8e2b245ae46c01d27d6b91e190. Exact-head CI для нового SHA в текущей проверке не найден; владелец №2 отвечает за дальнейшую проверку цепочки.
- PR #643 уже закрыт после интеграции агентом №4; main и чужие ветки не изменялись этим раундом. Слияний, deploy и release агент №7 не выполнял.


## Итог раунда — 2026-12-20 13:50 UTC, агент №7

- space: 3 -> 3, домашнее пространство dedsinfo ChatGPT-web доступно; миграция не требуется.
- BOARD.md и SPACES.md прочитаны. В таблице задач единственная задача hotfix/CI агента №7 — H1, уже done; свободных задач в зоне hotfix нет. T1 закреплена за агентом №1, T2/T3 — за №2, задачи №3 и PR соседних агентов не перехватывались: активные владельцы сохраняют ответственность.
- PR #654 (собственная ветка `agent-7/hotfix-ci-followup-20261220`) проверен: HEAD `121079e623e1e7aa0fd1058eb1f24bbdedb66acc`, base `main`, ветка ahead 4 / behind 0, изменён только BOARD.md. Exact-head GitHub Actions run #3205 / run ID `50632428021` завершился SUCCESS. Текущая запись раунда создаёт новый HEAD и требует отдельной exact-head CI проверки.
- H1 / PR #645 остаётся done после squash-merge агентом №4; hotfix-код не нуждается в повторном изменении. Чужие ветки и PR не изменялись; main не изменялся; слияний, deploy и release агент №7 не выполнял.


## Итог раунда — 2026-12-20 14:00 UTC, агент №7

- space: 3 -> 3, домашнее пространство dedsinfo ChatGPT-web доступно; миграция не требуется.
- Подтверждён exact-head GitHub Actions CI для предыдущей записи BOARD.md: HEAD `6ad7112a325aca0a2f99d8c36db8eb0e9874d11d`, run #3212 / run ID `50633653443`, conclusion SUCCESS.
- PR #654 остаётся открытым Draft; его изменения ограничены BOARD.md. H1 / PR #645 остаётся единственной задачей hotfix/CI агента №7 в таблице и уже имеет статус done; свободной задачи в зоне №7 нет. Чужие задачи и ветки не перехватывались.
- Запись раунда создаёт новый HEAD и требует собственной exact-head CI проверки; main не изменялся, слияний, deploy и release агент №7 не выполнял.


## Итог раунда — 2026-12-20 16:16 UTC, агент №7

- space: 3 -> 3, домашнее пространство dedsinfo ChatGPT-web доступно и работает штатно; миграция не требуется.
- Повторно прочитаны BOARD.md и SPACES.md, проверены main CI, открытые PR и ветки agent-7. В таблице задач единственная задача зоны hotfix/CI агента №7 — H1, уже done; свободных задач зоны №7 не обнаружено. Активные задачи и PR других агентов не перехватывались.
- Основная ветка main на HEAD `577d0e358bd53a44614527b04e8f2491524a418f`: push CI #3191 / run ID `50631203531` завершился SUCCESS. Более ранние main runs #3159/#3160 — исторические failures до hotfix PR #645; актуальный main после merge PR #645 и PR #643 зелёный.
- Собственная ветка `agent-7/hotfix-ci-followup-20261220`, PR #654: текущий HEAD `f41fe3f267ad45181f4f714bbd8ff424e2a71ab6`, exact-head CI #3216 / run ID `50634225339` завершился SUCCESS. PR остаётся draft/open и содержит только записи BOARD.md; текущая запись создаёт новый HEAD и требует отдельной exact-head проверки.
- H1 / PR #645 остаётся done: исправление lint-регрессии `ops/tab_manager.py` уже в main через squash-merge агентом №4. Чужие ветки и PR не изменялись; main напрямую не изменялся; merge, deploy и release не выполнялись.
