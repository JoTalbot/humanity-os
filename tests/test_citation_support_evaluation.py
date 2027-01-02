"""Focused tests for the dependency-free citation-support evaluation scorer."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

BENCHMARK_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "evaluate_citation_support_labels.py"
)
SPEC = importlib.util.spec_from_file_location(
    "_citation_support_evaluation", BENCHMARK_PATH
)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load citation-support evaluator")
EVALUATOR = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = EVALUATOR
SPEC.loader.exec_module(EVALUATOR)
load_rows = EVALUATOR.load_rows
score = EVALUATOR.score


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

def test_load_rows_rejects_duplicate_json_keys_at_any_depth(tmp_path):
    path = tmp_path / "labels.jsonl"
    path.write_text(
        '{"case_id":"1","gold_label":"supported","predicted_label":"supported",'
        '"method_version":"fixture@1","meta":{"tag":"a","tag":"b"}}\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate object key"):
        load_rows(path)

def test_load_rows_preserves_unicode_line_separator_inside_json_string(tmp_path):
    path = tmp_path / "labels.jsonl"
    row = _row("1", "supported", "supported")
    row["note"] = "first line\u2028second line"
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")

    loaded = load_rows(path)

    assert loaded[0]["note"] == "first line\u2028second line"

def test_load_rows_rejects_non_standard_json_constants(tmp_path):
    path = tmp_path / "labels.jsonl"
    path.write_text(
        '{"case_id":"1","gold_label":"supported","predicted_label":"supported",'
        '"method_version":"fixture@1","extra":NaN}\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="non-standard JSON constant"):
        load_rows(path)

def test_load_rows_bounds_total_input_bytes(tmp_path, monkeypatch):
    path = tmp_path / "labels.jsonl"
    path.write_bytes(b"x" * 33)
    monkeypatch.setattr(EVALUATOR, "MAX_DATASET_BYTES", 32)

    with pytest.raises(ValueError, match="byte limit"):
        load_rows(path)

def test_load_rows_bounds_record_count(tmp_path, monkeypatch):
    path = tmp_path / "labels.jsonl"
    row = _row("1", "supported", "supported")
    path.write_text(json.dumps(row) + "\n" + json.dumps(row | {"case_id": "2"}))
    monkeypatch.setattr(EVALUATOR, "MAX_RECORDS", 1)

    with pytest.raises(ValueError, match="record limit"):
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

def test_load_rows_rejects_empty_source_group_id(tmp_path):
    path = tmp_path / "labels.jsonl"
    row = _row("1", "supported", "supported") | {"source_group_id": " "}
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="source_group_id"):
        load_rows(path)

def test_cluster_bootstrap_is_deterministic_and_reports_group_intervals():
    rows = []
    for index in range(10):
        rows.append(
            _row(f"{index}-supported", "supported", "supported")
            | {"source_group_id": f"lineage-{index}"}
        )
        rows.append(
            _row(f"{index}-contradicted", "contradicted", "supported")
            | {"source_group_id": f"lineage-{index}"}
        )

    first = EVALUATOR.cluster_bootstrap(rows, replicates=200, seed=17)
    second = EVALUATOR.cluster_bootstrap(rows, replicates=200, seed=17)

    assert first == second
    assert first["resampling_unit"] == "source_group_id"
    assert first["independent_source_groups"] == 10
    assert first["intervals"]["false_support_rate"]["lower_95"] == pytest.approx(0.5)
    assert first["intervals"]["false_support_rate"]["upper_95"] == pytest.approx(0.5)
    assert first["intervals"]["contradiction_miss_rate"]["lower_95"] == pytest.approx(1.0)

def test_cluster_bootstrap_rejects_too_few_independent_groups():
    rows = [
        _row(str(index), "supported", "supported")
        | {"source_group_id": f"lineage-{index}"}
        for index in range(9)
    ]

    with pytest.raises(ValueError, match="at least 10"):
        EVALUATOR.cluster_bootstrap(rows, replicates=100)

def test_cluster_bootstrap_rejects_missing_group_metadata():
    rows = [_row(str(index), "supported", "supported") for index in range(10)]

    with pytest.raises(ValueError, match="source_group_id"):
        EVALUATOR.cluster_bootstrap(rows, replicates=100)

def test_cluster_bootstrap_rejects_invalid_replicate_count():
    rows = [
        _row(str(index), "supported", "supported")
        | {"source_group_id": f"lineage-{index}"}
        for index in range(10)
    ]

    with pytest.raises(ValueError, match="100 and 10000"):
        EVALUATOR.cluster_bootstrap(rows, replicates=99)


def test_cluster_bootstrap_keeps_macro_f1_class_set_when_rare_class_is_absent():
    rows = []
    for index in range(9):
        rows.append(
            _row(f"common-{index}", "supported", "supported")
            | {"source_group_id": f"lineage-{index}"}
        )
    rows.append(
        _row("rare", "contradicted", "supported")
        | {"source_group_id": "lineage-rare"}
    )

    result = EVALUATOR.cluster_bootstrap(rows, replicates=200, seed=0)

    interval = result["intervals"]["macro_f1"]
    assert interval["lower_95"] < 0.5
    assert interval["upper_95"] == pytest.approx(0.5)


def test_cluster_bootstrap_stops_at_sampled_row_work_limit(monkeypatch):
    rows = [
        _row(str(index), "supported", "supported")
        | {"source_group_id": f"lineage-{index}"}
        for index in range(10)
    ]
    monkeypatch.setattr(EVALUATOR, "MAX_BOOTSTRAP_ROW_VISITS", 10)

    with pytest.raises(ValueError, match="sampled-row work limit"):
        EVALUATOR.cluster_bootstrap(rows, replicates=100, seed=0)


def test_cluster_bootstrap_rejects_oversized_in_memory_rows(monkeypatch):
    rows = [
        _row(str(index), "supported", "supported")
        | {"source_group_id": f"lineage-{index}"}
        for index in range(10)
    ]
    monkeypatch.setattr(EVALUATOR, "MAX_RECORDS", 9)

    with pytest.raises(ValueError, match="record limit"):
        EVALUATOR.cluster_bootstrap(rows, replicates=100)



def test_point_score_limitations_describe_point_estimates():
    result = score([_row("1", "supported", "supported")])

    assert any(
        "Point estimates do not include confidence intervals" in item
        for item in result["limitations"]
    )
