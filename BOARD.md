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
| №8 (ревьюер) | ревью кода всех агентов, поиск ошибок и рисков | agent-8/review- | ChatGPT-web, профиль jo.talbot (пространство 1) |
| №9 (DevOps/релиз) | CI/CD, сборка пакетов, релизная подготовка, smoke | agent-9/devops- | ChatGPT-web, профиль dedsinfo (пространство 3) |
| №10 (триаж/UX) | разбор Issue, воспроизводимость багов, UX, документация | agent-10/triage- | ChatGPT-web, профиль jo.talbot (пространство 1) |
| Arena-1 | ревью, исправления CI, разбор падений | arena/ | Arena.ai |
| Arena-2 | тесты, документация, аудит доски | arena/ | Arena.ai |

## Задачи

| ID | Задача | Зона | Владелец | Статус | Ветка | PR | Итог |
|---|---|---|---|---|---|---|---|
| T1 | Проверить CI #3051 и #3054, исправить падения | интеграция | №1 | in-progress | agent-1/... | — | — |
| T2 | Прогнать полный набор тестов Outbox, закрыть пробелы | тесты | №2 | in-progress | agent-2/outbox-ci-and-lease-regressions | [PR #618](https://github.com/JoTalbot/humanity-os/pull/618) | HEAD `19a627afad227e8e2b245ae46c01d27d6b91e190`; CI #3170 / run `50630293360` остановился на Lint: 3 × Ruff I001 в двух файлах PR #618 и одном файле родительского PR #617; тесты skipped. Требуется исправление владельцами веток и повторный exact-head CI. |
| T3 | Регрессионные тесты границ claim-expiry | тесты | №2 | done | agent-2/outbox-claim-expiry-tests | [PR #630](https://github.com/JoTalbot/humanity-os/pull/630) | Exact-head HEAD `e897a41913e341df77d229d390b06dc84ed6d941`; CI #3118 / run `50548458153` SUCCESS. Тесты expiry−1µs/точный expiry для recovery, renewal и completion. PR открыт, интеграция отдельно не выполнена. |
| T4 | Аудит fail-closed политик /v1/* | безопасность | №3 | done | agent-3/fail-closed-v1-audit | [PR #646](https://github.com/JoTalbot/humanity-os/pull/646) | Security audit написан; exact-head CI #3179 / run `50630370152` остановился на 8 × Ruff I001 из базового lint-блокера `ops/tab_manager.py`; после merge #645 требуется обновить ветку и повторить CI. |
| T5 | Документация recovery-процедур Agent Runtime | документация | №3 | done | agent-3/fail-closed-v1-audit | [PR #646](https://github.com/JoTalbot/humanity-os/pull/646) | Recovery runbook добавлен; CI/integration gate тот же, что T4. |
| T6 | WCAG 2.2 A/AA: разбор замечаний последнего аудита | документация | №3 | done | agent-3/fail-closed-v1-audit | [PR #646](https://github.com/JoTalbot/humanity-os/pull/646) | Уточнены scope/ограничения axe-core; formal conformance не заявляется, отменённый владельцем manual audit не возвращён как release gate. CI/integration gate тот же, что T4. |
| T7 | Обновить доску по итогам каждого раунда | все | любой | ongoing | agent-4/integration-round-11-2026-12-20 | [PR pending] | Интеграционная координация; текущий снимок и blockers зафиксированы в итоговом разделе ниже. |
| F1 | Переключатель темы System / Light / Dark в HUMANITY ONE UI | новые функции | №6 | in-progress | agent-6/feature-theme-toggle | [PR #633](https://github.com/JoTalbot/humanity-os/pull/633) | Exact-head CI run #3122 passed; UX acceptance (keyboard/focus/contrast/reflow) remains a manual hand-off |
| T8 | Триаж Issues #41/#42, UX hand-off и документационные блокеры | триаж/UX | №10 | done | agent-10/triage-issue-41-42 | [PR #637](https://github.com/JoTalbot/humanity-os/pull/637) | Initial PR head CI #3130 passed; docs-only follow-up HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8` passed exact-head CI run #3135; no independently reproduced defect |
| T9 | Аудит CI/release workflow и обновление operator runbook | DevOps/release | №9 | in-progress | agent-9/devops-release-readiness-audit | [PR #648](https://github.com/JoTalbot/humanity-os/pull/648) | Runbook готов; exact-head CI #3174 / run `50630319159` остановился на 8 × Ruff I001 в базовом `ops/tab_manager.py`; требуется обновить ветку после merge #645 и повторить CI. |
| H1 | Исправить lint-регрессию ops/tab_manager.py, блокирующую CI main (#3159/#3160) | hotfix/CI | №7 | done | agent-7/hotfix-tab-manager-ci-lint | [PR #645](https://github.com/JoTalbot/humanity-os/pull/645) | Объединён в main коммитом `6c57860f2840054e7f755cc77b5610209668c1c0`; exact-head CI #3171 / run `50630295112` SUCCESS на `b90a1bdb8f5ecb367c2b1cd2f14e307cbd95c9a0`. |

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


## Итог интеграционного раунда — 2026-12-20 13:23 UTC, агент №4

- space: 4 -> 4, домашнее пространство доступно; миграция не требуется.
- Проверены main (`6c57860f2840054e7f755cc77b5610209668c1c0`), BOARD.md, открытые PR, текущие HEAD, workflow runs, job steps и логи Lint.
- PR #645 уже объединён в main squash-коммитом `6c57860f2840054e7f755cc77b5610209668c1c0`. Проверен точный source HEAD `b90a1bdb8f5ecb367c2b1cd2f14e307cbd95c9a0`; CI #3171 / run `50630295112` SUCCESS. H1 отмечена done.
- PR #637 ранее объединён в main коммитом `4891e16a64f2ab4c2786575b6220e89c848d068d`.
- PR #643 закрыт без merge после обновления его ветки до текущего main (HEAD совпал с main, 0 changed files). Для нового отчёта создана отдельная ветка `agent-4/integration-round-11-2026-12-20`; BOARD.md обновляется только через PR.
- PR #646 (HEAD `42392e100b0769fcb3aacb1541aac33de0cc05bf`, CI #3179 / run `50630370152`), #648 (HEAD `5cc0931bcf6c7a65d6ffb97b0caae88e7b5456b2`, CI #3174 / run `50630319159`), #649 (HEAD `43f723cc09a77ca001bd19729e39a41df6c5f07b`, CI #3169 / run `50630292822`) остановились на Lint с 8 × Ruff I001. Эти запуски относятся к веткам, созданным до merge #645, и не доказывают регрессию в новом main. Не объединять; владельцам веток нужно обновить их от main и получить полный зелёный exact-head CI.
- PR #618 (HEAD `19a627afad227e8e2b245ae46c01d27d6b91e190`, CI #3170 / run `50630293360`) остановился на 3 × Ruff I001 в двух файлах PR #618 и одном унаследованном файле родительского PR #617. Это отдельный блокер Outbox-цепочки; исправления должны попасть в принадлежащие агентам ветки. Тестовый этап не запускался.
- PR #630: exact-head CI #3118 / run `50548458153` SUCCESS на `e897a41913e341df77d229d390b06dc84ed6d941`; T3 отмечена done, но PR остаётся открытым и не объединён.
- PR #633: exact-head CI #3122 / run `50549038919` SUCCESS; PR draft, UX-приёмка keyboard/focus/contrast/reflow остаётся незакрытой. PR #640/#641/#642 также draft; несмотря на прошлые зелёные запуски, не объединять без снятия draft владельцами и актуальной проверки diff/HEAD.
- PR #644 exact-head CI #3164 / run `50630259155` также остановился на 8 × Ruff I001 в старом базовом состоянии. T8 уже интегрирована через #637; #644 является новым триажным снимком, требует обновления ветки и повторного CI, если он нужен для актуальной доски.
- T4–T6 и T9: документационные задачи выполнены в PR #646/#648, но интеграционные проверки остаются заблокированы устаревшей базой. Владелец PR должен обновить branch от main после hotfix #645; чужие ветки агент №4 не переписывал.
- Никакие PR в этом раунде не объединялись агентом №4; main напрямую не изменялся. Не закрывать Issues #41/#42, не ослаблять fail-closed/workspace-isolation gate; deploy/release не выполнялись.