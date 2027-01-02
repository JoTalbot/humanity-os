from __future__ import annotations

import sqlite3
from itertools import pairwise


def test_online_backup_restarts_after_write_from_second_connection(tmp_path):
    source_path = tmp_path / "source.db"
    backup_path = tmp_path / "backup.db"

    source = sqlite3.connect(source_path)
    source.execute("PRAGMA journal_mode=WAL")
    source.execute(
        "CREATE TABLE records (id INTEGER PRIMARY KEY, payload TEXT NOT NULL, revision INTEGER NOT NULL)"
    )
    source.executemany(
        "INSERT INTO records(payload, revision) VALUES (?, 0)",
        [(f"{index}:" + "x" * 3000,) for index in range(500)],
    )
    source.commit()

    writer = sqlite3.connect(source_path, timeout=2)
    destination = sqlite3.connect(backup_path)
    progress: list[tuple[int, int, int]] = []
    write_committed = False

    def on_progress(status: int, remaining: int, total: int) -> None:
        nonlocal write_committed
        progress.append((status, remaining, total))
        if len(progress) == 3 and not write_committed:
            writer.execute("UPDATE records SET revision = 1 WHERE id = 1")
            writer.commit()
            write_committed = True

    try:
        source.backup(destination, pages=1, progress=on_progress, sleep=0)
        destination.close()
        destination = sqlite3.connect(backup_path)

        # A second connection invalidates the in-progress source snapshot.
        # SQLite restarts the backup step sequence; the remaining-page count
        # therefore moves backwards before the operation completes.
        remaining = [item[1] for item in progress]
        assert write_committed
        assert any(after > before for before, after in pairwise(remaining))
        assert progress[-1][0] == sqlite3.SQLITE_DONE
        assert progress[-1][1] == 0

        assert destination.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert destination.execute("SELECT COUNT(*) FROM records").fetchone() == (500,)
        assert destination.execute(
            "SELECT revision FROM records WHERE id = 1"
        ).fetchone() == (1,)
    finally:
        destination.close()
        writer.close()
        source.close()
