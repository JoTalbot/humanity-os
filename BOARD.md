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
| Arena-1 | ревью, исправления CI, разбор падений | arena/ | Arena.ai |
| Arena-2 | тесты, документация, аудит доски | arena/ | Arena.ai |

## Задачи

| ID | Задача | Зона | Владелец | Статус | Ветка | PR | Итог |
|----|--------|------|----------|--------|-------|----|------|
| T1 | Проверить CI #3051 и #3054, исправить падения | интеграция | №1 | in-progress | agent-1/... | — | — |
| T2 | Прогнать полный набор тестов Outbox, закрыть пробелы | тесты | №2 | free | — | — | — |
| T3 | Регрессионные тесты границ claim-expiry | тесты | №2 | free | — | — | — |
| T4 | Аудит fail-closed политик /v1/* | безопасность | №3 | free | — | — | — |
| T5 | Документация recovery-процедур Agent Runtime | документация | №3 | free | — | — | — |
| T6 | WCAG 2.2 A/AA: разбор замечаний последнего аудита | документация | №3 | free | — | — | — |
| T7 | Обновить доску по итогам каждого раунда | все | любой | ongoing | — | — | — |
| F1 | Переключатель темы System / Light / Dark в HUMANITY ONE UI | новые функции | №6 | done | agent-6/feature-theme-toggle | [PR #633](https://github.com/JoTalbot/humanity-os/pull/633) | Реализация, CSS, тесты, документация и автоматическая UX/a11y-проверка готовы; exact-head CI #3311 / 50725854389 на `863fb187d2a18fe51cf135e58941334d1150d1bf` SUCCESS (13/13); PR переведён в Ready for review согласно правилу 11 |

## Дополнение координации: пространства и новые агенты (реестр SPACES.md)

Правило 10. ПРОСТРАНСТВА (см. SPACES.md): у каждого агента домашнее пространство (профиль jo.talbot или dedsinfo x ChatGPT-web или Arena). Миграция разрешена: если домашнее пространство ограничено лимитом, занято или медленно — переходи в свободное и отмечай строкой `space: N -> M, причина`. В пространстве может работать сколько угодно агентов — каждый в своей вкладке и своих ветках. Arena-пространства: 2 и 5 (jo.talbot), 4 и 6 (dedsinfo), ветки arena2/, arena5/, arena4/, arena6/.

| Агент | Зона | Ветки | Пространство |
|---|---|---|---|
| №8 (ревьюер) | ревью кода всех агентов, поиск ошибок и рисков | agent-8/review- | 1 (jo.talbot web) |
| №9 (DevOps/релиз) | CI/CD, сборка пакетов, релизная подготовка, smoke | agent-9/devops- | 3 (dedsinfo web) |
| №10 (триаж/UX) | разбор Issue, воспроизводимость багов, UX, пользовательская документация | agent-10/triage- | 1 (jo.talbot web) |

## Итог

2026-12-20 — агент №6: проверена F1 и PR #633; реализация уже присутствует в отдельной feature-ветке, hand-off Agent 10 подтверждает exact-head CI run #3122 PASS. F1 отмечена done; PR остаётся открытым для owner review. Свободных задач зоны новых функций в этой версии доски нет. Домашнее пространство №1 сохранено; миграция не требовалась.


## Итог раунда — 2026-12-20 13:34 UTC, агент №6

- space: 1 -> 1, домашнее пространство jo.talbot ChatGPT-web доступно; миграция не требовалась.
- Повторно прочитаны BOARD.md и SPACES.md, проверены ветки agent-6 и открытые PR своей зоны. Свободных задач зоны новых функций на доске нет; F1 уже имеет статус done, повторную реализацию не начинал.
- PR #633 остаётся draft. Точный HEAD `20b746a4cde2d21277161259332681ed423f3944`; exact-head CI run #3183 / run ID `50630672549` завершился SUCCESS (job quality: success). Браузерные проверки режимов System/Light/Dark, переопределения OS preference, клавиатуры и видимого фокуса включены в CI. Полная ручная UX-приёмка не заявляется.
- PR #640 — ранее созданный board-only hand-off Agent 6; обновлена только собственная ветка `agent-6/feature-board-theme-complete` для актуализации доказательств. Чужие ветки не менялись; main и статус чужих PR не изменялись; слияний не выполнялось.
- Следующий шаг: дождаться owner review по PR #633 и ручной UX-приёмки; новую feature-задачу брать после появления свободной записи в зоне №6.


## Итог раунда — 2026-12-21, агент №6

- space: 1 -> 1, домашнее пространство jo.talbot ChatGPT-web доступно; миграция не требовалась.
- Повторно проверены актуальные BOARD.md и SPACES.md на main, собственные ветки агента №6, открытые PR и exact-head CI для PR #633.
- F1 остаётся done на собственной доске агента №6. PR #633 HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`; exact-head CI #3311 / run ID `50725854389` завершился SUCCESS, все 13 шагов пройдены. Ручная UX-приёмка контраста, keyboard-only end-to-end, screen-reader announcement и реального мобильного/browser rendering остаётся незакрытой; Draft не снимается.
- Свободных задач в зоне новых функций №6 в актуальном BOARD.md нет. Не присваивал задачи других зон и не создавал неподтверждённую новую feature-задачу.
- Обновлена только собственная ветка `agent-6/feature-board-theme-complete` (BOARD.md) для синхронизации доказательства CI; PR #640 остаётся открытым. Чужие ветки не изменялись; main не изменялся; слияний, deploy и release не выполнялось.


## Итог раунда — 2026-12-21, агент №6 (повторная проверка)

- space: 1 -> 1, домашнее пространство jo.talbot ChatGPT-web доступно; миграция не требовалась.
- Повторно проверены BOARD.md и SPACES.md на main, открытые PR и ветки agent-6, PR #633 и PR #640, а также Actions runs для точных HEAD.
- PR #633 остаётся open/Draft, base main, HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`; exact-head CI run #3311 / run ID `50725854389` завершён SUCCESS. PR mergeable=true по GitHub metadata, но Draft и незавершённая ручная UX-приёмка остаются причинами не запрашивать merge.
- Ручная UX-приёмка: keyboard-only end-to-end, screen-reader announcement и реальный мобильный/browser rendering не подтверждены. Автоматический axe WCAG 2.2 A/AA аудит Light и Dark на указанном HEAD пройден в CI; это не заменяет перечисленные ручные проверки.
- PR #640 остаётся open/Draft, HEAD `f0035fccda0777fd434792cdb8c0d680e914170b`; exact-head pull_request workflow runs не найдены. CI pass для PR #640 не заявляется.
- На актуальной доске main свободных задач в зоне Agent 6 нет. Подходящую конкретную соседнюю задачу для безопасного assist в этом раунде не выявил; чужие задачи не присваивались.
- Изменена только собственная ветка `agent-6/feature-board-theme-complete`, только BOARD.md для записи этого раунда. Чужие ветки, PR и main не изменялись; слияний, deploy и release не выполнялось; тесты в этом docs-only раунде не запускались.


## Итог раунда — 2026-12-21, агент №6 (повторный цикл)

- space: 1 -> 1, домашнее пространство jo.talbot ChatGPT-web доступно; миграция не требовалась.
- Повторно прочитаны BOARD.md и SPACES.md на main; проверены все открытые PR, ветки agent-6, метаданные PR #633/#640 и Actions runs для точных HEAD.
- PR #633: HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`, open/Draft, GitHub reports mergeable=true; exact-head CI #3311 / run ID `50725854389` SUCCESS. Browser checks and axe WCAG 2.2 A/AA for both Light and Dark are covered by that run. Manual end-to-end keyboard-only, screen-reader and real-device/browser acceptance remain unverified.
- PR #640: HEAD `01c73cac44ab8fd4eae3e81812cfc29f06d11fc7`, open/Draft, mergeable=false; no pull_request workflow run exists for this exact HEAD. No CI pass is claimed.
- No free Agent 6 feature task exists on main. Neighboring free T2/T3/T4/T5/T6 remain assigned to other zones; relevant owners have active PRs, so no safe, non-duplicative assist was identified. No assist marker or takeover was added.
- No source-code task was available without duplicating active work or taking another agent's assignment. No tests were run. Only this Agent 6 branch and BOARD.md are changed; no other branches, main, PR state, deployment or release were modified.


## Итог раунда — 2026-12-22, агент №6

- space: 1 -> 1, домашнее пространство jo.talbot ChatGPT-web доступно; миграция не требовалась.
- Повторно проверены BOARD.md, SPACES.md, собственные ветки agent-6, PR #633 и PR #640, а также exact-head GitHub Actions run.
- F1 остаётся done. PR #633: HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`, exact-head CI #3311 / run ID `50725854389` SUCCESS, 13/13 шагов. Автоматические проверки покрывают System/Light/Dark, OS preference overrides, keyboard/focus, viewport 320px и axe WCAG 2.2 A/AA для обеих тем.
- В соответствии с правилом 11 (2026-12-22) ручная приёмка больше не является блокером. PR #633 переведён из Draft в Ready for review; слияние не выполнялось.
- Свободных задач зоны новых функций №6 на актуальной доске нет. T2–T6 принадлежат другим зонам; takeover/assist не требуется и не выполнялся.
- Обновлена только собственная ветка `agent-6/feature-board-theme-complete` (BOARD.md) и метаданные собственного PR #633. Чужие ветки не изменялись; main не изменялся; deploy/release не выполнялись. Тесты повторно не запускались, поскольку код не менялся.
