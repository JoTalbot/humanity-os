from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _load_probe():
    path = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_docx_locator_cell_index_contract.py"
    )
    spec = importlib.util.spec_from_file_location("docx_locator_cell_index_probe", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = _load_probe()


def test_strict_candidate_accepts_ordered_exact_integer_indices():
    probe.validate_cell_metadata([
        {"cell": 0, "text": "A"},
        {"cell": 1, "text": "B"},
    ])


@pytest.mark.parametrize("bad_index", [True, False, 1.0, "1", None])
def test_strict_candidate_rejects_non_integer_indices(bad_index):
    with pytest.raises(ValueError, match="cell metadata"):
        probe.validate_cell_metadata([
            {"cell": 0, "text": "A"},
            {"cell": bad_index, "text": "B"},
        ])


@pytest.mark.parametrize(
    "cells",
    [
        [{"cell": 1, "text": "A"}],
        [{"cell": 0, "text": "A"}, {"cell": 0, "text": "B"}],
        [{"cell": 0, "text": "A"}, {"cell": 2, "text": "B"}],
        [{"cell": 0, "text": "A"}, {"cell": 1, "text": 7}],
        [{"cell": 0, "text": "A"}, {"cell": 1, "text": "B", "extra": "ignored"}],
        [{"cell": 0, "text": "A"}, {"cell": 1, "text": "x" * 1_000_001}],
        [{"cell": 0, "text": "A"}] * 257,
    ],
)
def test_strict_candidate_rejects_inconsistent_or_oversized_cell_metadata(cells):
    with pytest.raises(ValueError):
        probe.validate_cell_metadata(cells)


def test_probe_reproduces_current_worker_accepting_bool_and_float_indices():
    result = probe.run_probe()["cases"]
    assert result["valid_integer_indices"] == {
        "current_worker_accepts": True,
        "strict_candidate_accepts": True,
    }
    for name in ("boolean_index", "float_index", "unknown_cell_field"):
        assert result[name] == {
            "current_worker_accepts": True,
            "strict_candidate_accepts": False,
        }
    assert result["string_index"] == {
        "current_worker_accepts": False,
        "strict_candidate_accepts": False,
    }
