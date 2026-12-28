from __future__ import annotations

import json
import multiprocessing
import sqlite3
from pathlib import Path
from queue import Empty

import pytest


def _write_database(path: Path, value: str) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE item (value TEXT NOT NULL)")
        connection.execute("INSERT INTO item VALUES (?)", (value,))


def _publish_in_process(source: str, store: str, barrier, results) -> None:
    import research_prototypes.sqlite_backup_generations as generations

    original_replace = generations.os.replace

    def synchronize_manifest_replacement(source_path, destination_path) -> None:
        if Path(destination_path).name == "CURRENT.json":
            barrier.wait(timeout=15)
        original_replace(source_path, destination_path)

    generations.os.replace = synchronize_manifest_replacement
    try:
        generation = generations.publish_generation(source, store)
        results.put(("ok", generation.name))
    except BaseException as error:
        results.put(("error", repr(error)))
        raise
    finally:
        generations.os.replace = original_replace


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(),
    reason="the deterministic shared-barrier experiment requires fork",
)
def test_separate_process_publishers_both_succeed_but_only_one_is_current(
    tmp_path: Path,
) -> None:
    context = multiprocessing.get_context("fork")
    store = tmp_path / "backups"
    first = tmp_path / "first.sqlite"
    second = tmp_path / "second.sqlite"
    _write_database(first, "first")
    _write_database(second, "second")

    # Seed CURRENT.json before the race so both processes replace an existing
    # pointer. The prototype is intentionally imported only inside workers.
    from research_prototypes.sqlite_backup_generations import publish_generation

    publish_generation(first, store)

    barrier = context.Barrier(2)
    results = context.Queue()
    processes = [
        context.Process(
            target=_publish_in_process,
            args=(str(source), str(store), barrier, results),
        )
        for source in (first, second)
    ]
    for process in processes:
        process.start()

    outcomes = []
    try:
        for _ in processes:
            try:
                outcomes.append(results.get(timeout=20))
            except Empty:
                pytest.fail("publisher process did not report an outcome")
    finally:
        for process in processes:
            process.join(timeout=20)
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)

    assert [process.exitcode for process in processes] == [0, 0]
    assert all(status == "ok" for status, _ in outcomes), outcomes
    generation_names = {name for _, name in outcomes}
    assert len(generation_names) == 2
    assert all((store / name).is_file() for name in generation_names)

    manifest = json.loads((store / "CURRENT.json").read_text(encoding="utf-8"))
    assert manifest["generation"] in generation_names
    assert len(list(store.glob("generation-*.sqlite"))) == 3
