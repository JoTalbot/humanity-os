from __future__ import annotations

import runpy
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[1]
    / "benchmarks"
    / "probe_citation_digest_audit_scaling.py"
)
MODULE = runpy.run_path(str(MODULE_PATH))


def test_unique_digest_registry_scales_without_collision_adjudications():
    registry = MODULE["build_registry"](256, "unique-digests")
    result = MODULE["AUDIT"](registry)
    assert result["valid"], result["errors"]
    assert result["artifact_count"] == 256
    assert result["collision_count"] == 0


def test_pairwise_collision_registry_has_exact_adjudications():
    registry = MODULE["build_registry"](256, "pairwise-collisions")
    result = MODULE["AUDIT"](registry)
    assert result["valid"], result["errors"]
    assert result["collision_count"] == 128
    assert result["adjudicated_collision_count"] == 128


def test_single_hot_digest_requires_exact_full_family_set():
    registry = MODULE["build_registry"](256, "single-hot-digest")
    result = MODULE["AUDIT"](registry)
    assert result["valid"], result["errors"]
    assert result["collision_count"] == 1
    assert result["adjudicated_collision_count"] == 1
    assert registry["digest_collision_resolutions"][0]["source_family_ids"] == sorted(
        f"family-{index}" for index in range(256)
    )


def test_registry_builder_rejects_size_above_validator_bound():
    try:
        MODULE["build_registry"](MODULE["MAX_ARTIFACTS"] + 1, "unique-digests")
    except ValueError as exc:
        assert "size must be between" in str(exc)
    else:
        raise AssertionError("oversized registry was accepted")


def test_registry_builder_rejects_unknown_shape():
    try:
        MODULE["build_registry"](2, "chain")
    except ValueError as exc:
        assert "unsupported shape" in str(exc)
    else:
        raise AssertionError("unknown shape was accepted")
