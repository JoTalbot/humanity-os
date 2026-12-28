from __future__ import annotations

import pytest

from benchmarks.probe_sqlite_backup_checkpoint_interleave import run_probe


@pytest.mark.parametrize("pages_per_step", [1, 8])
def test_online_backup_remains_consistent_with_writer_and_passive_checkpoint(
    pages_per_step: int,
) -> None:
    result = run_probe(
        seed_rows=240,
        writer_rows=24,
        payload_bytes=512,
        pages_per_step=pages_per_step,
    )

    assert result["result"] == "PASS"
    assert result["writer_committed_during_backup"] is True
    assert result["passive_checkpoint_during_backup"]["busy"] == 0
    assert result["backup_integrity_check"] == "ok"
    assert result["backup_foreign_key_errors"] == 0
    assert result["backup_rows"] == result["source_rows"]
    assert result["transaction_boundary_invariant"] is True


@pytest.mark.parametrize(
    ("seed_rows", "writer_rows", "payload_bytes", "pages_per_step"),
    [(0, 1, 1, 1), (1, 0, 1, 1), (1, 1, 0, 1), (1, 1, 1, 0)],
)
def test_probe_rejects_non_positive_parameters(
    seed_rows: int, writer_rows: int, payload_bytes: int, pages_per_step: int
) -> None:
    with pytest.raises(ValueError, match="invalid_"):
        run_probe(
            seed_rows=seed_rows,
            writer_rows=writer_rows,
            payload_bytes=payload_bytes,
            pages_per_step=pages_per_step,
        )
