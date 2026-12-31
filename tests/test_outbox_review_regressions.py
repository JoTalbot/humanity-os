"""Focused regressions for Outbox research review findings."""
from __future__ import annotations

from pathlib import Path

import pytest

from research_prototypes.outbox_sqlite_authority import (
    AuthorityPromotionIntegrityError,
    AuthorityVersion,
    SQLiteAuthorityPromotionWitness,
)


def test_authority_read_rejects_tampered_digest_after_open(tmp_path: Path) -> None:
    path = tmp_path / "authority-tampered-digest.sqlite"
    with SQLiteAuthorityPromotionWitness(
        path, genesis_incarnation="primary-a", genesis_epoch=4
    ) as witness:
        witness.promote(
            expected=AuthorityVersion("primary-a", 4),
            successor=AuthorityVersion("primary-b", 5),
            request_id="promotion-1",
            authorization_digest="sha256:approved-record",
        )
        witness._db.execute(
            "UPDATE authority_promotions SET request_digest = ? WHERE request_id = ?",
            ("f" * 64, "promotion-1"),
        )
        with pytest.raises(
            AuthorityPromotionIntegrityError,
            match="promotion_request_digest_mismatch",
        ):
            witness.read()


def test_authority_read_revalidates_historical_request_fields(tmp_path: Path) -> None:
    path = tmp_path / "authority-tampered-input.sqlite"
    with SQLiteAuthorityPromotionWitness(
        path, genesis_incarnation="primary-a", genesis_epoch=4
    ) as witness:
        witness.promote(
            expected=AuthorityVersion("primary-a", 4),
            successor=AuthorityVersion("primary-b", 5),
            request_id="promotion-1",
            authorization_digest="sha256:approved-record",
        )
        witness._db.execute(
            "UPDATE authority_promotions SET authorization_digest = ? "
            "WHERE request_id = ?",
            ("sha256:substituted-record", "promotion-1"),
        )
        with pytest.raises(
            AuthorityPromotionIntegrityError,
            match="promotion_request_digest_mismatch",
        ):
            witness.read()
