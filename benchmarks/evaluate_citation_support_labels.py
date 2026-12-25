"""Score frozen citation-support predictions against adjudicated JSONL labels."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

LABELS = ("supported", "contradicted", "insufficient", "mixed")
ALL_LABELS = (*LABELS, "not_assessed")
REQUIRED = {"case_id", "gold_label", "predicted_label", "method_version"}

# Keep this offline helper bounded when pointed at an accidental or hostile file.
MAX_DATASET_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 100_000


class _InvalidJSON(ValueError):
    """A syntactically accepted by Python but invalid for this strict JSONL input."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _InvalidJSON(f"duplicate object key: {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise _InvalidJSON(f"non-standard JSON constant: {value}")


def load_rows(path: Path) -> list[dict[str, Any]]:
    # Read at most limit + 1 bytes so a file that grows after stat() cannot
    # bypass the bound and so memory use is capped before JSON decoding.
    with path.open("rb") as stream:
        raw = stream.read(MAX_DATASET_BYTES + 1)
    if len(raw) > MAX_DATASET_BYTES:
        raise ValueError(f"dataset exceeds {MAX_DATASET_BYTES} byte limit")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("dataset must be valid UTF-8") from exc

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(
                line,
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
            )
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {line_number}: invalid JSON: {exc}") from exc
        except _InvalidJSON as exc:
            raise ValueError(f"line {line_number}: invalid JSON: {exc}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"line {line_number}: each record must be an object")
        missing = REQUIRED - row.keys()
        if missing:
            raise ValueError(f"line {line_number}: missing fields {sorted(missing)}")
        case_id = row["case_id"]
        if not isinstance(case_id, str) or not case_id.strip() or case_id in seen:
            raise ValueError(f"line {line_number}: case_id must be non-empty and unique")
        seen.add(case_id)
        if not isinstance(row["gold_label"], str) or row["gold_label"] not in LABELS:
            raise ValueError(f"line {line_number}: invalid gold_label")
        if (
            not isinstance(row["predicted_label"], str)
            or row["predicted_label"] not in ALL_LABELS
        ):
            raise ValueError(f"line {line_number}: invalid predicted_label")
        if not isinstance(row["method_version"], str) or not row["method_version"].strip():
            raise ValueError(f"line {line_number}: method_version must be non-empty")
        confidence = row.get("confidence")
        if row["predicted_label"] == "not_assessed":
            if confidence is not None:
                raise ValueError(f"line {line_number}: abstentions must omit confidence")
        elif confidence is not None and (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= confidence <= 1
        ):
            raise ValueError(f"line {line_number}: confidence must be in [0, 1]")
        evidence_ids = row.get("evidence_ids", [])
        if not isinstance(evidence_ids, list) or any(
            not isinstance(item, str) for item in evidence_ids
        ):
            raise ValueError(f"line {line_number}: evidence_ids must be a list of strings")
        rows.append(row)
        if len(rows) > MAX_RECORDS:
            raise ValueError(f"dataset exceeds {MAX_RECORDS} record limit")
    if not rows:
        raise ValueError("dataset contains no records")
    return rows


def safe_ratio(numerator: int | float, denominator: int | float) -> float | None:
    return numerator / denominator if denominator else None


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    matrix = {gold: {pred: 0 for pred in ALL_LABELS} for gold in LABELS}
    for row in rows:
        matrix[row["gold_label"]][row["predicted_label"]] += 1

    per_class: dict[str, dict[str, float | int | None]] = {}
    f1_values: list[float] = []
    for label in LABELS:
        true_positive = matrix[label][label]
        actual = sum(matrix[label].values())
        predicted = sum(matrix[gold][label] for gold in LABELS)
        precision = safe_ratio(true_positive, predicted)
        recall = safe_ratio(true_positive, actual)
        if predicted == 0 and actual:
            precision = 0.0
        if actual == 0 and predicted:
            recall = 0.0
        f1 = (
            safe_ratio(2 * precision * recall, precision + recall)
            if precision is not None and recall is not None and precision + recall
            else (0.0 if precision == 0 or recall == 0 else None)
        )
        per_class[label] = {
            "support": actual,
            "predicted": predicted,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }
        if f1 is not None:
            f1_values.append(f1)

    total = len(rows)
    abstained = sum(row["predicted_label"] == "not_assessed" for row in rows)
    covered = total - abstained
    correct = sum(row["gold_label"] == row["predicted_label"] for row in rows)
    predicted_supported = sum(matrix[gold]["supported"] for gold in LABELS)
    false_supported = predicted_supported - matrix["supported"]["supported"]
    contradictions = sum(matrix["contradicted"].values())
    contradiction_misses = contradictions - matrix["contradicted"]["contradicted"]

    confidence_rows = [
        row
        for row in rows
        if row["predicted_label"] != "not_assessed"
        and row.get("confidence") is not None
    ]
    ece = None
    if confidence_rows:
        weighted_error = 0.0
        bin_count = 10
        for bin_index in range(bin_count):
            low = bin_index / bin_count
            high = (bin_index + 1) / bin_count
            bucket = [
                row
                for row in confidence_rows
                if low <= row["confidence"] < high
                or (bin_index == bin_count - 1 and row["confidence"] == 1)
            ]
            if bucket:
                accuracy = sum(
                    row["gold_label"] == row["predicted_label"] for row in bucket
                ) / len(bucket)
                confidence = sum(row["confidence"] for row in bucket) / len(bucket)
                weighted_error += len(bucket) / len(confidence_rows) * abs(
                    accuracy - confidence
                )
        ece = weighted_error

    methods = sorted({row["method_version"] for row in rows})
    if len(methods) != 1:
        raise ValueError("evaluate one frozen method_version per run")
    return {
        "case_count": total,
        "method_versions": methods,
        "confusion_matrix_gold_by_predicted": matrix,
        "per_class": per_class,
        "macro_f1": safe_ratio(sum(f1_values), len(f1_values)),
        "false_support_rate": safe_ratio(false_supported, predicted_supported),
        "false_support_count": false_supported,
        "predicted_support_count": predicted_supported,
        "contradiction_miss_rate": safe_ratio(contradiction_misses, contradictions),
        "contradiction_miss_count": contradiction_misses,
        "gold_contradiction_count": contradictions,
        "coverage": safe_ratio(covered, total),
        "abstention_rate": safe_ratio(abstained, total),
        "abstention_count": abstained,
        "selective_risk": safe_ratio(covered - correct, covered),
        "calibration_ece": ece,
        "calibration_case_count": len(confidence_rows),
        "limitations": [
            "Metrics describe agreement with adjudicated labels, not real-world truth.",
            "Confidence calibration is against label correctness, not truth probability.",
            "No confidence intervals, source-lineage split, or annotation agreement are computed.",
            "Small or imbalanced datasets can make aggregate metrics misleading.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="JSONL file of frozen labelled predictions")
    args = parser.parse_args()
    print(json.dumps(score(load_rows(args.dataset)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
