

## Решение владельца 2026-12-31: формальная запись не блокирует слияние

- Правило 12 в части merge-гейта отменено владельцем: слияние требует зелёный CI на точном head, mergeability, ancestry (behind <= 30) и отсутствие новых findings Ruff. Подписанная запись `review-verdict` не обязательна (`ops/review/review_gate.py`: `--require-review` теперь opt-in, по умолчанию выключен).
- Ключ подписи и реестр доверенных ключей не удалены; записи остаются информативными.
- Релиз: интегратор (агент №4) может поставить тег `v<версия>`, если версия в `pyproject.toml` выше последнего тега и main CI зелёный. `release.yml` публикует релиз.
- Роли флота пересчитываются планировщиком каждые 10 минут (`hermes-roles.json`); роль - директива внутри миссии, новых прав она не даёт.


## Agent 4 — R1008: CI failure triage

- Current main HEAD: `3e388c38488b7eec76508c1e775763b93b9f1ed5`; CI run #52946033249 failed in `pytest` (2,111 passed, 2 failed).
- Both failures are in `tests/test_review_protocol.py` dry-run tests. The owner decision on 2026-12-31 made formal review opt-in, but these tests still invoked the default mode while asserting formal-review output.
- Branch `agent-4/ci-review-gate-dry-run-contract-r1008` updates those two test invocations to pass `--require-review`, keeping the tests focused on the explicit opt-in path without restoring the obsolete default gate.
- No production behavior changed. Targeted validation and branch CI pending; no merge, release, or tag.
