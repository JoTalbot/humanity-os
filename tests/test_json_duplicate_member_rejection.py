"""Regression tests for raw JSON duplicate-member rejection in Python and Node."""

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE_PATH = ROOT / "benchmarks" / "probe_json_duplicate_members.py"
SPEC = importlib.util.spec_from_file_location("json_duplicate_member_probe", PROBE_PATH)
assert SPEC and SPEC.loader
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)
NODE_CHECK = ROOT / "scripts" / "check_json_duplicate_members.mjs"


@pytest.mark.parametrize(
    "raw",
    [
        '{"a":1,"a":2}',
        '{"outer":{"x":1,"x":2}}',
        '[{"a":1,"a":2}]',
        '{"a":1,"\\u0061":2}',
        '{"a":{"b":1},"a":{}}',
    ],
)
def test_python_rejects_duplicate_members_at_any_depth(raw: str) -> None:
    with pytest.raises(ValueError, match="duplicate JSON object member"):
        PROBE.parse_json_rejecting_duplicates(raw)


@pytest.mark.parametrize("raw", ['{"a":1}', '{"outer":{"x":1},"y":[1,2]}', '[]'])
def test_python_accepts_unique_members(raw: str) -> None:
    PROBE.parse_json_rejecting_duplicates(raw)


def test_node_rejects_duplicate_members_before_json_parse() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    raw_documents = [
        '{"a":1,"a":2}',
        '{"outer":{"x":1,"x":2}}',
        '[{"a":1,"a":2}]',
        '{"a":1,"\\u0061":2}',
    ]
    for raw in raw_documents:
        completed = subprocess.run(
            ["node", str(NODE_CHECK)],
            input=raw,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=10,
        )
        assert completed.returncode != 0
        assert "duplicate object member" in completed.stderr


def test_node_accepts_valid_unique_member_documents() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    completed = subprocess.run(
        ["node", str(NODE_CHECK)],
        input=json.dumps({"outer": {"x": 1}, "items": [1, 2]}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    )
    assert json.loads(completed.stdout)["accepted"] is True


def test_benchmark_rejects_case_count_beyond_fixed_corpus() -> None:
    completed = subprocess.run(
        ["python", str(PROBE_PATH), "--cases", "7"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=10,
    )
    assert completed.returncode == 2
    assert "invalid choice: 7" in completed.stderr


def test_benchmark_default_runs_entire_fixed_corpus() -> None:
    completed = subprocess.run(
        ["python", str(PROBE_PATH)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    )
    summary = json.loads(completed.stdout)
    assert summary == {"cases": 6, "accepted": 3, "rejected": 3}
