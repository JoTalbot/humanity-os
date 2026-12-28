from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from research_prototypes.sqlite_backup_generations import (
    open_published_snapshot,
    publish_generation,
)


def _database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS item (value TEXT NOT NULL)")
        connection.execute("DELETE FROM item")
        connection.execute("INSERT INTO item VALUES (?)", (value,))


def _value(directory: Path) -> str:
    with open_published_snapshot(directory) as connection:
        return connection.execute("SELECT value FROM item").fetchone()[0]


def test_manifest_switch_keeps_existing_reader_on_old_immutable_generation(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.sqlite"
    store = tmp_path / "backups"
    _database(source, "generation-one")
    first_generation = publish_generation(source, store)

    with open_published_snapshot(store) as old_reader:
        _database(source, "generation-two")
        second_generation = publish_generation(source, store)

        assert first_generation != second_generation
        assert old_reader.execute("SELECT value FROM item").fetchone() == (
            "generation-one",
        )
        assert _value(store) == "generation-two"


def test_crash_before_manifest_switch_leaves_previous_generation_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import research_prototypes.sqlite_backup_generations as generations

    source = tmp_path / "source.sqlite"
    store = tmp_path / "backups"
    _database(source, "stable")
    publish_generation(source, store)
    original_replace = generations.os.replace

    def fail_manifest_replace(source_path: str | Path, destination_path: str | Path) -> None:
        if Path(destination_path).name == "CURRENT.json":
            raise OSError("simulated crash before manifest replacement")
        original_replace(source_path, destination_path)

    monkeypatch.setattr(generations.os, "replace", fail_manifest_replace)
    _database(source, "not-published")
    with pytest.raises(OSError, match="simulated crash"):
        publish_generation(source, store)

    assert _value(store) == "stable"
    assert len(list(store.glob("generation-*.sqlite"))) == 2


def test_manifest_rejects_path_traversal_and_digest_tampering(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    store = tmp_path / "backups"
    _database(source, "trusted")
    generation = publish_generation(source, store)
    manifest_path = store / "CURRENT.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    manifest["generation"] = "../outside.sqlite"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid_generation_name"):
        with open_published_snapshot(store):
            pass

    manifest["generation"] = generation.name
    manifest["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="digest_mismatch"):
        with open_published_snapshot(store):
            pass
