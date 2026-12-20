"""Measure WAL retention against wall-clock age of the oldest reader.

Each duration runs both a pinned-reader and no-reader control on fresh WAL DBs.
The writer commits continuously for the requested interval; checkpoint progress,
WAL bytes, commit count, and post-release checkpoint latency are recorded.
This is a local microbenchmark, not a production capacity test.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import time
from pathlib import Path

HOLD_SECONDS = (0.10, 0.30, 0.75)


def connect_writer(database: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(database, timeout=10)
    connection.execute("PRAGMA wal_autocheckpoint=0")
    return connection


def run_case(root: Path, hold_seconds: float, pinned: bool) -> dict[str, object]:
    label = "pinned" if pinned else "control"
    database = root / f"{label}-{int(hold_seconds * 1000)}ms.db"
    setup = sqlite3.connect(database)
    mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        raise RuntimeError(f"WAL mode unavailable: {mode!r}")
    setup.execute("PRAGMA wal_autocheckpoint=0")
    setup.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    setup.commit()
    setup.close()

    writer = connect_writer(database)
    reader: sqlite3.Connection | None = None
    if pinned:
        reader = sqlite3.connect(database, timeout=10)
        reader.execute("PRAGMA query_only=ON")
        reader.execute("BEGIN")
        assert reader.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0

    started = time.perf_counter()
    deadline = started + hold_seconds
    commits = 0
    while time.perf_counter() < deadline:
        writer.execute("INSERT INTO events(payload) VALUES (?)", (f"row-{commits}",))
        writer.commit()
        commits += 1
    elapsed = time.perf_counter() - started

    pinned_checkpoint = tuple(writer.execute(
        "PRAGMA wal_checkpoint(PASSIVE)"
    ).fetchone())
    wal_path = Path(f"{database}-wal")
    wal_bytes_before_release = wal_path.stat().st_size if wal_path.exists() else 0

    release_started = time.perf_counter()
    if reader is not None:
        reader.rollback()
        reader.close()
    release_checkpoint = tuple(writer.execute(
        "PRAGMA wal_checkpoint(TRUNCATE)"
    ).fetchone())
    recovery_seconds = time.perf_counter() - release_started
    final_rows = writer.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    writer.close()

    assert final_rows == commits
    assert release_checkpoint[1:] == (0, 0)
    if pinned:
        assert pinned_checkpoint[2] == 0
    else:
        assert pinned_checkpoint[2] == pinned_checkpoint[1]

    return {
        "reader_pinned": pinned,
        "requested_hold_seconds": hold_seconds,
        "observed_writer_interval_seconds": round(elapsed, 6),
        "writer_commits": commits,
        "checkpoint_before_release": pinned_checkpoint,
        "wal_bytes_before_release": wal_bytes_before_release,
        "truncate_checkpoint_after_release": release_checkpoint,
        "checkpoint_recovery_seconds": round(recovery_seconds, 6),
        "final_rows": final_rows,
    }


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="humanity-os-wal-wall-age-") as tmp:
        root = Path(tmp)
        results = []
        for duration in HOLD_SECONDS:
            results.append(run_case(root, duration, pinned=False))
            results.append(run_case(root, duration, pinned=True))

    print("PASS: wall-clock reader-age cases and no-reader controls completed")
    print(json.dumps({
        "durations_seconds": HOLD_SECONDS,
        "results": results,
        "caveats": [
            "Writer commit counts vary with host load and SQLite build.",
            "Recovery time measures a local TRUNCATE call, not production recovery SLO.",
            "WAL byte counts are fixture-specific and are not storage-growth projections."
        ]
    }, indent=2))


if __name__ == "__main__":
    main()
