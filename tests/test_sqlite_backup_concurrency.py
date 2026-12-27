"""Contract tests for the research-only SQLite backup contention probe."""
import sqlite3

import pytest

from benchmarks.prototype_sqlite_backup_concurrency import (
    advance_generation,
    backup_with_interleaved_writer,
    initialize_database,
    run_case,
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

def test_snapshot_verification_rejects_empty_entries_table(tmp_path):
    destination = tmp_path / "empty.sqlite"
    with sqlite3.connect(destination) as connection:
        connection.executescript(
            """
            CREATE TABLE metadata (
                singleton INTEGER PRIMARY KEY,
                generation INTEGER NOT NULL
            );
            INSERT INTO metadata VALUES (1, 0);
            CREATE TABLE entries (
                id INTEGER PRIMARY KEY,
                generation INTEGER NOT NULL,
                payload TEXT NOT NULL
            );
            """
        )

    with pytest.raises(sqlite3.DatabaseError, match="entries table is empty"):
        verify_snapshot(destination)


@pytest.mark.parametrize("repeats", [0, -1, True])
def test_benchmark_rejects_invalid_repeat_count(repeats):
    with pytest.raises(ValueError, match="repeats must be a positive integer"):
        run_case(rows=2, payload_bytes=1, repeats=repeats)
