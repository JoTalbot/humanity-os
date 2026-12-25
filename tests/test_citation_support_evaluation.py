"""Focused regressions for the offline citation-support scorer."""
import json
from pathlib import Path
from runpy import run_path

import pytest

# The repository's benchmarks directory is not an installed Python package.
# Load this standalone research script by path so pytest does not depend on
# adding the repository root to sys.path or on namespace-package behavior.
_SCORER = run_path(
    str(
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "evaluate_citation_support_predictions.py"
    )
)
load_rows = _SCORER["load_rows"]
score = _SCORER["score"]


def test_score_reports_false_support_and_abstention_conservatively():
    rows = [
        {"id": "s1", "expected": "supported", "predicted": "supported"},
        {"id": "s2", "expected": "supported", "predicted": "contradicted"},
        {"id": "c1", "expected": "contradicted", "predicted": "supported"},
        {"id": "c2", "expected": "contradicted", "predicted": "not_assessed"},
        {"id": "i1", "expected": "insufficient", "predicted": "insufficient"},
        {"id": "m1", "expected": "mixed", "predicted": "supported"},
    ]

    result = score(rows)

    assert result["case_count"] == 6
    assert result["false_support_rate"] == round(2 / 4, 6)
    assert result["contradiction_miss_rate"] == round(2 / 2, 6)
    assert result["abstention_rate"] == round(1 / 6, 6)
    assert result["assessment_coverage"] == round(5 / 6, 6)
    assert result["per_class"]["supported"]["precision"] == round(1 / 3, 6)
    assert result["per_class"]["supported"]["recall"] == round(1 / 2, 6)
    assert result["confusion_matrix"]["contradicted"]["not_assessed"] == 1


def test_score_returns_none_for_undefined_rates():
    result = score([
        {"id": "s1", "expected": "supported", "predicted": "supported"},
    ])

    assert result["false_support_rate"] is None
    assert result["contradiction_miss_rate"] is None
    assert result["macro_f1_over_observed_expected_classes"] == 1.0


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ('{"id":"x","expected":"supported","predicted":"supported"', "invalid JSON"),
        ('{"expected":"supported","predicted":"supported"}', "missing required field"),
        ('{"id":" ","expected":"supported","predicted":"supported"}', "non-empty string"),
        ('{"id":"x","expected":"unknown","predicted":"supported"}', "invalid expected label"),
        ('{"id":"x","expected":"supported","predicted":"unknown"}', "invalid predicted label"),
    ],
)
def test_load_rows_rejects_invalid_records(tmp_path, payload, message):
    path = tmp_path / "predictions.jsonl"
    path.write_text(payload + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        load_rows(path)


def test_load_rows_rejects_duplicate_ids_and_empty_input(tmp_path):
    path = tmp_path / "predictions.jsonl"
    row = json.dumps({"id": "same", "expected": "supported", "predicted": "supported"})
    path.write_text(row + "\n" + row + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate id"):
        load_rows(path)

    path.write_text(" \n\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no labelled rows"):
        load_rows(path)


def test_load_rows_rejects_non_object_jsonl_values_with_type_error(tmp_path):
    path = tmp_path / "predictions.jsonl"
    path.write_text("[]\n", encoding="utf-8")

    with pytest.raises(TypeError, match="must be an object"):
        load_rows(path)
