from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "benchmarks" / "audit_citation_digest_collisions.py"
SPEC = importlib.util.spec_from_file_location("citation_digest_audit", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

DIGEST = "a" * 64


def artifact(identifier, family, digest=DIGEST):
    return {"artifact_id": identifier, "source_family_id": family, "content_sha256": digest}


def registry(artifacts, resolutions=None):
    return {"artifacts": artifacts, "digest_collision_resolutions": resolutions or []}


def resolution(families, digest=DIGEST):
    return {
        "content_sha256": digest,
        "source_family_ids": families,
        "decision": "distinct_origins",
        "evidence_ref": "curation-review-1",
    }


def test_same_digest_within_one_family_needs_no_collision_adjudication():
    result = MODULE.audit_digest_collisions(registry([
        artifact("root", "family-a"), artifact("mirror", "family-a")
    ]))
    assert result["valid"], result["errors"]
    assert result["collision_count"] == 0


def test_cross_family_digest_collision_fails_closed_without_adjudication():
    result = MODULE.audit_digest_collisions(registry([
        artifact("root-a", "family-a"), artifact("root-b", "family-b")
    ]))
    assert not result["valid"]
    assert any("unadjudicated cross-family" in error for error in result["errors"])


def test_exact_family_set_can_be_adjudicated_as_distinct_origins():
    result = MODULE.audit_digest_collisions(registry([
        artifact("root-a", "family-a"), artifact("root-b", "family-b")
    ], [resolution(["family-b", "family-a"])]))
    assert result["valid"], result["errors"]
    assert result["adjudicated_collision_count"] == 1


def test_resolution_must_match_exact_family_set():
    result = MODULE.audit_digest_collisions(registry([
        artifact("root-a", "family-a"), artifact("root-b", "family-b")
    ], [resolution(["family-a", "family-c"])]))
    assert not result["valid"]
    assert any("family set mismatch" in error for error in result["errors"])


def test_resolution_for_non_collision_is_rejected_as_unused():
    result = MODULE.audit_digest_collisions(registry([
        artifact("root-a", "family-a")
    ], [resolution(["family-a"])]))
    assert not result["valid"]
    assert any("unused digest collision" in error for error in result["errors"])


def test_duplicate_digest_resolutions_are_rejected():
    item = resolution(["family-a", "family-b"])
    result = MODULE.audit_digest_collisions(registry([
        artifact("root-a", "family-a"), artifact("root-b", "family-b")
    ], [item, item]))
    assert not result["valid"]
    assert any("duplicates a digest resolution" in error for error in result["errors"])


def test_malformed_digest_is_rejected():
    result = MODULE.audit_digest_collisions(registry([
        artifact("root-a", "family-a", "NOT-A-SHA")
    ]))
    assert not result["valid"]
    assert any("lowercase SHA-256" in error for error in result["errors"])


def test_duplicate_artifact_id_is_rejected():
    item = artifact("same", "family-a")
    result = MODULE.audit_digest_collisions(registry([item, item]))
    assert not result["valid"]
    assert any("artifact_id is duplicated" in error for error in result["errors"])


def test_duplicate_json_keys_are_rejected():
    try:
        MODULE.load_registry(b'{"artifacts":[],"artifacts":[],"digest_collision_resolutions":[]}')
    except MODULE.DigestAuditError as exc:
        assert "duplicate JSON key" in str(exc)
    else:
        raise AssertionError("duplicate key was accepted")
