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



def test_separate_process_publishers_both_succeed_but_one_generation_is_current(
    tmp_path: Path,
) -> None:
    import os
    import subprocess
    import sys

    store = tmp_path / "backups"
    barrier = tmp_path / "barrier"
    barrier.mkdir()
    first = tmp_path / "first.sqlite"
    second = tmp_path / "second.sqlite"
    _write_database(first, "first-process")
    _write_database(second, "second-process")

    child = """
import os
import sys
import time
from pathlib import Path

import research_prototypes.sqlite_backup_generations as generations

original_replace = os.replace
barrier = Path(sys.argv[3])
publisher = sys.argv[4]

def synchronized_replace(source, destination):
    if Path(destination).name == "CURRENT.json":
        (barrier / f"ready-{publisher}").touch()
        deadline = time.monotonic() + 15
        while not all((barrier / f"ready-{name}").exists() for name in ("first", "second")):
            if time.monotonic() >= deadline:
                raise TimeoutError("concurrent_publishers_barrier_timeout")
            time.sleep(0.01)
    return original_replace(source, destination)

generations.os.replace = synchronized_replace
generations.publish_generation(sys.argv[1], sys.argv[2])
"""
    project_root = str(Path(__file__).resolve().parents[1])
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (project_root, environment.get("PYTHONPATH", "")) if part
    )

    processes = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                child,
                str(source),
                str(store),
                str(barrier),
                publisher,
            ],
            cwd=project_root,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for source, publisher in ((first, "first"), (second, "second"))
    ]

    results = []
    for process in processes:
        stdout, stderr = process.communicate(timeout=20)
        results.append((process.returncode, stdout, stderr))
    assert [result[0] for result in results] == [0, 0], results

    manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))
    generation = store / manifest["generation"]
    assert generation.is_file()
    assert len(list(store.glob("generation-*.sqlite"))) == 2

    from research_prototypes.sqlite_backup_generations import open_published_snapshot

    with open_published_snapshot(store) as connection:
        value = connection.execute("SELECT value FROM item").fetchone()[0]
    assert value in {"first-process", "second-process"}
