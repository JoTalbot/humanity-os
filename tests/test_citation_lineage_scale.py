from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[1] / "benchmarks" / "probe_citation_lineage_scale.py"
)
SPEC = importlib.util.spec_from_file_location("citation_lineage_scale", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_star_graph_sizes_validate():
    for size in (1, 2, 32, 256):
        manifest, records = MODULE.build_graph(size, "star")
        result = MODULE.VALIDATOR.validate_lineage(manifest, records)
        assert result["valid"], result["errors"]


def test_shared_parent_dag_validates_and_deduplicates_ancestor_resolution():
    manifest, records = MODULE.build_graph(256, "shared-parent-dag")
    result = MODULE.VALIDATOR.validate_lineage(manifest, records)
    assert result["valid"], result["errors"]
    assert result["artifact_count"] == 256


def test_graph_builder_rejects_size_above_validator_bound():
    try:
        MODULE.build_graph(MODULE.VALIDATOR.MAX_ARTIFACTS + 1, "star")
    except ValueError as exc:
        assert "size must be between" in str(exc)
    else:
        raise AssertionError("oversized graph was accepted")


def test_graph_builder_rejects_unknown_shape():
    try:
        MODULE.build_graph(2, "chain")
    except ValueError as exc:
        assert "unsupported shape" in str(exc)
    else:
        raise AssertionError("unknown shape was accepted")
