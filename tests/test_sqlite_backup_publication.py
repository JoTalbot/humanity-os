from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from research_prototypes.sqlite_backup_publication import (
    PublicationDurabilityUncertain,
    find_stale_staging_files,
    publish_backup,
)


def _database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE item (value TEXT NOT NULL)")
        connection.execute("INSERT INTO item VALUES (?)", (value,))


def test_publish_backup_replaces_only_after_verified_copy(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "new")
    _database(destination, "old")

    publish_backup(source, destination)

    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == ("new",)
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert not list(tmp_path.glob(".backup.sqlite.*.staging"))


def test_replace_failure_preserves_previous_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "new")
    _database(destination, "old")

    def fail_replace(_source: str | Path, _destination: str | Path) -> None:
        raise OSError("injected_replace_failure")

    monkeypatch.setattr(
        "research_prototypes.sqlite_backup_publication.os.replace", fail_replace
    )
    with pytest.raises(OSError, match="injected_replace_failure"):
        publish_backup(source, destination)

    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == ("old",)
    assert not list(tmp_path.glob(".backup.sqlite.*.staging"))


def test_directory_fsync_failure_reports_visible_but_uncertain_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "new")
    _database(destination, "old")
    real_fsync = os.fsync
    calls = 0

    def fail_second_fsync(fd: int) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("injected_directory_fsync_failure")
        real_fsync(fd)

    monkeypatch.setattr(
        "research_prototypes.sqlite_backup_publication.os.fsync", fail_second_fsync
    )
    with pytest.raises(PublicationDurabilityUncertain):
        publish_backup(source, destination)

    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == ("new",)


def test_foreign_key_check_failure_preserves_destination_and_cleans_staging(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        connection.execute(
            "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id))"
        )
        connection.execute("INSERT INTO child VALUES (404)")
    _database(destination, "known-good")

    with pytest.raises(sqlite3.DatabaseError, match="backup_foreign_key_check_failed"):
        publish_backup(source, destination)

    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == (
            "known-good",
        )
    assert not list(tmp_path.glob(".backup.sqlite.*.staging"))
    assert not list(tmp_path.glob(".backup.sqlite.*.staging-*"))


def test_source_removed_after_preflight_is_not_recreated_or_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "new")
    _database(destination, "known-good")
    real_connect = sqlite3.connect

    def remove_source_before_open(database: object, *args: object, **kwargs: object):
        if isinstance(database, str) and database.startswith(source.as_uri()):
            source.unlink()
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(
        "research_prototypes.sqlite_backup_publication.sqlite3.connect",
        remove_source_before_open,
    )

    with pytest.raises(sqlite3.OperationalError):
        publish_backup(source, destination)

    assert not source.exists()
    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == (
            "known-good",
        )
    assert not list(tmp_path.glob(".backup.sqlite.*.staging"))
    assert not list(tmp_path.glob(".backup.sqlite.*.staging-*"))


def test_read_only_source_uri_supports_reserved_path_characters(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source #1 ? snapshot.sqlite"
    destination = tmp_path / "backup #1 ? copy.sqlite"
    _database(source, "uri-safe")

    publish_backup(source, destination)

    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == (
            "uri-safe",
        )
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_source_and_destination_must_differ(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    _database(source, "same")

    with pytest.raises(ValueError, match="source_and_destination_must_differ"):
        publish_backup(source, source)


def test_hard_link_alias_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "same")
    try:
        os.link(source, destination)
    except (NotImplementedError, OSError):
        pytest.skip("hard links are unavailable on this filesystem")

    with pytest.raises(ValueError, match="source_and_destination_must_differ"):
        publish_backup(source, destination)

    with sqlite3.connect(source) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == ("same",)


def test_symlink_alias_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "same")
    try:
        destination.symlink_to(source)
    except (NotImplementedError, OSError):
        pytest.skip("symlinks are unavailable on this filesystem")

    with pytest.raises(ValueError, match="source_and_destination_must_differ"):
        publish_backup(source, destination)

    assert destination.is_symlink()
    with sqlite3.connect(source) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == ("same",)


def test_missing_source_does_not_publish_empty_database(tmp_path: Path) -> None:
    source = tmp_path / "missing.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(destination, "old")

    with pytest.raises(FileNotFoundError):
        publish_backup(source, destination)

    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == ("old",)
    assert not list(tmp_path.glob(".backup.sqlite.*.staging"))


