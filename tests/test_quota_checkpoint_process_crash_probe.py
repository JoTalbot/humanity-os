"""Process-crash probe for atomic SQLite checkpoint/cursor persistence.

This is a research regression probe, not a production adapter or power-loss test.
"""
from __future__ import annotations

import sqlite3
import subprocess
import sys

import pytest

_WORKER = """
import os
import sqlite3
import sys

database, journal_mode, synchronous, boundary = sys.argv[1:]
connection = sqlite3.connect(database, timeout=5)
connection.execute(f"PRAGMA journal_mode={journal_mode}")
connection.execute(f"PRAGMA synchronous={synchronous}")
connection.execute("BEGIN IMMEDIATE")
connection.execute("UPDATE checkpoint SET sequence = 10")
connection.execute("UPDATE checkpoint SET cursor = 'new-cursor'")
if boundary == "after_commit":
    connection.commit()
os._exit(73)
"""

_SPLIT_COMMIT_WORKER = """
import os
import sqlite3
import sys

database, journal_mode, synchronous = sys.argv[1:]
connection = sqlite3.connect(database, timeout=5)
connection.execute(f"PRAGMA journal_mode={journal_mode}")
connection.execute(f"PRAGMA synchronous={synchronous}")
connection.execute("BEGIN IMMEDIATE")
connection.execute("UPDATE checkpoint SET sequence = 10")
connection.commit()
# Deliberately model a broken adapter that commits the cursor separately.
os._exit(74)
"""


def _create_checkpoint(database, journal_mode, synchronous):
    with sqlite3.connect(database) as connection:
        actual_mode = connection.execute(
            f"PRAGMA journal_mode={journal_mode}"
        ).fetchone()[0]
        assert actual_mode.lower() == journal_mode.lower()
        connection.execute(f"PRAGMA synchronous={synchronous}")
        connection.execute(
            "CREATE TABLE checkpoint (sequence INTEGER NOT NULL, cursor TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO checkpoint (sequence, cursor) VALUES (0, 'old-cursor')"
        )


@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
@pytest.mark.parametrize("synchronous", ["FULL", "NORMAL"])
@pytest.mark.parametrize(
    ("boundary", "expected"),
    [
        ("before_commit", (0, "old-cursor")),
        ("after_commit", (10, "new-cursor")),
    ],
)
def test_process_exit_never_exposes_split_checkpoint_and_cursor(
    tmp_path, journal_mode, synchronous, boundary, expected
):
    database = tmp_path / f"{journal_mode.lower()}-{synchronous.lower()}.sqlite"
    _create_checkpoint(database, journal_mode, synchronous)

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _WORKER,
            str(database),
            journal_mode,
            synchronous,
            boundary,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 73, result.stderr

    with sqlite3.connect(database, timeout=5) as connection:
        observed = connection.execute(
            "SELECT sequence, cursor FROM checkpoint"
        ).fetchone()

    assert observed == expected


@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
@pytest.mark.parametrize("synchronous", ["FULL", "NORMAL"])
def test_split_commits_negative_control_exposes_partial_checkpoint(
    tmp_path, journal_mode, synchronous
):
    """Prove the probe detects the split state an atomic transaction prevents."""
    database = tmp_path / f"split-{journal_mode.lower()}-{synchronous.lower()}.sqlite"
    _create_checkpoint(database, journal_mode, synchronous)

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _SPLIT_COMMIT_WORKER,
            str(database),
            journal_mode,
            synchronous,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 74, result.stderr

    with sqlite3.connect(database, timeout=5) as connection:
        observed = connection.execute(
            "SELECT sequence, cursor FROM checkpoint"
        ).fetchone()

    assert observed == (10, "old-cursor")


_READER_ISOLATION_WORKER = """
import sqlite3
import sys
import time
from pathlib import Path

database, ready_path, release_path, journal_mode, synchronous = sys.argv[1:]
connection = sqlite3.connect(database, timeout=5)
connection.execute(f"PRAGMA journal_mode={journal_mode}")
connection.execute(f"PRAGMA synchronous={synchronous}")
connection.execute("BEGIN IMMEDIATE")
connection.execute("UPDATE checkpoint SET sequence = 10")
Path(ready_path).write_text("ready", encoding="utf-8")
deadline = time.monotonic() + 10
while not Path(release_path).exists():
    if time.monotonic() >= deadline:
        raise TimeoutError("reader-isolation probe release was not signalled")
    time.sleep(0.01)
connection.execute("UPDATE checkpoint SET cursor = 'new-cursor'")
connection.commit()
"""


@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
@pytest.mark.parametrize("synchronous", ["FULL", "NORMAL"])
def test_reader_never_observes_half_written_checkpoint_tuple(
    tmp_path, journal_mode, synchronous
):
    """A concurrent reader sees the old tuple until the writer commits both fields."""
    database = tmp_path / f"reader-{journal_mode.lower()}-{synchronous.lower()}.sqlite"
    ready_path = tmp_path / "writer-ready"
    release_path = tmp_path / "writer-release"
    _create_checkpoint(database, journal_mode, synchronous)

    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            _READER_ISOLATION_WORKER,
            str(database),
            str(ready_path),
            str(release_path),
            journal_mode,
            synchronous,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = __import__("time").monotonic() + 10
        while not ready_path.exists():
            if process.poll() is not None:
                stdout, stderr = process.communicate(timeout=5)
                pytest.fail(f"writer exited before ready: {stdout} {stderr}")
            if __import__("time").monotonic() >= deadline:
                pytest.fail("writer did not reach the uncommitted update")
            __import__("time").sleep(0.01)

        with sqlite3.connect(database, timeout=5) as reader:
            during_write = reader.execute(
                "SELECT sequence, cursor FROM checkpoint"
            ).fetchone()
        assert during_write == (0, "old-cursor")

        release_path.write_text("commit", encoding="utf-8")
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 0, f"{stdout} {stderr}"

        with sqlite3.connect(database, timeout=5) as reader:
            after_commit = reader.execute(
                "SELECT sequence, cursor FROM checkpoint"
            ).fetchone()
        assert after_commit == (10, "new-cursor")
    finally:
        if process.poll() is None:
            release_path.write_text("abort", encoding="utf-8")
            process.kill()
            process.wait(timeout=5)
