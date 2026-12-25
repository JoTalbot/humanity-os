"""Score human-labelled citation-support predictions without a model dependency.

Input is JSON Lines with: id, expected, predicted. The expected label must be
human-assigned; predicted may be not_assessed to represent abstention.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

ASSESSABLE = ("supported", "contradicted", "insufficient", "mixed")
PREDICTED = (*ASSESSABLE, "not_assessed")


def load_rows(path: Path) -> list[dict[str, Any]]:
    rows = []
    seen_ids = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {line_number}: invalid JSON: {exc.msg}") from exc
        if not isinstance(row, dict):
            raise TypeError(f"line {line_number}: each JSONL value must be an object")
        for key in ("id", "expected", "predicted"):
            if key not in row:
                raise ValueError(f"line {line_number}: missing required field {key!r}")
        case_id = row["id"]
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError(f"line {line_number}: id must be a non-empty string")
        if case_id in seen_ids:
            raise ValueError(f"line {line_number}: duplicate id {case_id!r}")
        seen_ids.add(case_id)
        if row["expected"] not in ASSESSABLE:
            raise ValueError(f"line {line_number}: invalid expected label {row['expected']!r}")
        if row["predicted"] not in PREDICTED:
            raise ValueError(f"line {line_number}: invalid predicted label {row['predicted']!r}")
        rows.append(row)
    if not rows:
        raise ValueError("input contains no labelled rows")
    return rows


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    labels = [label for label in ASSESSABLE if any(r["expected"] == label for r in rows)]
    matrix = {
        actual: {
            predicted: sum(
                r["expected"] == actual and r["predicted"] == predicted for r in rows
            )
            for predicted in PREDICTED
        }
        for actual in labels
    }
    per_class = {}
    f1_values = []
    for label in labels:
        tp = matrix[label][label]
        fp = sum(matrix[actual][label] for actual in labels if actual != label)
        fn = sum(matrix[label][predicted] for predicted in PREDICTED if predicted != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {
            "precision": round(precision, 6),
            "recall": round(recall, 6),
            "f1": round(f1, 6),
            "support": sum(matrix[label].values()),
        }
        f1_values.append(f1)

    non_supported = [r for r in rows if r["expected"] != "supported"]
    contradictions = [r for r in rows if r["expected"] == "contradicted"]
    abstentions = sum(r["predicted"] == "not_assessed" for r in rows)
    return {
        "case_count": len(rows),
        "label_counts": dict(Counter(r["expected"] for r in rows)),
        "per_class": per_class,
        "macro_f1_over_observed_expected_classes": round(sum(f1_values) / len(f1_values), 6),
        "false_support_rate": round(
            sum(r["predicted"] == "supported" for r in non_supported) / len(non_supported), 6
        ) if non_supported else None,
        "contradiction_miss_rate": round(
            sum(r["predicted"] != "contradicted" for r in contradictions) / len(contradictions), 6
        ) if contradictions else None,
        "abstention_rate": round(abstentions / len(rows), 6),
        "assessment_coverage": round(1 - abstentions / len(rows), 6),
        "confusion_matrix": matrix,
        "metric_notes": [
            "False-support rate denominator is all human-labelled non-supported cases.",
            "Contradiction misses include abstentions on contradicted cases.",
            "Macro-F1 averages only classes present in expected labels.",
            "Abstention is reported separately and is not silently counted as support.",
            "Metrics describe this labelled sample only; they do not establish truth or calibration.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path, help="JSONL file with id, expected, predicted")
    args = parser.parse_args()
    try:
        result = score(load_rows(args.predictions))
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
