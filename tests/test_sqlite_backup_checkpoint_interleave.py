from __future__ import annotations

import sqlite3

import pytest

from benchmarks.probe_sqlite_backup_checkpoint_interleave import (
    _records_digest,
    run_probe,
)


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
    assert result["record_content_matches"] is True
    assert result["record_digest_algorithm"] == "sha256-framed-v1"
    assert result["source_record_digest"] == result["backup_record_digest"]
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


def test_record_digest_detects_payload_changes_even_when_row_count_is_unchanged() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE records (batch_id INTEGER, ordinal INTEGER, payload TEXT)"
    )
    connection.execute("INSERT INTO records VALUES (1, 0, 'original')")
    original_digest = _records_digest(connection)

    connection.execute("UPDATE records SET payload='tampered' WHERE batch_id=1")
    changed_digest = _records_digest(connection)

    assert changed_digest != original_digest
    connection.close()


@pytest.mark.parametrize(
    ("batch_id", "ordinal", "payload"),
    [
        (1.5, 0, "fractional batch identifier"),
        (1, 1.5, "fractional ordinal"),
        (1, 0, sqlite3.Binary(b"not text")),
    ],
)
def test_record_digest_rejects_noncanonical_sqlite_storage_classes(
    batch_id: object, ordinal: object, payload: object
) -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE records (batch_id, ordinal, payload)"
    )
    connection.execute(
        "INSERT INTO records VALUES (?, ?, ?)", (batch_id, ordinal, payload)
    )

    with pytest.raises(ValueError, match="invalid_record_"):
        _records_digest(connection)

    connection.close()


def test_record_digest_is_stable_across_insertion_orders_and_utf8_payloads() -> None:
    records = [
        (2, 1, "naïve 雪"),
        (1, 3, "café"),
        (1, 0, "plain"),
    ]
    first = sqlite3.connect(":memory:")
    second = sqlite3.connect(":memory:")
    for connection in (first, second):
        connection.execute(
            "CREATE TABLE records (batch_id INTEGER, ordinal INTEGER, payload TEXT)"
        )
    first.executemany("INSERT INTO records VALUES (?, ?, ?)", records)
    second.executemany("INSERT INTO records VALUES (?, ?, ?)", reversed(records))

    assert _records_digest(first) == _records_digest(second)

    first.close()
    second.close()


def test_record_digest_rejects_text_that_is_not_valid_utf8() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE records (batch_id, ordinal, payload)")
    connection.execute(
        "INSERT INTO records VALUES (1, 0, CAST(X'80' AS TEXT))"
    )

    # SQLite's default text decoder rejects malformed UTF-8 before Python can
    # receive a str; the probe must fail rather than hash replacement text.
    with pytest.raises(sqlite3.OperationalError):
        _records_digest(connection)

    connection.close()



def test_record_digest_detects_identity_changes_with_same_row_count() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE records (batch_id INTEGER, ordinal INTEGER, payload TEXT)"
    )
    connection.executemany(
        "INSERT INTO records VALUES (?, ?, ?)",
        [(1, 0, "same"), (1, 1, "same")],
    )
    original_digest = _records_digest(connection)

    connection.execute(
        "UPDATE records SET ordinal=2 WHERE batch_id=1 AND ordinal=1"
    )

    assert connection.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 2
    assert _records_digest(connection) != original_digest
    connection.close()


def test_record_digest_streams_across_multiple_fetch_batches() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE records (batch_id INTEGER, ordinal INTEGER, payload TEXT)"
    )
    connection.executemany(
        "INSERT INTO records VALUES (1, ?, ?)",
        ((index, f"payload-{index}") for index in range(513)),
    )

    digest = _records_digest(connection)

    assert len(digest) == 64
    assert digest == _records_digest(connection)
    connection.close()
