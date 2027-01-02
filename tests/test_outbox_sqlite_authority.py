"""Durable authority-promotion witness state-machine regressions."""
from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from research_prototypes.outbox_sqlite_authority import (
    AuthorityPromotionConflict,
    AuthorityPromotionEquivocation,
    AuthorityPromotionIntegrityError,
    AuthorityVersion,
    SQLiteAuthorityPromotionWitness,
)


def _promote(witness: SQLiteAuthorityPromotionWitness, *, request_id: str = "promote-1"):
    return witness.promote(
        expected=AuthorityVersion("primary-a", 4),
        successor=AuthorityVersion("primary-b", 5),
        request_id=request_id,
        authorization_digest="sha256:approved-root-record",
    )


def test_promotion_receipt_survives_restart_and_lost_response_retry(tmp_path: Path) -> None:
    path = tmp_path / "authority.sqlite"
    with SQLiteAuthorityPromotionWitness(path, genesis_incarnation="primary-a", genesis_epoch=4) as witness:
        committed = _promote(witness)
        assert not committed.replayed
    with SQLiteAuthorityPromotionWitness(path, genesis_incarnation="ignored", genesis_epoch=0) as restarted:
        replay = _promote(restarted)
        assert replay.replayed
        assert replay == type(committed)(
            committed.request_id, committed.previous, committed.current,
            committed.request_digest, True,
        )
        assert restarted.read() == AuthorityVersion("primary-b", 5)


def test_reused_request_id_with_changed_authority_payload_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "authority.sqlite"
    with SQLiteAuthorityPromotionWitness(path, genesis_incarnation="primary-a", genesis_epoch=4) as witness:
        _promote(witness)
        with pytest.raises(AuthorityPromotionEquivocation, match="promotion_request_payload_mismatch"):
            witness.promote(
                expected=AuthorityVersion("primary-a", 4),
                successor=AuthorityVersion("primary-c", 6),
                request_id="promote-1",
                authorization_digest="sha256:changed-root-record",
            )
        assert witness.read() == AuthorityVersion("primary-b", 5)


def test_competing_promotions_from_independent_connections_have_one_winner(tmp_path: Path) -> None:
    path = tmp_path / "authority.sqlite"
    with SQLiteAuthorityPromotionWitness(path, genesis_incarnation="primary-a", genesis_epoch=4):
        pass

    def attempt(target: str):
        with SQLiteAuthorityPromotionWitness(path, genesis_incarnation="primary-a", genesis_epoch=4) as witness:
            return witness.promote(
                expected=AuthorityVersion("primary-a", 4),
                successor=AuthorityVersion(target, 5),
                request_id=f"promote-{target}",
                authorization_digest=f"approved:{target}",
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt, target) for target in ("primary-b", "primary-c")]
        outcomes = []
        for future in futures:
            try:
                outcomes.append(future.result(timeout=10))
            except AuthorityPromotionConflict:
                outcomes.append(None)
    assert sum(result is not None for result in outcomes) == 1
    with SQLiteAuthorityPromotionWitness(path, genesis_incarnation="primary-a", genesis_epoch=4) as witness:
        assert witness.read().epoch == 5


def test_failed_ledger_insert_rolls_back_authority_state(tmp_path: Path) -> None:
    path = tmp_path / "authority.sqlite"
    with SQLiteAuthorityPromotionWitness(path, genesis_incarnation="primary-a", genesis_epoch=4) as witness:
        witness._db.execute(
            """CREATE TRIGGER reject_promotion_insert
               BEFORE INSERT ON authority_promotions
               BEGIN SELECT RAISE(ABORT, 'injected_ledger_failure'); END"""
        )
        with pytest.raises(sqlite3.IntegrityError, match="injected_ledger_failure"):
            _promote(witness)
        assert not witness._db.in_transaction
        assert witness.read() == AuthorityVersion("primary-a", 4)
        assert witness._db.execute("SELECT COUNT(*) FROM authority_promotions").fetchone()[0] == 0


