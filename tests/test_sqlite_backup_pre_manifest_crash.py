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
        connection.execute("CREATE TABLE IF NOT EXISTS item (value TEXT NOT NULL)")
        connection.execute("DELETE FROM item")
        connection.execute("INSERT INTO item VALUES (?)", (value,))


def _snapshot_value(store: Path) -> str:
    with open_published_snapshot(store) as connection:
        return connection.execute("SELECT value FROM item").fetchone()[0]


def test_failure_before_manifest_replace_keeps_old_pointer_and_orphans_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.sqlite"
    store = tmp_path / "backups"
    _write_database(source, "previous")
    publish_generation(source, store)
    previous_manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))
    assert _snapshot_value(store) == "previous"

    _write_database(source, "next")
    original_replace = generations.os.replace

    def fail_before_pointer_replace(source_path, destination_path) -> None:
        if Path(destination_path).name == "CURRENT.json":
            raise OSError("injected failure before manifest replacement")
        original_replace(source_path, destination_path)

    monkeypatch.setattr(generations.os, "replace", fail_before_pointer_replace)
    with pytest.raises(OSError, match="before manifest replacement"):
        publish_generation(source, store)

    current_manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))
    assert current_manifest == previous_manifest
    assert _snapshot_value(store) == "previous"

    generations_on_disk = list(store.glob("generation-*.sqlite"))
    assert len(generations_on_disk) == 2
    orphan = next(path for path in generations_on_disk if path.name != previous_manifest["generation"])
    with sqlite3.connect(orphan) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("SELECT value FROM item").fetchone() == ("next",)
