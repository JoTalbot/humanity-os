from __future__ import annotations

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import research_prototypes.sqlite_backup_generations as generations
from research_prototypes.sqlite_backup_generations import publish_generation


def _write_database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE item (value TEXT NOT NULL)")
        connection.execute("INSERT INTO item VALUES (?)", (value,))


def test_concurrent_publishers_both_succeed_but_only_one_is_current(
    tmp_path: Path, monkeypatch
) -> None:
    store = tmp_path / "backups"
    initial = tmp_path / "initial.sqlite"
    first = tmp_path / "first.sqlite"
    second = tmp_path / "second.sqlite"
    _write_database(initial, "initial")
    _write_database(first, "first")
    _write_database(second, "second")
    publish_generation(initial, store)

    original_replace = generations.os.replace
    manifest_barrier = threading.Barrier(2)

    def synchronize_manifest_replacements(source, destination) -> None:
        if Path(destination).name == "CURRENT.json":
            manifest_barrier.wait(timeout=5)
        original_replace(source, destination)

    monkeypatch.setattr(generations.os, "replace", synchronize_manifest_replacements)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(publish_generation, first, store)
        second_future = executor.submit(publish_generation, second, store)
        first_generation = first_future.result(timeout=10)
        second_generation = second_future.result(timeout=10)

    assert first_generation != second_generation
    assert first_generation.is_file()
    assert second_generation.is_file()

    manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))
    assert manifest["generation"] in {
        first_generation.name,
        second_generation.name,
    }
    assert len(list(store.glob("generation-*.sqlite"))) == 3
