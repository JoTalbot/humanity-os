"""Research probe for SQLite INTEGER generation-counter exhaustion.

Demonstrates why ``generation + 1`` needs an explicit upper-bound guard:
SQLite promotes overflowing signed 64-bit integer arithmetic to REAL. The
safe helper fails closed before changing ledger data or generation.
"""
from __future__ import annotations

import sqlite3

MAX_SQLITE_INTEGER = (1 << 63) - 1


class GenerationExhausted(RuntimeError):
    """The monotonic generation cannot advance without leaving INTEGER range."""


def unsafe_increment_type() -> str:
    """Return SQLite's storage class after an unchecked signed-64-bit overflow."""
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE generation (value INTEGER NOT NULL CHECK (value >= 0))")
    connection.execute("INSERT INTO generation VALUES (?)", (MAX_SQLITE_INTEGER,))
    connection.execute("UPDATE generation SET value = value + 1")
    result = str(connection.execute("SELECT typeof(value) FROM generation").fetchone()[0])
    connection.close()
    return result


def advance_generation(connection: sqlite3.Connection) -> int:
    """Advance one row atomically, rejecting exhaustion without type promotion."""
    cursor = connection.execute(
        "UPDATE ledger_generation SET generation = generation + 1 "
        "WHERE singleton = 1 AND typeof(generation) = 'integer' "
        "AND generation >= 0 AND generation < ?",
        (MAX_SQLITE_INTEGER,),
    )
    if cursor.rowcount != 1:
        raise GenerationExhausted("generation_counter_exhausted_or_invalid")
    row = connection.execute(
        "SELECT generation, typeof(generation) FROM ledger_generation WHERE singleton = 1"
    ).fetchone()
    if row is None or row[1] != "integer":
        raise GenerationExhausted("generation_counter_not_integer")
    return int(row[0])


def main() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE ledger_generation (singleton INTEGER PRIMARY KEY, generation INTEGER NOT NULL)"
    )
    connection.execute("INSERT INTO ledger_generation VALUES (1, ?)", (MAX_SQLITE_INTEGER,))
    try:
        advance_generation(connection)
    except GenerationExhausted as error:
        safe_result = str(error)
    else:
        raise AssertionError("generation exhaustion unexpectedly succeeded")
    print({"unchecked_storage_class": unsafe_increment_type(), "guarded_result": safe_result})
    connection.close()


if __name__ == "__main__":
    main()
