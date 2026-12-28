from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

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


def test_process_exit_before_manifest_replace_preserves_previous_generation(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.sqlite"
    store = tmp_path / "backups"
    _write_database(source, "previous")
    publish_generation(source, store)
    previous_manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))

    _write_database(source, "next")
    child = """
import os
import sys
from pathlib import Path
import research_prototypes.sqlite_backup_generations as generations

original_replace = os.replace

def exit_before_manifest_replace(source, destination):
    if Path(destination).name == "CURRENT.json":
        os._exit(73)
    original_replace(source, destination)

generations.os.replace = exit_before_manifest_replace
generations.publish_generation(sys.argv[1], sys.argv[2])
os._exit(0)
"""
    environment = os.environ.copy()
    project_root = str(Path(__file__).resolve().parents[1])
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (project_root, environment.get("PYTHONPATH", "")) if part
    )
    result = subprocess.run(
        [sys.executable, "-c", child, str(source), str(store)],
        cwd=project_root,
        env=environment,
        check=False,
        timeout=20,
    )

    assert result.returncode == 73
    current_manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))
    assert current_manifest == previous_manifest
    assert _snapshot_value(store) == "previous"

    generations_on_disk = list(store.glob("generation-*.sqlite"))
    assert len(generations_on_disk) == 2
    orphan = next(
        path for path in generations_on_disk if path.name != previous_manifest["generation"]
    )
    with sqlite3.connect(orphan) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("SELECT value FROM item").fetchone() == ("next",)



def test_process_exit_after_manifest_replace_exposes_new_pointer_but_not_durability(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.sqlite"
    store = tmp_path / "backups"
    _write_database(source, "previous")
    publish_generation(source, store)
    previous_manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))

    _write_database(source, "next")
    child = """
import os
import sys
import research_prototypes.sqlite_backup_generations as generations

original_fsync = generations._fsync_directory
calls = 0

def exit_after_manifest_replace(directory):
    global calls
    calls += 1
    if calls == 1:
        original_fsync(directory)
        return
    os._exit(74)

generations._fsync_directory = exit_after_manifest_replace
generations.publish_generation(sys.argv[1], sys.argv[2])
os._exit(0)
"""
    environment = os.environ.copy()
    project_root = str(Path(__file__).resolve().parents[1])
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (project_root, environment.get("PYTHONPATH", "")) if part
    )
    result = subprocess.run(
        [sys.executable, "-c", child, str(source), str(store)],
        cwd=project_root,
        env=environment,
        check=False,
        timeout=20,
    )

    assert result.returncode == 74
    current_manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))
    assert current_manifest != previous_manifest
    published_generation = store / current_manifest["generation"]
    assert published_generation.is_file()
    with sqlite3.connect(published_generation) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("SELECT value FROM item").fetchone() == ("next",)
    assert _snapshot_value(store) == "next"
