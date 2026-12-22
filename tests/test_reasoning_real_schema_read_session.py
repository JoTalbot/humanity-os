"""CI coverage for the standalone real-schema SQLite read-session prototype."""

import subprocess
import sys
from pathlib import Path


def test_real_schema_read_session_cli() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    benchmark = (
        repository_root
        / "benchmarks"
        / "prototype_reasoning_real_schema_snapshot.py"
    )
    completed = subprocess.run(
        [sys.executable, str(benchmark)],
        cwd=repository_root,
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )

    assert completed.returncode == 0, (
        f"benchmark failed with exit code {completed.returncode}\n"
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )
    assert (
        "PASS: real application tables retain one WAL snapshot across API writes"
        in completed.stdout
    )
