"""Regression tests for SQLite signed-64-bit generation exhaustion."""
from __future__ import annotations

import sqlite3

import pytest

from benchmarks.probe_sqlite_generation_overflow import (
    MAX_SQLITE_INTEGER,
    GenerationExhausted,
    advance_generation,
    unsafe_increment_type,
)


def test_unchecked_sqlite_integer_overflow_promotes_to_real():
    assert unsafe_increment_type() == "real"


def test_generation_increment_fails_closed_at_maximum_without_mutation():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE ledger_generation (singleton INTEGER PRIMARY KEY, generation INTEGER NOT NULL)"
    )
    connection.execute("INSERT INTO ledger_generation VALUES (1, ?)", (MAX_SQLITE_INTEGER,))
    with pytest.raises(GenerationExhausted, match="generation_counter_exhausted_or_invalid"):
        advance_generation(connection)
    assert connection.execute(
        "SELECT generation, typeof(generation) FROM ledger_generation WHERE singleton = 1"
    ).fetchone() == (MAX_SQLITE_INTEGER, "integer")
    connection.close()


def test_generation_increment_succeeds_at_last_safe_value():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE ledger_generation (singleton INTEGER PRIMARY KEY, generation INTEGER NOT NULL)"
    )
    connection.execute("INSERT INTO ledger_generation VALUES (1, ?)", (MAX_SQLITE_INTEGER - 1,))
    assert advance_generation(connection) == MAX_SQLITE_INTEGER
    assert connection.execute(
        "SELECT typeof(generation) FROM ledger_generation WHERE singleton = 1"
    ).fetchone() == ("integer",)
    connection.close()


@pytest.mark.parametrize(
    ("invalid_value", "expected_storage_class"),
    [
        pytest.param(1.5, "real", id="real"),
        pytest.param("1", "text", id="text"),
        pytest.param(None, "null", id="null"),
    ],
)
def test_generation_increment_rejects_non_integer_storage_without_mutation(
    invalid_value, expected_storage_class
):
    connection = sqlite3.connect(":memory:")
    # Deliberately omit column affinity so malformed SQLite storage classes persist.
    connection.execute(
        "CREATE TABLE ledger_generation (singleton INTEGER PRIMARY KEY, generation)"
    )
    connection.execute("INSERT INTO ledger_generation VALUES (1, ?)", (invalid_value,))
    with pytest.raises(GenerationExhausted, match="generation_counter_exhausted_or_invalid"):
        advance_generation(connection)
    assert connection.execute(
        "SELECT generation, typeof(generation) FROM ledger_generation WHERE singleton = 1"
    ).fetchone() == (invalid_value, expected_storage_class)
    connection.close()


def test_generation_increment_rejects_missing_or_negative_counter():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE ledger_generation (singleton INTEGER PRIMARY KEY, generation)"
    )
    with pytest.raises(GenerationExhausted, match="generation_counter_exhausted_or_invalid"):
        advance_generation(connection)
    connection.execute("INSERT INTO ledger_generation VALUES (1, -1)")
    with pytest.raises(GenerationExhausted, match="generation_counter_exhausted_or_invalid"):
        advance_generation(connection)
    connection.close()


def test_generation_exhaustion_rolls_back_associated_ledger_mutation():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE ledger_generation (singleton INTEGER PRIMARY KEY, generation INTEGER NOT NULL)"
    )
    connection.execute("CREATE TABLE ledger_entry (entry_id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
    connection.execute("INSERT INTO ledger_generation VALUES (1, ?)", (MAX_SQLITE_INTEGER,))
    connection.execute("INSERT INTO ledger_entry VALUES (1, 'before')")
    connection.commit()

    connection.execute("BEGIN")
    connection.execute("UPDATE ledger_entry SET value = 'after' WHERE entry_id = 1")
    with pytest.raises(GenerationExhausted):
        advance_generation(connection)
    connection.rollback()

    assert connection.execute(
        "SELECT value FROM ledger_entry WHERE entry_id = 1"
    ).fetchone() == ("before",)
    assert connection.execute(
        "SELECT generation, typeof(generation) FROM ledger_generation WHERE singleton = 1"
    ).fetchone() == (MAX_SQLITE_INTEGER, "integer")
    connection.close()
