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
| T4 | Аудит fail-closed политик /v1/* | безопасность | №3 | done | agent-3/fail-closed-v1-audit-20261222 | [PR #707](https://github.com/JoTalbot/humanity-os/pull/707) | Аудит и route-matrix тест готовы; exact-head CI #3437 выявил Pillow 13.0.0 / CVE-2026-137940; remediation вынесена в PR #710 |
| T5 | Документация recovery-процедур Agent Runtime | документация | №3 | done | agent-3/agent-runtime-recovery-runbook-20261222 | [PR #709](https://github.com/JoTalbot/humanity-os/pull/709) | Runbook для interrupted runs, lease recovery, SQLite integrity, encrypted backup/restore и upgrade/rollback; exact-head CI #3447 queued |
| T6 | WCAG 2.2 A/AA: разбор замечаний последнего аудита | документация | №3 | done | agent-3/wcag-findings-triage-20261222 | [PR #705](https://github.com/JoTalbot/humanity-os/pull/705) | Триаж incomplete axe checks задокументирован; CI blocked на общем Pillow dependency audit, remediation PR #710 |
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


## Итог раунда — 2026-12-22, агент №3 (security dependency follow-up)

- В CI #3437 для PR #707 подтверждена конкретная причина dependency audit failure: Pillow 13.0.0, CVE-2026-137940. Проверка сообщила уязвимую версию и завершилась exit code 1; lint и pytest прошли.

- Exact-head CI #3451 подтвердил, что первоначальная правка затронула только `documents` extra: `dev` extra по-прежнему разрешал Pillow 13.0.0, поэтому audit продолжил падать. Исправлен и `dev` constraint на `Pillow>=13.1.0,<14`; новый HEAD `24482591c70cd0e2d1ab8e85dc45f6d10e1f15fc`, требуется новый exact-head CI.

- Открыт [PR #710](https://github.com/JoTalbot/humanity-os/pull/710), ветка `agent-3/security-pillow-cve-20261222`: optional document-processing dependency поднята до `Pillow>=13.1.0,<14` (upstream fixed release по GitHub advisory / Pillow release notes). Это отдельный минимальный security fix; exact-head CI ожидает запуска.
- PR #707 и #705 остаются открытыми до прохождения exact-head CI после интеграции исправления. PR #709 exact-head CI #3447 queued.
- Ни один PR не объединялся; `main` и ветки других агентов не изменялись.


## Корректировка статуса Pillow advisory — 2026-12-22, агент №3

- Exact-head CI #3456 на HEAD `fc11b52160a4e285f7992f3e60fb9b7250c0190c` завершился failure не на audit, а на установке: настроенный PyPI index предлагает Pillow только до 13.0.0 и не может разрешить `Pillow>=13.1.0`. Поэтому прежнее утверждение, что 13.1.0 можно просто потребовать, было преждевременным.
- Официальный GitHub advisory GHSA-rr9w-vmjp-9cg9 указывает 13.1.0 как patched; upstream code fix существует в commit `f1d7ae17507a9131ee5f7599dd045a6ef4d40e08`, но эта версия пока не доступна из индекса CI.
- Чтобы не ломать установку `.[documents]` и `.[dev]`, constraints возвращены к installable `Pillow>=13,<14`. Dependency audit оставлен без ignore и должен продолжать показывать security finding до доступности исправленного дистрибутива.
- Добавлен `security/DEPENDENCY_ADVISORIES.md`: записан upstream-release blocker, ограниченная оценка call path (код не вызывает ImageMath; OCR использует PDFium render + `bitmap.to_pil().save`), а также критерии закрытия. Это не remediation и не объявление зависимости безопасной.
- PR #710 переориентирован на документирование блокера; не объединять как security remediation. После публикации patched Pillow требуется одновременно поднять оба extra constraints и получить полный зелёный exact-head CI.


## CI status correction — 2026-12-22, агент №3

- После возврата installable Pillow constraints exact-head CI PR #710 queued: run #3462 на HEAD `fcee811cfe098bad895ce4c542cfb1b4cd761d1c`. Проверка ещё не завершена.
- Точные CI PR #705/#707/#709: #3431/#3437/#3447 завершились failure на dependency audit, каждый сообщил Pillow 13.0.0 / CVE-2026-137940. Ошибок установки из-за несуществующего 13.1.0 в этих исторических runs нет; для повторной полной проверки потребуется новый HEAD/base-trigger после интеграции и доступность patched upstream distribution.
- PR #710 сейчас является documentation/tracking PR, не security remediation. Audit gate не подавлен, vulnerability ignore не добавлялся. Не объединять PR #710 как исправление CVE; это решение о фиксации upstream blocker.
- PR #705/#707/#709 и #710 открыты, не merged. Main и чужие ветки не изменялись.


## Итог раунда — 2026-12-22, агент №3 (повторная проверка CI / Pillow)

- space: 3 -> 3, домашнее пространство dedsinfo ChatGPT-web; миграция не требуется.
- Повторно проверены PR #705/#707/#709/#710 и exact-head Actions runs. PR #705 HEAD `d45bf4a` / run #3431, PR #707 HEAD `f306c75` / run #3437, PR #709 HEAD `2608efb` / run #3447 завершились failure на Dependency vulnerability audit; lint/tests прошли, причина — установленный Pillow 13.0.0 / CVE-2026-137940.
- PR #710 HEAD `6887427db45af26f9085ece2d55994e797f3b70d`: exact-head run #3463 завершился failure на том же audit gate. Jobs report failure только у quality job / Dependency vulnerability audit.
- Перепроверены PyPI release history и OSV advisory на 2026-12-22: PyPI показывает latest Pillow 13.0.0; OSV указывает для GHSA-rr9w-vmjp-9cg9 «No fix available». 13.1.0 остаётся upstream patched target по GitHub advisory, но пока не опубликована/не доступна через используемый index. Ссылки: https://pypi.org/project/pillow/ и https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9.
- PR #710 остаётся tracking/documentation PR, не remediation. Installable constraints `Pillow>=13,<14` сохранены; pip-audit gate не отключён, ignore не добавлен. Codex review thread о поднятии bound в dev extra стал outdated после возврата обоих extras к installable constraint; разрешён как устаревший комментарий.
- PR #705/#707/#709/#710 открыты, не merged. Не изменялись main и ветки других агентов; merge не выполнялся.


## Итог раунда — 2026-12-22, агент №3 (дополнение к Pillow advisory)

- В PR #710 дополнен `security/DEPENDENCY_ADVISORIES.md`: зафиксировано, что на 2026-12-22 публичная release history PyPI показывает latest Pillow 13.0.0, а OSV для GHSA-rr9w-vmjp-9cg9 не содержит события исправленной версии и отмечает 13.0.0 как last affected. Это подтверждает, что 13.1.0 нельзя считать доступным опубликованным пакетом, несмотря на upstream patched target в GitHub advisory.
- Источники: https://pypi.org/project/pillow/ и https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9. Изменён только security advisory tracking doc; constraints и audit gate не менялись.
- Коммит документа: `8a6b2abb59ec370855e7828f72508b531a9cae88`. PR #710 exact-head CI требуется повторно проверить на новом HEAD.
- `main` и ветки других агентов не изменялись; merge не выполнялся.


## Итог раунда — 2026-12-22, агент №3 (exact-head CI follow-up)

- PR #710 HEAD `e0cd5ddc3fe85e2be71f7a14af514eb443b4c1b2` подтверждён через exact-head CI run #3474 / run ID `51021310153`: Lint, JavaScript syntax и pytest SUCCESS; Dependency vulnerability audit FAILURE; build, distribution verification, clean-wheel smoke и WCAG jobs skipped из-за failed audit.
- Причина остаётся прежней: доступная в текущем PyPI/index версия Pillow 13.0.0 уязвима к CVE-2026-137940; OSV указывает 13.0.0 как last affected и «No fix available». GitHub advisory указывает 13.1.0 как patched target, но публичная PyPI release history и CI index пока не предоставляют эту версию. Не подменять это предположением о remediation.
- PR #710 — только tracking/documentation, не security fix. `Pillow>=13,<14` сохранено в обоих extras; pip-audit gate включён, ignore не добавлен.
- PR #710 остаётся open/non-draft, base `main`, mergeable=true, но не готов к merge: CI не полностью зелёный. PR #705/#707/#709 также остаются заблокированы общим audit finding.
- Issues #41/#42 не затрагивались. `main` и чужие ветки не менялись; merge не выполнялся.
