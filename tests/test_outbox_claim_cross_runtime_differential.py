"""Regression tests for deterministic cross-runtime Outbox canonicalization."""

import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE_PATH = ROOT / "benchmarks" / "probe_outbox_claim_cross_runtime_differential.py"
SPEC = importlib.util.spec_from_file_location("outbox_cross_runtime_probe", PROBE_PATH)
assert SPEC and SPEC.loader
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)


def test_corpus_is_deterministic_and_includes_safe_integer_boundaries() -> None:
    first = PROBE.build_corpus(32)
    second = PROBE.build_corpus(32)
    assert first == second
    assert [item["operation_version"] for item in first[:6]] == [
        1, 2, 2**31 - 1, 2**32, 2**53 - 2, 2**53 - 1
    ]


def test_python_canonicalization_rejects_invalid_versions_and_surrogates() -> None:
    envelope = PROBE.build_corpus(1)[0]
    for invalid in (True, 0, -1, 1.0, 2**53):
        malformed = {**envelope, "operation_version": invalid}
        with pytest.raises(ValueError):
            PROBE.canonical_python(malformed)
    malformed = {**envelope, "workspace_id": "bad-\ud800"}
    with pytest.raises(UnicodeEncodeError):
        PROBE.canonical_python(malformed)


def test_python_and_node_match_deterministic_unicode_corpus() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    result = PROBE.run_differential(512)
    assert result["python_matches_node"] is True
    assert result["cases"] == 512
