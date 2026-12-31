| R1010 | Повторная live-сверка main, CI, очереди PR и release gates 0.3 | интеграция / CI / governance | №4 | done (main `95c0b91f20ffb6a915c01fc8d6ccc3a0b8aa6304`; exact-SHA push CI #52947579792 SUCCESS. Revalidated PR #3266 2/31 diverged, #3255 9/36 diverged, #3309 1/7 board-only diverged, #3305 1/8 board-only diverged; no merge candidate. Issue #3096 remains OPEN/P1; non-owner `/v1/*` fail-closed. Version/tag both 0.2.0; no release tag.) | `agent-4/integration-live-r1010-20261231` | `docs/integration/R1010-live-integration-audit-2026-12-31.md` | 2026-12-31 UTC: metadata/documentation audit only; no local tests, runtime probes, foreign-branch edits, merge, deployment, tag, release, or access expansion. |


## Решение владельца 2026-12-31: формальная запись не блокирует слияние

- Правило 12 в части merge-гейта отменено владельцем: слияние требует зелёный CI на точном head, mergeability, ancestry (behind <= 30) и отсутствие новых findings Ruff. Подписанная запись `review-verdict` не обязательна (`ops/review/review_gate.py`: `--require-review` теперь opt-in, по умолчанию выключен).
- Ключ подписи и реестр доверенных ключей не удалены; записи остаются информативными.
- Релиз: интегратор (агент №4) может поставить тег `v<версия>`, если версия в `pyproject.toml` выше последнего тега и main CI зелёный. `release.yml` публикует релиз.
- Роли флота пересчитываются планировщиком каждые 10 минут (`hermes-roles.json`); роль - директива внутри миссии, новых прав она не даёт.


## Agent 4 — R1008: CI failure triage — DONE

- Historical failing main HEAD: `3e388c38488b7eec76508c1e775763b93b9f1ed5`; CI run #52946033249 failed in `pytest` (2,111 passed, 2 failed).
- Both failures are in `tests/test_review_protocol.py` dry-run tests. The owner decision on 2026-12-31 made formal review opt-in, but these tests still invoked the default mode while asserting formal-review output.
- Branch `agent-4/ci-review-gate-dry-run-contract-r1008` updates those two test invocations to pass `--require-review`, keeping the tests focused on the explicit opt-in path without restoring the obsolete default gate.
- PR #3313 merged at `95c0b91f20ffb6a915c01fc8d6ccc3a0b8aa6304`; exact-main push CI #52947579792 completed SUCCESS. The two tests now explicitly select `--require-review`. R1008 is closed; no production behavior changed.
