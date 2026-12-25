"""Measure citation-lineage validator cost on bounded synthetic graph shapes.

This is a research benchmark, not a production capacity claim.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import time
import tracemalloc
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "benchmarks" / "validate_citation_source_lineage.py"
SPEC = importlib.util.spec_from_file_location(
    "citation_source_lineage_bench", MODULE_PATH
)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("cannot load citation lineage validator")
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)


def build_graph(size: int, shape: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if size < 1 or size > VALIDATOR.MAX_ARTIFACTS:
        raise ValueError(f"size must be between 1 and {VALIDATOR.MAX_ARTIFACTS}")
    artifacts: list[dict[str, Any]] = [{
        "artifact_id": "root",
        "source_family_id": "family",
        "content_sha256": "a" * 64,
        "relation": "canonical",
        "parent_artifact_ids": [],
        "evidence_ref": "evidence-root",
    }]
    for index in range(1, size):
        if shape == "star":
            parents = ["root"]
        elif shape == "shared-parent-dag":
            parents = ["root", f"artifact-{index - 1}"]
        else:
            raise ValueError(f"unsupported shape: {shape}")
        artifacts.append({
            "artifact_id": f"artifact-{index}",
            "source_family_id": "family",
            "content_sha256": f"{index:064x}",
            "relation": "mirror",
            "parent_artifact_ids": parents,
            "evidence_ref": f"evidence-{index}",
        })
    return {
        "schema_version": "citation-lineage/v1",
        "artifacts": artifacts,
        "citation_bindings": [],
    }, []


def measure(size: int, shape: str, repeats: int) -> dict[str, Any]:
    manifest, records = build_graph(size, shape)
    durations: list[float] = []
    peaks: list[int] = []
    for _ in range(repeats):
        tracemalloc.start()
        started = time.perf_counter()
        result = VALIDATOR.validate_lineage(manifest, records)
        elapsed = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        if not result.get("valid"):
            raise RuntimeError(
                f"synthetic graph unexpectedly invalid: {result.get('errors')[:3]}"
            )
        durations.append(elapsed)
        peaks.append(peak)
    return {
        "shape": shape,
        "artifacts": size,
        "repeats": repeats,
        "median_seconds": round(statistics.median(durations), 6),
        "max_validator_peak_bytes": max(peaks),
        "valid": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sizes", nargs="+", type=int, default=[100, 1000, 5000, 10000]
    )
    parser.add_argument("--shapes", nargs="+", choices=["star", "shared-parent-dag"],
                        default=["star", "shared-parent-dag"])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1 or args.repeats > 20:
        parser.error("--repeats must be between 1 and 20")
    results = []
    for shape in args.shapes:
        for size in args.sizes:
            results.append(measure(size, shape, args.repeats))
    print(json.dumps({
        "benchmark": "citation-lineage-validator-synthetic-v1",
        "results": results,
        "limitations": [
            "synthetic in-memory graph only",
            "does not measure JSON parsing or filesystem I/O",
            "does not represent production corpus distributions or concurrent requests",
            "does not establish a production SLO or capacity limit",
        ],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