def test_stale_staging_scan_reports_old_regular_files_without_mutation(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "backup.sqlite"
    stale = tmp_path / ".backup.sqlite.abandoned.staging"
    recent = tmp_path / ".backup.sqlite.active.staging"
    unrelated = tmp_path / ".other.sqlite.abandoned.staging"
    stale.write_bytes(b"orphan")
    recent.write_bytes(b"active")
    unrelated.write_bytes(b"unrelated")
    os.utime(stale, (100.0, 100.0))
    os.utime(recent, (950.0, 950.0))
    os.utime(unrelated, (100.0, 100.0))

    result = find_stale_staging_files(
        destination, older_than_seconds=100.0, now=1000.0
    )

    assert result == (stale,)
    assert stale.read_bytes() == b"orphan"
    assert recent.read_bytes() == b"active"
    assert unrelated.read_bytes() == b"unrelated"


def test_stale_staging_scan_ignores_symlinks_and_rejects_negative_age(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "backup.sqlite"
    target = tmp_path / "target"
    link = tmp_path / ".backup.sqlite.link.staging"
    target.write_bytes(b"do-not-follow")
    try:
        link.symlink_to(target)
    except (NotImplementedError, OSError):
        pytest.skip("symlinks are unavailable on this filesystem")
    os.utime(target, (100.0, 100.0))

    assert find_stale_staging_files(
        destination, older_than_seconds=10.0, now=1000.0
    ) == ()
    with pytest.raises(
        ValueError, match="older_than_seconds_must_be_finite_and_non_negative"
    ):
        find_stale_staging_files(destination, older_than_seconds=-1.0)


@pytest.mark.parametrize("age", [float("nan"), float("inf"), float("-inf")])
def test_stale_staging_scan_rejects_non_finite_age(
    tmp_path: Path, age: float
) -> None:
    with pytest.raises(
        ValueError, match="older_than_seconds_must_be_finite_and_non_negative"
    ):
        find_stale_staging_files(
            tmp_path / "backup.sqlite", older_than_seconds=age
        )


@pytest.mark.parametrize("timestamp", [float("nan"), float("inf"), float("-inf")])
def test_stale_staging_scan_rejects_non_finite_now(
    tmp_path: Path, timestamp: float
) -> None:
    with pytest.raises(ValueError, match="now_must_be_finite"):
        find_stale_staging_files(
            tmp_path / "backup.sqlite",
            older_than_seconds=10.0,
            now=timestamp,
        )


def test_stale_staging_scan_tolerates_parent_disappearing_after_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "backup.sqlite"

    def missing_directory(_self: Path):
        raise FileNotFoundError("injected_parent_disappearance")

    monkeypatch.setattr(Path, "iterdir", missing_directory)

    assert find_stale_staging_files(
        destination, older_than_seconds=10.0, now=1000.0
    ) == ()



def test_publish_backup_includes_committed_wal_frames_before_checkpoint(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source-wal.sqlite"
    destination = tmp_path / "backup-wal.sqlite"
    writer = sqlite3.connect(source)
    try:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("CREATE TABLE item (value TEXT NOT NULL)")
        writer.execute("INSERT INTO item VALUES ('committed-in-wal')")
        writer.commit()

        wal_file = Path(f"{source}-wal")
        assert wal_file.exists() and wal_file.stat().st_size > 32

        publish_backup(source, destination)

        with sqlite3.connect(destination) as backup:
            assert backup.execute("SELECT value FROM item").fetchone() == (
                "committed-in-wal",
            )
            assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        writer.close()

def test_staging_file_fsync_failure_preserves_previous_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "backup.sqlite"
    _database(source, "new")
    _database(destination, "known-good")

    def fail_fsync(_descriptor: int) -> None:
        raise OSError("injected_staging_file_fsync_failure")

    monkeypatch.setattr(
        "research_prototypes.sqlite_backup_publication.os.fsync", fail_fsync
    )
    with pytest.raises(OSError, match="injected_staging_file_fsync_failure"):
        publish_backup(source, destination)

    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM item").fetchone() == (
            "known-good",
        )
    assert not list(tmp_path.glob(".backup.sqlite.*.staging"))
    assert not list(tmp_path.glob(".backup.sqlite.*.staging-*"))
