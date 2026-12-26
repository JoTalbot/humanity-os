"""Focused contract tests for the authorship selectivity probe."""
import importlib.util
import sys
from pathlib import Path

import pytest

MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_authorship_filter_selectivity.py"
)
SPEC = importlib.util.spec_from_file_location(
    "authorship_filter_selectivity_probe", MODULE_PATH
)
assert SPEC is not None and SPEC.loader is not None
PROBE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PROBE
SPEC.loader.exec_module(PROBE)


@pytest.mark.parametrize("private_every", [0, 2, 5, 11])
def test_authorship_index_variants_preserve_ordered_visible_page(private_every):
    result = PROBE.run_probe(rows=1_000, private_every=private_every, repeats=2)
    assert len(result["results"]) == 2
    assert all(
        item["visible_rows_returned"] <= PROBE.PAGE_SIZE
        for item in result["results"]
    )
    assert result["results"][0]["variant"] == "primary_key"
    assert result["results"][1]["variant"] == "covering_authorship"


@pytest.mark.parametrize(
    ("rows", "private_every", "repeats"),
    [(99, 5, 1), (100, -1, 1), (100, 5, 0)],
)
def test_probe_rejects_invalid_bounds(rows, private_every, repeats):
    with pytest.raises(ValueError):
        PROBE.run_probe(rows=rows, private_every=private_every, repeats=repeats)


def test_non_owner_private_rows_are_not_returned():
    result = PROBE.run_variant(
        rows=1_000, private_every=2, repeats=1, covering=False
    )
    assert result["result_ids"]
    assert all((int(resource_id.removeprefix("doc-")) // 10) % 2 == 1
               for resource_id in result["result_ids"])
