"""Focused tests for the dependency-free citation-support evaluation scorer."""
import json

import pytest

from benchmarks.evaluate_citation_support_labels import load_rows, score


def _row(case_id, gold, predicted, confidence=None):
    row = {
        "case_id": case_id,
        "gold_label": gold,
        "predicted_label": predicted,
        "method_version": "fixture@1",
        "evidence_ids": ["source#span"],
    }
    if confidence is not None:
        row["confidence"] = confidence
    return row


def test_score_reports_false_support_contradiction_misses_and_abstention():
    rows = [
        _row("1", "supported", "supported", 0.9),
        _row("2", "contradicted", "supported", 0.8),
        _row("3", "contradicted", "not_assessed"),
        _row("4", "insufficient", "insufficient", 0.7),
        _row("5", "mixed", "contradicted", 0.6),
    ]

    result = score(rows)

    assert result["false_support_rate"] == 0.5
    assert result["contradiction_miss_rate"] == 1.0
    assert result["coverage"] == 0.8
    assert result["abstention_rate"] == 0.2
    assert result["selective_risk"] == 0.5
    assert result["case_count"] == 5
    assert result["calibration_ece"] == pytest.approx(0.45)


def test_load_rows_rejects_duplicate_case_ids(tmp_path):
    path = tmp_path / "labels.jsonl"
    row = _row("duplicate", "supported", "supported")
    path.write_text(
        json.dumps(row) + "\n" + json.dumps(row) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="unique"):
        load_rows(path)


def test_load_rows_rejects_confidence_on_abstention(tmp_path):
    path = tmp_path / "labels.jsonl"
    path.write_text(
        json.dumps(_row("1", "supported", "not_assessed", 0.4)),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="abstentions"):
        load_rows(path)


def test_score_requires_one_frozen_method_version():
    rows = [
        _row("1", "supported", "supported"),
        _row("2", "supported", "supported"),
    ]
    rows[1]["method_version"] = "fixture@2"

    with pytest.raises(ValueError, match="one frozen method_version"):
        score(rows)


def test_macro_f1_counts_a_class_with_no_predictions_as_zero():
    rows = [
        _row("1", "supported", "supported"),
        _row("2", "contradicted", "supported"),
        _row("3", "insufficient", "supported"),
        _row("4", "mixed", "supported"),
    ]

    result = score(rows)

    assert result["per_class"]["contradicted"]["f1"] == 0.0
    assert result["macro_f1"] == 0.1
