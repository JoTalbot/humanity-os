from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "benchmarks" / "validate_citation_eval_dataset.py"
SPEC = importlib.util.spec_from_file_location("citation_eval_dataset", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def record(**overrides):
    value = {
        "schema_version": "citation-eval/v2",
        "case_id": "case-001",
        "language": "en",
        "claim_template_id": "template-backup-encryption",
        "split": "train",
        "claim": "The backup is encrypted with AES-256-GCM.",
        "evidence": [{
            "citation_id": "source-a",
            "source_family_id": "family-a",
            "excerpt": "Encrypted backups use AES-256-GCM for stored files.",
            "quote_start": 0,
            "quote_end": 44,
            "quoted_text": "Encrypted backups use AES-256-GCM for stored",
        }],
        "annotations": [
            {"annotator_id": "a", "label": "supported", "rationale": "The quote directly supports the claim."},
            {"annotator_id": "b", "label": "supported", "rationale": "The quote directly supports the claim."},
        ],
        "adjudicated_label": None,
        "rationale": "Synthetic fixture without private or production data.",
    }
    value.update(overrides)
    return value


def test_valid_consensus_record_is_accepted():
    result = MODULE.validate_records([record()])
    assert result["valid"]
    assert result["adjudicated_label_counts"] == {"supported": 1}


def test_disagreement_requires_adjudication():
    value = record(annotations=[
        {"annotator_id": "a", "label": "supported", "rationale": "The quote directly supports the claim."},
        {"annotator_id": "b", "label": "insufficient", "rationale": "The quote does not establish all details."},
    ])
    assert any("requires adjudicated_label" in error for error in MODULE.validate_record(value))


def test_adjudication_resolves_disagreement():
    value = record(
        annotations=[
            {"annotator_id": "a", "label": "supported", "rationale": "The quote directly supports the claim."},
            {"annotator_id": "b", "label": "insufficient", "rationale": "The quote does not establish all details."},
        ],
        adjudicated_label="supported",
    )
    assert MODULE.validate_record(value) == []


def test_duplicate_json_keys_are_rejected():
    raw = b'{"case_id":"one","case_id":"two"}'
    try:
        MODULE.parse_jsonl(raw)
    except MODULE.DatasetError as exc:
        assert "duplicate JSON key" in str(exc)
    else:
        raise AssertionError("duplicate key was accepted")


def test_duplicate_case_ids_are_rejected():
    result = MODULE.validate_records([record(), record()])
    assert any("duplicate case_id" in error for error in result["errors"])


def test_quote_offsets_must_match_exact_excerpt():
    value = record(evidence=[{
        "citation_id": "source-a",
        "source_family_id": "family-a",
        "excerpt": "The source says encrypted backups.",
        "quote_start": 0,
        "quote_end": 12,
        "quoted_text": "not the quote",
    }])
    assert any("quote offsets" in error for error in MODULE.validate_record(value))


def test_mixed_label_requires_two_citations():
    value = record(
        annotations=[
            {"annotator_id": "a", "label": "mixed", "rationale": "Evidence sources conflict on this claim."},
            {"annotator_id": "b", "label": "mixed", "rationale": "Evidence sources conflict on this claim."},
        ],
    )
    assert any("at least two distinct citations" in error for error in MODULE.validate_record(value))


def test_oversized_dataset_is_rejected():
    try:
        MODULE.parse_jsonl(b" " * (MODULE.MAX_FILE_BYTES + 1))
    except MODULE.DatasetError as exc:
        assert "exceeds 2 MiB" in str(exc)
    else:
        raise AssertionError("oversized input was accepted")


def test_non_finite_json_number_is_rejected():
    try:
        MODULE.parse_jsonl(b'{"value":NaN}')
    except MODULE.DatasetError as exc:
        assert "non-finite" in str(exc)
    else:
        raise AssertionError("NaN was accepted")

def test_empty_dataset_is_rejected():
    assert not MODULE.validate_records([])["valid"]


def test_unhashable_label_fails_closed_without_crashing():
    value = record(annotations=[
        {"annotator_id": "a", "label": [], "rationale": "The quote directly supports the claim."},
        {"annotator_id": "b", "label": "supported", "rationale": "The quote directly supports the claim."},
    ])
    assert any("label is invalid" in error for error in MODULE.validate_record(value))

def test_mixed_label_requires_independent_source_families():
    value = record(
        evidence=[
            {"citation_id": "source-a", "source_family_id": "family-a", "excerpt": "First source excerpt.", "quote_start": 0, "quote_end": 12, "quoted_text": "First source"},
            {"citation_id": "source-b", "source_family_id": "family-a", "excerpt": "Second source excerpt.", "quote_start": 0, "quote_end": 13, "quoted_text": "Second source"},
        ],
        annotations=[
            {"annotator_id": "a", "label": "mixed", "rationale": "Evidence sources conflict on this claim."},
            {"annotator_id": "b", "label": "mixed", "rationale": "Evidence sources conflict on this claim."},
        ],
    )
    assert any("distinct source families" in error for error in MODULE.validate_record(value))


def test_source_family_cannot_cross_dataset_splits():
    first = record(split="train")
    second = record(case_id="case-002", split="test", claim_template_id="template-other")
    second["evidence"][0]["citation_id"] = "source-b"
    result = MODULE.validate_records([first, second])
    assert any("source_family_id family-a leaks" in error for error in result["errors"])


def test_claim_template_cannot_cross_dataset_splits():
    first = record(split="train")
    second = record(case_id="case-002", split="test")
    second["evidence"][0]["citation_id"] = "source-b"
    second["evidence"][0]["source_family_id"] = "family-b"
    result = MODULE.validate_records([first, second])
    assert any("claim_template_id template-backup-encryption leaks" in error for error in result["errors"])


def test_checked_in_synthetic_fixture_is_valid():
    fixture_path = Path(__file__).parents[1] / "benchmarks" / "fixtures" / "citation_eval_dataset.synthetic.jsonl"
    records = MODULE.parse_jsonl(fixture_path.read_bytes())
    assert MODULE.validate_records(records)["valid"]
