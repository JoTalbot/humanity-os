"""Measure WAL retention as the oldest active snapshot ages under short readers.

Each age scenario uses a fresh temporary database. A long-lived reader pins the
initial snapshot while short readers repeatedly open, observe, and close around
writer commits. This isolates snapshot age in commit-count units; it is not a
production throughput or wall-clock benchmark.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

SNAPSHOT_AGES = (8, 32, 96)
SHORT_READER_INTERVAL = 8
WRITES_AFTER_RELEASE = 32


def run_scenario(root: Path, snapshot_age: int) -> dict[str, object]:
    database = root / f"snapshot-age-{snapshot_age}.db"
    setup = sqlite3.connect(database)
    mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        raise RuntimeError(f"WAL mode unavailable: {mode!r}")
    setup.execute("PRAGMA wal_autocheckpoint=0")
    setup.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    setup.commit()
    setup.close()

    writer = sqlite3.connect(database, timeout=10)
    writer.execute("PRAGMA wal_autocheckpoint=0")
    oldest = sqlite3.connect(database, timeout=10)
    oldest.execute("PRAGMA query_only=ON")
    oldest.execute("BEGIN")
    initial_rows = oldest.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert initial_rows == 0

    short_reader_checks = 0
    try:
        for index in range(snapshot_age):
            if index % SHORT_READER_INTERVAL == 0:
                short = sqlite3.connect(database, timeout=10)
                short.execute("PRAGMA query_only=ON")
                short.execute("BEGIN")
                before = short.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                writer.execute(
                    "INSERT INTO events(payload) VALUES (?)",
                    (f"pinned-{index}",),
                )
                writer.commit()
                after = short.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                assert before == after
                short.rollback()
                short.close()
                short_reader_checks += 1
            else:
                writer.execute(
                    "INSERT INTO events(payload) VALUES (?)",
                    (f"pinned-{index}",),
                )
                writer.commit()

        oldest_view = oldest.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert oldest_view == 0
        pinned_checkpoint = tuple(writer.execute(
            "PRAGMA wal_checkpoint(PASSIVE)"
        ).fetchone())
        wal_path = Path(f"{database}-wal")
        wal_bytes_pinned = wal_path.stat().st_size if wal_path.exists() else 0

        oldest.rollback()
        oldest.close()
        released_checkpoint = tuple(writer.execute(
            "PRAGMA wal_checkpoint(PASSIVE)"
        ).fetchone())

        for index in range(WRITES_AFTER_RELEASE):
            writer.execute(
                "INSERT INTO events(payload) VALUES (?)",
                (f"released-{index}",),
            )
            writer.commit()
            if (index + 1) % SHORT_READER_INTERVAL == 0:
                writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()

        final_checkpoint = tuple(writer.execute(
            "PRAGMA wal_checkpoint(TRUNCATE)"
        ).fetchone())
        final_rows = writer.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        expected_rows = snapshot_age + WRITES_AFTER_RELEASE
        assert final_rows == expected_rows
        assert final_checkpoint[1:] == (0, 0)

        return {
            "oldest_snapshot_age_commits": snapshot_age,
            "short_reader_checks": short_reader_checks,
            "oldest_reader_rows_seen": oldest_view,
            "checkpoint_while_oldest_active": pinned_checkpoint,
            "wal_bytes_while_oldest_active": wal_bytes_pinned,
            "checkpoint_immediately_after_oldest_release": released_checkpoint,
            "writes_after_release": WRITES_AFTER_RELEASE,
            "final_checkpoint_truncate": final_checkpoint,
            "final_rows": final_rows,
        }
    finally:
        try:
            oldest.close()
        except sqlite3.Error:
            pass
        writer.close()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-snapshot-age-") as tmp:
        results = [
            run_scenario(Path(tmp), age)
            for age in SNAPSHOT_AGES
        ]

    assert all(
        tuple(row["checkpoint_while_oldest_active"])[2] == 0
        for row in results
    )
    assert all(
        tuple(row["checkpoint_immediately_after_oldest_release"])[2]
        == row["oldest_snapshot_age_commits"]
        for row in results
    )
    print("PASS: oldest-snapshot age pins checkpoint; release permits catch-up")
    print(json.dumps({
        "short_reader_interval_commits": SHORT_READER_INTERVAL,
        "results": results,
        "interpretation": [
            "Short readers repeatedly opened and closed while the oldest snapshot remained active.",
            "Checkpoint progress stayed pinned until the oldest reader ended.",
            "After release, PASSIVE checkpoint caught up to all frames accumulated so far.",
            "WAL byte counts are runtime-dependent and are not storage-growth projections."
        ]
    }, indent=2))


if __name__ == "__main__":
    main()
