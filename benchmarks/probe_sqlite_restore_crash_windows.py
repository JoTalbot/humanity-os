"""Exercise process-termination windows in KnowledgeStore.restore().

Run with: python benchmarks/probe_sqlite_restore_crash_windows.py
This is a disposable process-crash probe, not a power-loss durability test.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from humanity_os.models import KnowledgeRecord
from humanity_os.store import KnowledgeStore

_EXIT_CODES = {
    "after_checkpoint": 75,
    "after_sidecar_cleanup": 76,
    "before_replace": 73,
    "after_replace": 74,
    "after_staged_initialise": 77,
}


def _seed_database(path: Path, title: str) -> None:
    store = KnowledgeStore(path)
    store.create(
        KnowledgeRecord(
            kind="observation",
            title=title,
            content=f"Restore crash-window fixture: {title}",
        )
    )


def _crash_worker(database: Path, source: Path, safety: Path, phase: str) -> int:
    original_replace = os.replace
    if phase not in _EXIT_CODES:
        raise ValueError(f"unknown crash phase: {phase}")
    store = KnowledgeStore(database)

    if phase == "after_checkpoint":
        original_checkpoint = KnowledgeStore.checkpoint_database

        def checkpoint_then_exit(database_path: str | Path) -> None:
            original_checkpoint(database_path)
            os._exit(_EXIT_CODES[phase])

        KnowledgeStore.checkpoint_database = staticmethod(checkpoint_then_exit)
    elif phase == "after_sidecar_cleanup":
        original_unlink = Path.unlink
        journal_path = Path(f"{database}-journal")

        def unlink_journal_then_exit(
            path: Path, *args: Any, **kwargs: Any
        ) -> None:
            try:
                original_unlink(path, *args, **kwargs)
            except FileNotFoundError:
                if not kwargs.get("missing_ok", False):
                    raise
            if path == journal_path:
                os._exit(_EXIT_CODES[phase])

        Path.unlink = unlink_journal_then_exit
    elif phase == "after_staged_initialise":
        original_initialise = KnowledgeStore._initialise

        def initialise_then_exit(self: KnowledgeStore) -> None:
            original_initialise(self)
            os._exit(_EXIT_CODES[phase])

        KnowledgeStore._initialise = initialise_then_exit

    def terminate_at_replace(
        source_path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        destination_path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
    ) -> None:
        if phase == "before_replace":
            os._exit(_EXIT_CODES[phase])
        original_replace(source_path, destination_path)
        if phase == "after_replace":
            os._exit(_EXIT_CODES[phase])

    os.replace = terminate_at_replace
    store.restore(source, safety)
    return 0


def _backup_titles(path: Path) -> list[str]:
    """Read the safety snapshot without allowing SQLite to modify it."""
    uri = f"{path.resolve().as_uri()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        payloads = connection.execute("SELECT payload FROM knowledge").fetchall()
    return sorted(KnowledgeRecord.model_validate_json(row[0]).title for row in payloads)


def _run_crash_case(root: Path, phase: str) -> dict[str, Any]:
    active = root / f"{phase}-active.sqlite3"
    source = root / f"{phase}-source.sqlite3"
    safety = root / f"{phase}-safety.sqlite3"
    _seed_database(active, "old-generation")
    _seed_database(source, "new-generation")

    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--crash-worker",
        str(active),
        str(source),
        str(safety),
        phase,
    ]
    completed = subprocess.run(
        command,
        cwd=Path(__file__).resolve().parents[1],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    expected_code = _EXIT_CODES[phase]
    if completed.returncode != expected_code:
        raise RuntimeError(
            f"{phase}: expected worker exit {expected_code}, got "
            f"{completed.returncode}; stderr={completed.stderr[-2000:]}"
        )

    restored = KnowledgeStore(active)
    titles = sorted(record.title for record in restored.list())
    integrity = sqlite3.connect(active)
    try:
        integrity_result = integrity.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        integrity.close()
    safety_count = KnowledgeStore.verify_backup(safety)
    safety_titles = _backup_titles(safety)
    abandoned_stages = sorted(
        path.name for path in root.glob(f".{active.name}.restore-*.sqlite3")
    )
    old_generation_survives = phase in {
        "after_checkpoint",
        "after_sidecar_cleanup",
        "before_replace",
        "after_staged_initialise",
    }
    expected_title = "old-generation" if old_generation_survives else "new-generation"
    return {
        "phase": phase,
        "worker_exit_code": completed.returncode,
        "active_titles": titles,
        "expected_title": expected_title,
        "integrity_check": integrity_result,
        "safety_backup_record_count": safety_count,
        "safety_backup_titles": safety_titles,
        "abandoned_stage_count": len(abandoned_stages),
        "abandoned_stage_names": abandoned_stages,
    }


def _contract_holds(result: dict[str, Any]) -> bool:
    for phase, observed in result.items():
        if phase == "result":
            continue
        old_generation_survives = phase in {
            "after_checkpoint",
            "after_sidecar_cleanup",
            "before_replace",
            "after_staged_initialise",
        }
        expected_title = "old-generation" if old_generation_survives else "new-generation"
        expected_stages = 1 if old_generation_survives else 0
        if (
            observed["worker_exit_code"] != _EXIT_CODES[phase]
            or observed["active_titles"] != [expected_title]
            or observed["expected_title"] != expected_title
            or observed["integrity_check"] != "ok"
            or observed["safety_backup_record_count"] != 1
            or observed["safety_backup_titles"] != ["old-generation"]
            or observed["abandoned_stage_count"] != expected_stages
        ):
            return False
    return True


def run_probe() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-restore-crash-") as directory:
        root = Path(directory)
        result: dict[str, Any] = {
            phase: _run_crash_case(root, phase) for phase in _EXIT_CODES
        }
        result["result"] = "PASS" if _contract_holds(result) else "FAIL"
        return result


def main() -> int:
    if len(sys.argv) == 6 and sys.argv[1] == "--crash-worker":
        return _crash_worker(
            Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), sys.argv[5]
        )
    if len(sys.argv) != 1:
        raise SystemExit(
            "usage: python probe_sqlite_restore_crash_windows.py "
            "[--crash-worker DATABASE SOURCE SAFETY PHASE]"
        )
    result = run_probe()
    print(json.dumps(result, sort_keys=True))
    return 0 if _contract_holds(result) else 1


if __name__ == "__main__":
    raise SystemExit(main())
