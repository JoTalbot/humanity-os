"""Validate an offline claim-to-passage corpus and score supplied labels.

This tool never generates semantic judgments and never performs network I/O.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

LABELS = {
    "supported",
    "partially_supported",
    "unsupported",
    "contradicted",
    "insufficient_context",
    "review_required",
}
REQUIRED_CORPUS = {
    "case_id",
    "failure_class",
    "claim",
    "passage",
    "expected_label",
    "passage_sha256",
}
REQUIRED_PREDICTION = {"case_id", "predicted_label"}


class CorpusError(ValueError):
    """Raised when the evaluation input is malformed or inconsistent."""


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise CorpusError(f"cannot read {path}: {exc}") from exc
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CorpusError(f"{path}:{line_number}: invalid JSON: {exc.msg}") from exc
        if not isinstance(value, dict):
            raise CorpusError(f"{path}:{line_number}: each JSONL row must be an object")
        records.append(value)
    if not records:
        raise CorpusError(f"{path}: no records found")
    return records


def load_corpus(path: Path) -> list[dict[str, Any]]:
    rows = _read_jsonl(path)
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        missing = REQUIRED_CORPUS - row.keys()
        if missing:
            raise CorpusError(f"{path}: row {index} missing keys: {', '.join(sorted(missing))}")
        case_id = row["case_id"]
        if not isinstance(case_id, str) or not case_id.strip():
            raise CorpusError(f"{path}: row {index} has an invalid case_id")
        if case_id in seen:
            raise CorpusError(f"{path}: duplicate case_id {case_id!r}")
        seen.add(case_id)
        for field in ("failure_class", "claim", "passage"):
            if not isinstance(row[field], str) or not row[field].strip():
                raise CorpusError(f"{path}: {case_id}: {field} must be a non-empty string")
        if not isinstance(row["expected_label"], str) or row["expected_label"] not in LABELS:
            raise CorpusError(f"{path}: {case_id}: invalid expected_label")
        digest = hashlib.sha256(row["passage"].encode("utf-8")).hexdigest()
        if row["passage_sha256"] != digest:
            raise CorpusError(f"{path}: {case_id}: passage_sha256 mismatch")
    return rows


def load_predictions(path: Path, case_ids: set[str]) -> dict[str, str]:
    rows = _read_jsonl(path)
    predictions: dict[str, str] = {}
    for index, row in enumerate(rows, start=1):
        missing = REQUIRED_PREDICTION - row.keys()
        if missing:
            raise CorpusError(f"{path}: row {index} missing keys: {', '.join(sorted(missing))}")
        case_id = row["case_id"]
        label = row["predicted_label"]
        if not isinstance(case_id, str) or not case_id:
            raise CorpusError(f"{path}: row {index} has an invalid case_id")
        if case_id not in case_ids:
            raise CorpusError(f"{path}: unknown case_id {case_id!r}")
        if case_id in predictions:
            raise CorpusError(f"{path}: duplicate prediction for {case_id!r}")
        if not isinstance(label, str) or label not in LABELS:
            raise CorpusError(f"{path}: {case_id}: invalid predicted_label")
        predictions[case_id] = label
    missing_ids = case_ids - predictions.keys()
    if missing_ids:
        raise CorpusError(f"{path}: missing predictions for: {', '.join(sorted(missing_ids))}")
    return predictions


def build_report(
    corpus: list[dict[str, Any]], predictions: dict[str, str] | None
) -> dict[str, Any]:
    by_class: dict[str, Counter[str]] = defaultdict(Counter)
    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    false_supported = 0
    non_supported_expected = 0
    for row in corpus:
        expected = row["expected_label"]
        by_class[row["failure_class"]][expected] += 1
        if predictions is not None:
            predicted = predictions[row["case_id"]]
            confusion[expected][predicted] += 1
            if expected != "supported":
                non_supported_expected += 1
                if predicted == "supported":
                    false_supported += 1
    report: dict[str, Any] = {
        "corpus_version": "citation-eval-v1",
        "case_count": len(corpus),
        "failure_class_counts": {
            key: dict(sorted(value.items())) for key, value in sorted(by_class.items())
        },
        "labels": sorted(LABELS),
        "semantic_predictions_generated": False,
    }
    if predictions is not None:
        report["prediction_metrics"] = {
            "confusion_matrix": {
                expected: dict(sorted(predicted.items()))
                for expected, predicted in sorted(confusion.items())
            },
            "false_support_count": false_supported,
            "non_supported_expected_count": non_supported_expected,
            "false_support_rate": (
                false_supported / non_supported_expected if non_supported_expected else None
            ),
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus",
        type=Path,
        default=Path("research/fixtures/citation_eval_v1.jsonl"),
    )
    parser.add_argument("--predictions", type=Path)
    args = parser.parse_args()
    try:
        corpus = load_corpus(args.corpus)
        predictions = None
        if args.predictions:
            predictions = load_predictions(
                args.predictions, {row["case_id"] for row in corpus}
            )
        report = build_report(corpus, predictions)
    except CorpusError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
