from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "benchmarks" / "validate_citation_source_lineage.py"
SPEC = importlib.util.spec_from_file_location("citation_source_lineage", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def artifact(artifact_id="artifact-root", family="family-a", relation="canonical", parents=None):
    return {
        "artifact_id": artifact_id,
        "source_family_id": family,
        "content_sha256": "a" * 64,
        "relation": relation,
        "parent_artifact_ids": parents or [],
        "evidence_ref": f"evidence-{artifact_id}",
    }


def record(case_id="case-1", citations=None):
    citations = citations or [("citation-a", "family-a")]
    return {
        "case_id": case_id,
        "evidence": [
            {"citation_id": citation_id, "source_family_id": family}
            for citation_id, family in citations
        ],
    }


def manifest(artifacts=None, bindings=None):
    return {
        "schema_version": "citation-lineage/v1",
        "artifacts": [artifact()] if artifacts is None else artifacts,
        "citation_bindings": [
            {"case_id": "case-1", "citation_id": "citation-a", "artifact_id": "artifact-root"}
        ] if bindings is None else bindings,
    }


def test_canonical_artifact_and_binding_are_valid():
    result = MODULE.validate_lineage(manifest(), [record()])
    assert result["valid"], result["errors"]
    assert result["source_family_count"] == 1


def test_mirror_resolves_to_same_canonical_family():
    root = artifact()
    mirror = artifact("artifact-mirror", relation="mirror", parents=["artifact-root"])
    value = manifest(
        [root, mirror],
        [{"case_id": "case-1", "citation_id": "citation-a", "artifact_id": "artifact-mirror"}],
    )
    assert MODULE.validate_lineage(value, [record()])["valid"]


def test_unknown_parent_is_rejected():
    child = artifact("artifact-copy", relation="copy", parents=["missing"])
    result = MODULE.validate_lineage(manifest([artifact(), child]), [record()])
    assert any("unknown parent" in error for error in result["errors"])


def test_cycle_is_rejected():
    first = artifact("artifact-a", relation="mirror", parents=["artifact-b"])
    second = artifact("artifact-b", relation="copy", parents=["artifact-a"])
    result = MODULE.validate_lineage(manifest([first, second]), [record()])
    assert any("cycle" in error for error in result["errors"])


def test_cross_family_parent_is_rejected():
    root = artifact()
    child = artifact("artifact-b", family="family-b", relation="mirror", parents=["artifact-root"])
    result = MODULE.validate_lineage(manifest([root, child]), [record()])
    assert any("crosses source-family boundary" in error for error in result["errors"])


def test_two_canonical_roots_in_one_family_are_rejected():
    result = MODULE.validate_lineage(
        manifest([artifact("root-a"), artifact("root-b")]), [record()]
    )
    assert any("exactly one canonical root" in error for error in result["errors"])


def test_dataset_family_must_match_bound_artifact():
    result = MODULE.validate_lineage(manifest(), [record(citations=[("citation-a", "family-b")])])
    assert any("does not match its bound artifact" in error for error in result["errors"])


def test_missing_binding_is_rejected():
    result = MODULE.validate_lineage(manifest(bindings=[]), [record()])
    assert any("has no lineage binding" in error for error in result["errors"])


def test_duplicate_binding_is_rejected():
    binding = {"case_id": "case-1", "citation_id": "citation-a", "artifact_id": "artifact-root"}
    result = MODULE.validate_lineage(manifest(bindings=[binding, binding]), [record()])
    assert any("duplicates binding" in error for error in result["errors"])


def test_unused_binding_is_rejected():
    value = manifest(bindings=[
        {"case_id": "case-1", "citation_id": "citation-a", "artifact_id": "artifact-root"},
        {"case_id": "case-1", "citation_id": "citation-extra", "artifact_id": "artifact-root"},
    ])
    result = MODULE.validate_lineage(value, [record()])
    assert any("unused citation binding" in error for error in result["errors"])


def test_bad_digest_is_rejected():
    root = artifact()
    root["content_sha256"] = "not-a-digest"
    result = MODULE.validate_lineage(manifest([root]), [record()])
    assert any("SHA-256" in error for error in result["errors"])


def test_duplicate_json_keys_are_rejected():
    try:
        MODULE.parse_json_bytes(b'{"schema_version":"one","schema_version":"two"}')
    except MODULE.LineageError as exc:
        assert "duplicate JSON key" in str(exc)
    else:
        raise AssertionError("duplicate key was accepted")


def test_non_finite_json_numbers_are_rejected():
    try:
        MODULE.parse_json_bytes(b'{"value":NaN}')
    except MODULE.LineageError as exc:
        assert "non-finite" in str(exc)
    else:
        raise AssertionError("NaN was accepted")

def test_malformed_relation_fails_closed_without_crashing():
    root = artifact()
    root["relation"] = []
    result = MODULE.validate_lineage(manifest([root]), [record()])
    assert any("relation is invalid" in error for error in result["errors"])


def test_bounded_file_reader_rejects_oversized_file(tmp_path):
    path = tmp_path / "oversized.json"
    path.write_bytes(b"x" * (MODULE.MAX_INPUT_BYTES + 1))
    try:
        MODULE._read_bounded(path)
    except MODULE.LineageError as exc:
        assert "exceeds" in str(exc)
    else:
        raise AssertionError("oversized file was read")

def test_duplicate_dataset_case_ids_are_rejected():
    result = MODULE.validate_lineage(manifest(), [record(), record()])
    assert any("duplicate case_id" in error for error in result["errors"])


def test_duplicate_citation_ids_within_case_are_rejected():
    value = record(citations=[("citation-a", "family-a"), ("citation-a", "family-a")])
    result = MODULE.validate_lineage(manifest(), [value])
    assert any("duplicate citation_id" in error for error in result["errors"])
