"""Measure the citation digest-audit validator on bounded synthetic registries.

This is a research microbenchmark, not a production capacity claim.
"""
from __future__ import annotations

import argparse
import json
import runpy
import statistics
import time
import tracemalloc
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_PATH = ROOT / "benchmarks" / "audit_citation_digest_collisions.py"
VALIDATOR = runpy.run_path(str(VALIDATOR_PATH))
AUDIT = VALIDATOR["audit_digest_collisions"]
MAX_ARTIFACTS = VALIDATOR["MAX_ARTIFACTS"]

SHAPES = ("unique-digests", "pairwise-collisions", "single-hot-digest")


def build_registry(size: int, shape: str) -> dict[str, Any]:
    if size < 1 or size > MAX_ARTIFACTS:
        raise ValueError(f"size must be between 1 and {MAX_ARTIFACTS}")
    if shape not in SHAPES:
        raise ValueError(f"unsupported shape: {shape}")

    artifacts: list[dict[str, str]] = []
    families_by_digest: dict[str, list[str]] = {}
    for index in range(size):
        if shape == "unique-digests":
            digest_group = index
        elif shape == "pairwise-collisions":
            digest_group = index // 2
        else:
            digest_group = 0
        digest = f"{digest_group:064x}"
        family = f"family-{index}"
        artifacts.append({
            "artifact_id": f"artifact-{index}",
            "source_family_id": family,
            "content_sha256": digest,
        })
        families_by_digest.setdefault(digest, []).append(family)

    resolutions = [
        {
            "content_sha256": digest,
            "source_family_ids": sorted(families),
            "decision": "distinct_origins",
            "evidence_ref": f"curation-{digest[:16]}",
        }
        for digest, families in families_by_digest.items()
        if len(families) > 1
    ]
    return {
        "artifacts": artifacts,
        "digest_collision_resolutions": resolutions,
    }


def measure(size: int, shape: str, repeats: int) -> dict[str, Any]:
    registry = build_registry(size, shape)
    durations: list[float] = []
    peaks: list[int] = []
    result: dict[str, Any] = {}
    for _ in range(repeats):
        tracemalloc.start()
        started = time.perf_counter()
        result = AUDIT(registry)
        elapsed = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        if not result.get("valid"):
            raise RuntimeError(f"synthetic registry invalid: {result.get('errors', [])[:3]}")
        durations.append(elapsed)
        peaks.append(peak)
    return {
        "shape": shape,
        "artifacts": size,
        "repeats": repeats,
        "median_seconds": round(statistics.median(durations), 6),
        "max_validator_peak_bytes": max(peaks),
        "collision_count": result["collision_count"],
        "adjudicated_collision_count": result["adjudicated_collision_count"],
        "valid": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 1000, 5000, 10000])
    parser.add_argument("--shapes", nargs="+", choices=SHAPES, default=list(SHAPES))
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 20:
        parser.error("--repeats must be between 1 and 20")
    results = [
        measure(size, shape, args.repeats)
        for shape in args.shapes
        for size in args.sizes
    ]
    print(json.dumps({
        "benchmark": "citation-digest-audit-scaling-v1",
        "results": results,
        "limitations": [
            "synthetic in-memory registry only",
            "does not measure JSON parsing, filesystem I/O, or hashing source bytes",
            "does not represent production corpus distributions or concurrent requests",
            "tracemalloc is Python-tracked allocation, not process RSS or container memory",
            "does not establish a production SLO or capacity limit",
        ],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
