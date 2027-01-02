from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

import research_prototypes.sqlite_backup_generations as generations
from research_prototypes.sqlite_backup_generations import (
    open_published_snapshot,
    publish_generation,
)


def _write_database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS item (value TEXT NOT NULL)"
        )
        connection.execute("DELETE FROM item")
        connection.execute("INSERT INTO item VALUES (?)", (value,))


def _current_generation(store: Path) -> str:
    manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))
    return manifest["generation"]


def _published_value(store: Path) -> str:
    with open_published_snapshot(store) as connection:
        return connection.execute("SELECT value FROM item").fetchone()[0]


def test_retry_after_post_replace_fsync_error_publishes_a_second_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.sqlite"
    store = tmp_path / "backups"
    _write_database(source, "initial")
    publish_generation(source, store)

    original_fsync_directory = generations._fsync_directory
    calls = 0

    def fail_after_manifest_replace(directory: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("ambiguous acknowledgement after manifest replacement")
        original_fsync_directory(directory)

    monkeypatch.setattr(generations, "_fsync_directory", fail_after_manifest_replace)
    _write_database(source, "requested")
    with pytest.raises(OSError, match="ambiguous acknowledgement"):
        publish_generation(source, store)

    first_attempt_generation = _current_generation(store)
    assert _published_value(store) == "requested"

    # A caller that treats the exception as a failed publication and retries
    # gets a new generation, because the API has no operation/idempotency key.
    monkeypatch.setattr(generations, "_fsync_directory", original_fsync_directory)
    retry_generation = publish_generation(source, store)

    assert retry_generation.name != first_attempt_generation
    assert _current_generation(store) == retry_generation.name
    assert _published_value(store) == "requested"
    assert len(list(store.glob("generation-*.sqlite"))) == 3
