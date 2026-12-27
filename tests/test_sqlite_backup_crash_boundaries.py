from __future__ import annotations

import json
import os
import subprocess
import sys


PROBE = (
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "benchmarks",
        "probe_sqlite_backup_crash_boundaries.py",
    )
)


def test_abrupt_backup_exit_preserves_publication_and_no_overwrite_invariants() -> None:
    completed = subprocess.run(
        [sys.executable, str(PROBE)],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    result = json.loads(completed.stdout)

    assert result["result"] == "PASS"
    direct, staged = result["crash_cases"]
    assert direct["child_exit_code"] == direct["expected_crash_exit_code"]
    assert direct["final_path"]["exists"] is True
    assert direct["final_is_complete"] is False
    assert staged["child_exit_code"] == staged["expected_crash_exit_code"]
    assert staged["final_path"]["exists"] is False
    assert any(
        name.startswith(".staged-crash.sqlite.staging-")
        for name in staged["staging_leftovers"]
    )

    no_overwrite = result["no_overwrite_case"]
    assert no_overwrite["outcome"] == "rejected-existing-destination"
    assert no_overwrite["existing_bytes_preserved"] is True
    assert no_overwrite["staging_removed"] is True