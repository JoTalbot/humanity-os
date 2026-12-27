"""Contract tests for the research-only SQLite backup contention probe."""
import sqlite3

import pytest

from benchmarks.prototype_sqlite_backup_concurrency import (
    advance_generation,
    backup_with_interleaved_writer,
    initialize_database,
    verify_snapshot,
)


def test_backup_is_a_consistent_snapshot_when_writer_commits_mid_copy(tmp_path):
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    initialize_database(source, rows=120, payload_bytes=8_192)

    result = backup_with_interleaved_writer(source, destination, pages_per_step=1)

    assert result["progress_callbacks"] > 1
    assert result["writer_commit_ms"] >= 0
    assert result["snapshot"]["integrity"] == "ok"
    assert result["snapshot"]["rows"] == 120
    assert result["snapshot"]["consistent"] is True
    assert result["snapshot"]["generation"] == 1
    assert verify_snapshot(destination)["consistent"] is True


def test_backup_without_writer_preserves_generation_invariant(tmp_path):
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    initialize_database(source, rows=5, payload_bytes=32)
    advance_generation(source, 3)

    with sqlite3.connect(source) as source_connection, sqlite3.connect(
        destination
    ) as destination_connection:
        source_connection.backup(destination_connection)

    snapshot = verify_snapshot(destination)
    assert snapshot["generation"] == 3
    assert snapshot["minimum_row_generation"] == 3
    assert snapshot["maximum_row_generation"] == 3
    assert snapshot["consistent"] is True


@pytest.mark.parametrize(
    ("rows", "payload_bytes"),
    [(1, 10), (True, 10), (10, 0), (10, 16_385), (10, True)],
)
def test_initializer_rejects_invalid_bounds(tmp_path, rows, payload_bytes):
    with pytest.raises(ValueError):
        initialize_database(
            tmp_path / "invalid.sqlite",
            rows=rows,
            payload_bytes=payload_bytes,
        )


def test_generation_writer_rejects_boolean_and_non_positive_values(tmp_path):
    source = tmp_path / "source.sqlite"
    initialize_database(source, rows=2)
    for generation in (True, 0, -1, "2"):
        with pytest.raises(ValueError):
            advance_generation(source, generation)
