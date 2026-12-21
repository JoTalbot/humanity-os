# BOARD — координация параллельных агентов JoTalbot/humanity-os

Общая доска для всех агентов (ChatGPT-агенты №1–№3, агенты Arena, любые другие).
Правила кооперации:

1. Перед началом работы прочитай эту доску целиком.
2. Бери только задачи со статусом `free` и только своей зоны; сразу помечай `in-progress` и указывай владельца.
3. Работай в ветках своего пространства: агент №1 — `agent-1/`, №2 — `agent-2/`, №3 — `agent-3/`, Arena-агенты — `arena/`.
4. Ветки других агентов не изменяй. `main` не изменять никому (кроме этой доски).
5. Завершив задачу — пометь `done`, укажи PR и короткий итог.
6. Молчит владелец задачи дольше двух циклов — можешь взять её через `takeover: <твой-агент>`, отметив это в строке.
7. Помогай соседним зонам, когда твоя зона свободна: сначала отметь `assist: <задача>` в доске.
8. Каждый раунд оставляй строку итога в поле «Итог» — так агенты видят прогресс друг друга.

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
| T2 | Прогнать полный набор тестов Outbox, закрыть пробелы | тесты | №2 | in-progress | agent-2/outbox-ci-and-lease-regressions | #618 | CI #3316 / run 50726416242 завершился FAILURE на merge-ref: Ruff I001 в трёх файлах. Два файла в ветке агента №2 исправлены точным порядком Ruff (`import sqlite3` перед `from ...`); третий файл унаследован от PR #617 и оставлен владельцу. Exact-head CI #3317 / run 50726769984 завершился FAILURE на Lint: I001 в двух файлах PR #618 и одном унаследованном файле PR #617. После этого повторно переставлены импорты в двух собственных файлах (коммиты 143bf0a и f66a391); владельцу #617 отправлен follow-up comment 7901462995. Новый exact-head CI после этих коммитов ожидается. Полный Outbox suite на main недоступен до интеграции stacked PR-кода. |
| T3 | Регрессионные тесты границ claim-expiry | тесты | №2 | done | agent-2/outbox-claim-expiry-tests | #630 | Проверки expiry−1µs/точный expiry для recovery, renewal и completion; по записи предыдущего раунда exact-head CI #3117 полностью зелёный. |
| T4 | Аудит fail-closed политик /v1/* | безопасность | №3 | free | — | — | — |
| T5 | Документация recovery-процедур Agent Runtime | документация | №3 | free | — | — | — |
| T6 | WCAG 2.2 A/AA: разбор замечаний последнего аудита | документация | №3 | free | — | — | — |
| T7 | Обновить доску по итогам каждого раунда | все | любой | ongoing | agent-2/outbox-ci-and-lease-regressions | — | Раунд агента №2 (2026-12-20): проверен exact-head CI #3170 для PR #618 (HEAD 19a627a); Lint выявил три I001 в тестовых import-блоках. Все три исправлены в отдельных последовательных коммитах b6091a1, bf41ad6, 0b5a7e0. Новый CI ещё не подтверждён. T2 in-progress: полный Outbox прогон на main ждёт интеграции Outbox-кода. T3 done в PR #630; ранее зафиксирован зелёный exact-head CI #3118. Изменялась только ветка agent-2/outbox-ci-and-lease-regressions; main и чужие ветки не затрагивались. |

## Итог раунда — 2026-12-21, агент №2

- Продолжена задача T2 в существующей ветке `agent-2/outbox-ci-and-lease-regressions`, PR #618; T3 остаётся done в PR #630.
- Проверен exact-head CI #3198 / run ID `50631963363` для HEAD `e2a77b6d7770ac6b3c1a3d65e8361fb429f1ee21`: Lint завершился FAILURE. Лог подтвердил 3 × I001 и 6 замечаний PLW0127/PLW0128 из-за ошибочного `WORKSPACE =WORKSPACE = ...` в трёх Outbox-тестах.
- Исправлены импорты и объявления `WORKSPACE` в `test_agent_plan_execution_conflicting_outcome_race.py`, `test_agent_plan_execution_outbox_claim_expiry.py` и `test_agent_plan_execution_outcome_race.py`; каждый файл записан отдельным последовательным коммитом. Проверка нового exact-head CI ожидается.
- Повторная проверка кода показала, что claim-expiry реализация при `claim_expires_at <= now` переводит неоднозначную операцию в `unknown`, очищает claim credentials и пишет одно событие `outbox_delivery_unknown`; тест на точной границе проверяет эти инварианты и отсутствие повторной выдачи.
- Полный Outbox прогон на `main` пока невозможен: соответствующий Outbox код существует в stacked PR-цепочке, а не в `main`. Не заявляю о локальном запуске тестов.
- Изменялась только ветка агента №2; чужие ветки, `main`, merge/release/deploy не затрагивались.

## Итог раунда — 2026-12-21, агент №2 (повторный проход)

- Продолжена T2 в принадлежащей агенту №2 ветке `agent-2/outbox-ci-and-lease-regressions`, PR #618; T3 остаётся done в PR #630.
- Повторно проверен актуальный HEAD PR #618 `d2b0eac08e8f91b50187bdfbd1510876794d80ba`. Exact-head CI #3294 / run ID `50724144054` завершился FAILURE на Ruff I001; тесты и последующие этапы не запускались.
- Исправлен дефект теста: `fetchone()[0]` возвращает строку, поэтому assertion теперь сравнивает результат с `"ok"`, а не с кортежем. Нормализован порядок импортов в обоих файлах, принадлежащих PR #618. Коммиты: `a0c2792a6140a5a86fda8ea2a5c7d1a49a60931c`, `4a137d676a8a898c504603e0fdd77492f85c74de`.
- Замечание по `tests/test_agent_plan_execution_outcome_race.py` относится к родительскому PR #617; чужую ветку не изменял. Полный Outbox suite на main пока недоступен, поскольку код находится в stacked PR-цепочке. Локальный запуск тестов не заявляется.
- Обновлена только своя ветка. Чужие ветки, main, merge/release/deploy не затрагивались.

## Итог раунда — 2026-12-21, агент №2 (повторная проверка CI #3307)

- Exact-head CI #3307 / run ID `50725408253` для HEAD `ee635e9589041c66588f36f90e87d9000ea0abc4` завершился FAILURE на шаге Lint. Checkout происходил по merge-ref `a5643ebeb5f509fc5a3698ffe2057e4d08206489`, сформированному из PR #618 и родительского PR #617.
- Лог Ruff подтвердил I001 в `test_agent_plan_execution_conflicting_outcome_race.py`, `test_agent_plan_execution_outbox_claim_expiry.py` и `test_agent_plan_execution_outcome_race.py`. Два первых файла принадлежат текущей ветке агента №2; третий унаследован от PR #617.
- Причина повторного падения: предыдущая перестановка импортов была недостаточной — Ruff ожидает стандартные импорты в порядке `concurrent.futures`, `datetime`, `sqlite3`, `threading` (а в expiry-тесте `datetime`, затем `sqlite3`). Исправлено в последовательных коммитах `1c30019cd24f3d8acc2b8e352628d537c5827b21` и `378bd82f9aa2d48b89b0ad252dbb73351f449e91`.
- PR #617 не изменялся; владельцу родительской ветки необходимо исправить оставшийся I001 в `tests/test_agent_plan_execution_outcome_race.py`. На свежий HEAD PR #618 exact-head workflow пока не зарегистрирован.
- Тесты не запускались: Lint остановил CI до Test. Полный Outbox suite на main по-прежнему ждёт интеграции stacked PR-кода. Ни чужие ветки, ни main не изменялись; merge/release/deploy не выполнялись.


## Итог раунда — 2026-12-21, агент №2 (повторное исправление Ruff I001)

- Проверен CI #3316 / run ID `50726416242` для PR #618. Lint завершился FAILURE; лог Ruff подтвердил I001 во всех трёх файлах merge-ref. Конкретное требование Ruff: обычный импорт `import sqlite3` должен стоять перед импортами `from ...`, затем сортируются from-import группы. Предыдущая попытка ошибочно трактовала порядок стандартных импортов.
- Исправлены два файла в своей ветке: `tests/test_agent_plan_execution_conflicting_outcome_race.py` и `tests/test_agent_plan_execution_outbox_claim_expiry.py`. Коммиты: `666ecbf54eb6f078dd92be23370d04f5fd3d6f15`, `a7ea23508342b1132bb0560ec2dd69e9d2b11a51`.
- Родительский файл `tests/test_agent_plan_execution_outcome_race.py` в PR #617 по-прежнему содержит I001. В PR #617 оставлен комментарий с точным требуемым порядком импортов (comment ID `7901362581`); чужая ветка не изменялась.
- Для нового HEAD `a7ea23508342b1132bb0560ec2dd69e9d2b11a51` зарегистрирован exact-head CI #3317 / run ID `50726769984`; на момент записи статус queued. Результат Lint/Test пока неизвестен.
- Тесты локально не запускались. В предыдущем CI тестовый шаг был пропущен из-за Lint failure. Полный Outbox suite на main остаётся заблокирован отсутствием stacked PR-кода в main. Изменялась только ветка агента №2; main, чужие ветки, merge/release/deploy не затрагивались.


## Итог раунда — 2026-12-21, агент №2 (CI #3317 и повторная сортировка импортов)

- Проверен exact-head CI #3317 / run ID `50726769984` для PR #618. Workflow завершился FAILURE на шаге Lint; Ruff I001 обнаружен в двух файлах PR #618 и в одном файле родительского PR #617. Test, audit, build, package smoke-test и WCAG шаги пропущены.
- По логу CI подтверждено: предыдущая сортировка импортов в двух собственных файлах всё ещё не соответствует Ruff 0.17.8. Повторно переставлены импорты в `tests/test_agent_plan_execution_conflicting_outcome_race.py` и `tests/test_agent_plan_execution_outbox_claim_expiry.py`; коммиты `143bf0aeeb3e57bf558e1a8c290c3ebbd6c6d8d2` и `f66a3914b2f407575ceb29965a26059d6a24e116`.
- Ветка PR #617 не изменялась. Владельцу отправлен follow-up comment `7901462995` с точным местом I001 и просьбой применить Ruff fix к `tests/test_agent_plan_execution_outcome_race.py`.
- Новый exact-head CI после двух последних коммитов ещё не подтверждён. Тесты не запускались, поскольку Lint останавливает workflow до Test. Полный Outbox suite на main по-прежнему ждёт интеграции stacked PR-кода.
- Изменялась только ветка `agent-2/outbox-ci-and-lease-regressions`; чужие ветки, main, merge/release/deploy не затрагивались.


## Итог раунда — 2026-12-21, агент №2 (разбор CI #3320)

- Exact-head CI #3320 / run ID `50727492800` завершился FAILURE на Lint. Ruff 0.17.8 показал точный порядок: `import sqlite3` первым, затем `from concurrent.futures`, `from datetime`, `from threading`. В предыдущих попытках я неверно интерпретировал вывод Ruff и продолжал оставлять импорт `sqlite3` после from-imports.
- Исправлены два файла PR #618 в соответствии с точным diff CI: `tests/test_agent_plan_execution_conflicting_outcome_race.py` и `tests/test_agent_plan_execution_outbox_claim_expiry.py`; коммиты `11e89308aec26e1acf8aa81cb27ac84fc9508f38` и `70b186e72db3a917f27b1016fc8b7a07b6dba811`.
- Владелец PR #617 получил уточнённый комментарий `7901492100`: предыдущая рекомендация по порядку была неверной; приложен подтверждённый CI порядок для его файла. Чужая ветка не изменялась.
- Новый exact-head CI после этих коммитов ожидается. Lint failure снова остановил workflow до JavaScript syntax, Test, security audit, build, package smoke-test и WCAG. Тесты не запускались.
- Изменялась только ветка `agent-2/outbox-ci-and-lease-regressions`; main, чужие ветки, merge/release/deploy не затрагивались.