def test_promotion_requires_strictly_new_incarnation_and_higher_epoch(tmp_path: Path) -> None:
    path = tmp_path / "authority.sqlite"
    with SQLiteAuthorityPromotionWitness(path, genesis_incarnation="primary-a", genesis_epoch=4) as witness:
        with pytest.raises(AuthorityPromotionConflict, match="promotion_epoch_must_increase"):
            witness.promote(
                expected=AuthorityVersion("primary-a", 4),
                successor=AuthorityVersion("primary-b", 4),
                request_id="same-epoch",
                authorization_digest="approved",
            )
        with pytest.raises(AuthorityPromotionConflict, match="promotion_incarnation_must_change"):
            witness.promote(
                expected=AuthorityVersion("primary-a", 4),
                successor=AuthorityVersion("primary-a", 5),
                request_id="same-incarnation",
                authorization_digest="approved",
            )
        assert witness.read() == AuthorityVersion("primary-a", 4)



def test_unpromoted_authority_state_must_match_persisted_genesis(tmp_path: Path) -> None:
    path = tmp_path / "authority.sqlite"
    with SQLiteAuthorityPromotionWitness(
        path, genesis_incarnation="primary-a", genesis_epoch=4
    ) as witness:
        assert witness.read() == AuthorityVersion("primary-a", 4)
        witness._db.execute(
            "UPDATE authority_state SET incarnation_id = ?, epoch = ? WHERE singleton = 1",
            ("forged-primary", 99),
        )

    with pytest.raises(
        AuthorityPromotionIntegrityError, match="promotion_state_not_current"
    ):
        SQLiteAuthorityPromotionWitness(
            path, genesis_incarnation="ignored-on-reopen", genesis_epoch=0
        )



def test_each_promotion_revalidates_chain_after_instance_open(tmp_path: Path) -> None:
    path = tmp_path / "authority.sqlite"
    with SQLiteAuthorityPromotionWitness(
        path, genesis_incarnation="primary-a", genesis_epoch=4
    ) as witness:
        # Simulate an out-of-band state mutation after constructor validation.
        witness._db.execute(
            "UPDATE authority_state SET incarnation_id = ?, epoch = ? WHERE singleton = 1",
            ("forged-primary", 99),
        )
        with pytest.raises(
            AuthorityPromotionIntegrityError, match="promotion_state_not_current"
        ):
            witness.promote(
                expected=AuthorityVersion("forged-primary", 99),
                successor=AuthorityVersion("primary-b", 100),
                request_id="must-not-extend-forged-chain",
                authorization_digest="approved",
            )
        with pytest.raises(
            AuthorityPromotionIntegrityError, match="promotion_state_not_current"
        ):
            witness.read()
        assert witness._db.execute(
            "SELECT COUNT(*) FROM authority_promotions"
        ).fetchone()[0] == 0


def test_authority_read_uses_one_snapshot_for_ledger_and_state(
    tmp_path: Path,
) -> None:
    path = tmp_path / "authority-read-snapshot.sqlite"
    with SQLiteAuthorityPromotionWitness(
        path, genesis_incarnation="primary-a", genesis_epoch=4
    ) as witness:
        original_verify = witness._verify_ledger
        mutated = False

        def verify_then_mutate_from_second_connection() -> None:
            nonlocal mutated
            original_verify()
            if mutated:
                return
            mutated = True
            with sqlite3.connect(path, isolation_level=None) as external:
                external.execute(
                    """UPDATE authority_state
                       SET incarnation_id = ?, epoch = ?
                       WHERE singleton = 1""",
                    ("forged-primary", 99),
                )

        witness._verify_ledger = verify_then_mutate_from_second_connection
        # The writer commits after ledger verification but before read() selects
        # authority_state. The read must return the tuple from its verified
        # snapshot, never a newer tuple paired with older ledger evidence.
        assert witness.read() == AuthorityVersion("primary-a", 4)
        with pytest.raises(
            AuthorityPromotionIntegrityError, match="promotion_state_not_current"
        ):
            witness.read()
