"""Cross-process CAS regression for the SQLite authority promotion fixture.

This exercises independent OS processes and SQLite connections. It remains a
local research fixture; it does not model independent or multi-host authority.
"""
from __future__ import annotations

import multiprocessing
from pathlib import Path

from research_prototypes.outbox_sqlite_authority import (
    AuthorityPromotionConflict,
    AuthorityVersion,
    SQLiteAuthorityPromotionWitness,
)


def _competing_promotion(
    database: str,
    barrier: object,
    results: object,
    target_incarnation: str,
) -> None:
    try:
        with SQLiteAuthorityPromotionWitness(
            database, genesis_incarnation="primary-a", genesis_epoch=4
        ) as witness:
            barrier.wait(timeout=15)
            receipt = witness.promote(
                expected=AuthorityVersion("primary-a", 4),
                successor=AuthorityVersion(target_incarnation, 5),
                request_id=f"promote-{target_incarnation}",
                authorization_digest=f"approved:{target_incarnation}",
            )
        results.put(("committed", receipt.current.incarnation_id))
    except AuthorityPromotionConflict:
        results.put(("conflict", target_incarnation))
    except Exception as exc:  # noqa: BLE001 - report unexpected child-process failures to parent
        # Surface child-process failures instead of silently losing a worker.
        results.put(("error", f"{type(exc).__name__}:{exc}"))


def test_separate_processes_cannot_commit_competing_authority_promotions(
    tmp_path: Path,
) -> None:
    context = multiprocessing.get_context("spawn")
    database = str(tmp_path / "authority-process-race.sqlite")
    with SQLiteAuthorityPromotionWitness(
        database, genesis_incarnation="primary-a", genesis_epoch=4
    ):
        pass

    barrier = context.Barrier(2)
    results = context.Queue()
    targets = ("primary-b", "primary-c")
    workers = [
        context.Process(
            target=_competing_promotion,
            args=(database, barrier, results, target),
        )
        for target in targets
    ]
    for worker in workers:
        worker.start()

    outcomes = [results.get(timeout=30) for _ in workers]
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0
        assert not worker.is_alive()

    assert sum(kind == "committed" for kind, _ in outcomes) == 1
    assert sum(kind == "conflict" for kind, _ in outcomes) == 1
    assert not any(kind == "error" for kind, _ in outcomes)

    with SQLiteAuthorityPromotionWitness(
        database, genesis_incarnation="primary-a", genesis_epoch=4
    ) as witness:
        current = witness.read()
        assert current.epoch == 5
        assert current.incarnation_id in targets
        rows = witness._db.execute(
            "SELECT request_id, previous_incarnation, previous_epoch, "
            "current_incarnation, current_epoch, sequence_no "
            "FROM authority_promotions ORDER BY sequence_no"
        ).fetchall()
        assert len(rows) == 1
        assert rows[0][1:3] == ("primary-a", 4)
        assert rows[0][3:5] == (current.incarnation_id, 5)
        assert rows[0][5] == 1
