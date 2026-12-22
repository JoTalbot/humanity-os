"""Synthetic regression probe for compare-wide SQLite snapshot consistency.

This is an engine-independent SQLite semantics fixture, not a ReasoningEngine
integration test or a production benchmark.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path
from typing import Callable


def initialize(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        if mode.lower() != "wal":
            raise RuntimeError(f"WAL mode unavailable: {mode}")
        connection.execute(
            "CREATE TABLE generations (root_id TEXT PRIMARY KEY, generation INTEGER NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO generations(root_id, generation) VALUES (?, 1)",
            [("hypothesis-a",), ("hypothesis-b",)],
        )
        connection.commit()
    finally:
        connection.close()


def read_generation(connection: sqlite3.Connection, root_id: str) -> int:
    row = connection.execute(
        "SELECT generation FROM generations WHERE root_id = ?", (root_id,)
    ).fetchone()
    if row is None:
        raise LookupError(root_id)
    return int(row[0])


def commit_generation(path: Path, generation: int) -> None:
    writer = sqlite3.connect(path, timeout=5)
    try:
        writer.execute(
            "UPDATE generations SET generation = ? WHERE root_id IN (?, ?)",
            (generation, "hypothesis-a", "hypothesis-b"),
        )
        writer.commit()
    finally:
        writer.close()


def independent_compare(
    path: Path,
    connect: Callable[..., sqlite3.Connection],
    after_first_read: Callable[[], None],
) -> list[int]:
    observed: list[int] = []
    for index, root_id in enumerate(("hypothesis-a", "hypothesis-b")):
        reader = connect(path, timeout=5)
        try:
            observed.append(read_generation(reader, root_id))
        finally:
            reader.close()
        if index == 0:
            after_first_read()
    return observed


def shared_compare(
    path: Path,
    connect: Callable[..., sqlite3.Connection],
    after_first_read: Callable[[], None],
) -> list[int]:
    reader = connect(path, timeout=5)
    try:
        reader.execute("PRAGMA query_only = ON")
        reader.execute("BEGIN")
        observed = [read_generation(reader, "hypothesis-a")]
        after_first_read()
        observed.append(read_generation(reader, "hypothesis-b"))
        try:
            reader.execute(
                "INSERT INTO generations(root_id, generation) VALUES ('forbidden', 1)"
            )
        except sqlite3.OperationalError:
            pass
        else:
            raise AssertionError("query_only session unexpectedly accepted a write")
        return observed
    finally:
        if reader.in_transaction:
            reader.rollback()
        reader.close()


def main() -> None:
    with tempfile.TemporaryDirectory(
        prefix="humanity-os-compare-snapshot-"
    ) as directory:
        path = Path(directory) / "compare.sqlite3"
        initialize(path)
        independent_opens = 0

        def independent_connect(
            database: str | Path, *, timeout: float
        ) -> sqlite3.Connection:
            nonlocal independent_opens
            independent_opens += 1
            return sqlite3.connect(database, timeout=timeout)

        independent = independent_compare(
            path,
            independent_connect,
            lambda: commit_generation(path, 2),
        )
        assert independent == [1, 2], independent
        assert independent_opens == 2, independent_opens

        reset = sqlite3.connect(path)
        try:
            reset.execute("UPDATE generations SET generation = 1")
            reset.commit()
        finally:
            reset.close()

        shared_opens = 0

        def shared_connect(
            database: str | Path, *, timeout: float
        ) -> sqlite3.Connection:
            nonlocal shared_opens
            shared_opens += 1
            return sqlite3.connect(database, timeout=timeout)

        shared = shared_compare(
            path,
            shared_connect,
            lambda: commit_generation(path, 3),
        )
        assert shared == [1, 1], shared
        assert shared_opens == 1, shared_opens

        fresh = sqlite3.connect(path)
        try:
            fresh_values = [
                read_generation(fresh, root_id)
                for root_id in ("hypothesis-a", "hypothesis-b")
            ]
        finally:
            fresh.close()
        assert fresh_values == [3, 3], fresh_values

    print(
        "PASS: independent alternatives split generations [1, 2]; "
        "one query-only shared snapshot observes [1, 1]; "
        "fresh reader observes committed writer state [3, 3]; "
        "connection opens 2 -> 1"
    )


if __name__ == "__main__":
    main()
