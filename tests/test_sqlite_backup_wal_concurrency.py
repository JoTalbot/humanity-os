"""Regression coverage for online backup while a WAL writer commits."""

import sqlite3


def test_online_backup_restarts_consistently_after_concurrent_wal_commit(tmp_path):
    source_path = tmp_path / "source.db"
    backup_path = tmp_path / "backup.db"
    source = sqlite3.connect(source_path, isolation_level=None, timeout=5)
    source.execute("PRAGMA journal_mode=WAL")
    source.execute("PRAGMA wal_autocheckpoint=0")
    source.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
    payload = b"x" * 16_000
    source.executemany("INSERT INTO records(payload) VALUES(?)", [(payload,)] * 256)

    writer = sqlite3.connect(source_path, isolation_level=None, timeout=5)
    backup = sqlite3.connect(backup_path, isolation_level=None, timeout=5)
    injected = False
    progress_calls = 0
    checkpoint_results = []

    def progress(_status, _remaining, _total):
        nonlocal injected, progress_calls
        progress_calls += 1
        if injected:
            return
        injected = True
        writer.execute("BEGIN IMMEDIATE")
        writer.executemany(
            "INSERT INTO records(payload) VALUES(?)", [(b"concurrent",)] * 3
        )
        writer.execute("COMMIT")
        checkpoint_results.append(
            tuple(writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone())
        )

    try:
        source.backup(backup, pages=1, progress=progress, sleep=0.001)
        backup_count = backup.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        source_count = source.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        integrity = backup.execute("PRAGMA integrity_check").fetchone()[0]
        assert injected
        assert progress_calls > 1
        assert backup_count == source_count == 259
        assert integrity == "ok"
        assert len(checkpoint_results) == 1
        assert len(checkpoint_results[0]) == 3
    finally:
        backup.close()
        writer.close()
        source.close()
