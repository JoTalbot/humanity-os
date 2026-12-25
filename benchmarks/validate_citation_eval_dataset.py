"""Validate a privacy-minimal, human-labelled citation evaluation JSONL dataset."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_RECORDS = 10_000
MAX_LINE_BYTES = 32 * 1024
MAX_EVIDENCE = 8
LABELS = {"supported", "contradicted", "insufficient", "mixed"}
REQUIRED_KEYS = {
    "schema_version", "case_id", "language", "claim", "claim_template_id", "split", "evidence",
    "annotations", "adjudicated_label", "rationale",
}
CASE_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}\Z")
OPAQUE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{2,127}\Z")
SPLITS = {"train", "dev", "test"}
LANGUAGE_RE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*\Z")


class DatasetError(ValueError):
    """Raised when the input cannot be safely parsed as an evaluation dataset."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DatasetError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise DatasetError(f"non-finite JSON number is not allowed: {value}")


def parse_jsonl(raw: bytes) -> list[dict[str, Any]]:
    if len(raw) > MAX_FILE_BYTES:
        raise DatasetError("dataset exceeds 2 MiB")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise DatasetError("dataset must be strict UTF-8") from exc

    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if len(line.encode("utf-8")) > MAX_LINE_BYTES:
            raise DatasetError(f"line {line_number} exceeds 32 KiB")
        try:
            value = json.loads(
                line,
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
            )
        except (json.JSONDecodeError, DatasetError) as exc:
            raise DatasetError(f"line {line_number}: {exc}") from exc
        if not isinstance(value, dict):
            raise DatasetError(f"line {line_number}: record must be a JSON object")
        records.append(value)
        if len(records) > MAX_RECORDS:
            raise DatasetError("dataset exceeds 10,000 records")
    return records


def _valid_text(value: Any, minimum: int, maximum: int) -> bool:
    return isinstance(value, str) and minimum <= len(value.strip()) <= maximum


def validate_record(record: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if set(record) != REQUIRED_KEYS:
        missing = sorted(REQUIRED_KEYS - set(record))
        extra = sorted(set(record) - REQUIRED_KEYS)
        if missing:
            errors.append(f"missing keys: {', '.join(missing)}")
        if extra:
            errors.append(f"unexpected keys: {', '.join(extra)}")

    if record.get("schema_version") != "citation-eval/v2":
        errors.append("schema_version must be citation-eval/v2")
    case_id = record.get("case_id")
    if not isinstance(case_id, str) or not CASE_ID_RE.fullmatch(case_id):
        errors.append("case_id must match [a-z0-9][a-z0-9._-]{2,63}")
    language = record.get("language")
    if not isinstance(language, str) or not LANGUAGE_RE.fullmatch(language):
        errors.append("language must be a simple BCP-47 language tag")
    if not _valid_text(record.get("claim"), 1, 2_000):
        errors.append("claim must contain 1..2000 characters")
    template_id = record.get("claim_template_id")
    if not isinstance(template_id, str) or not OPAQUE_ID_RE.fullmatch(template_id):
        errors.append("claim_template_id must be a bounded opaque identifier")
    split = record.get("split")
    if not isinstance(split, str) or split not in SPLITS:
        errors.append("split must be train, dev, or test")

    evidence = record.get("evidence")
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= MAX_EVIDENCE:
        errors.append("evidence must contain 1..8 entries")
        evidence = []
    citation_ids: set[str] = set()
    source_family_ids: set[str] = set()
    for index, item in enumerate(evidence):
        prefix = f"evidence[{index}]"
        if not isinstance(item, dict) or set(item) != {
            "citation_id", "source_family_id", "excerpt", "quote_start", "quote_end", "quoted_text"
        }:
            errors.append(f"{prefix} has an invalid shape")
            continue
        family_id = item["source_family_id"]
        if not isinstance(family_id, str) or not OPAQUE_ID_RE.fullmatch(family_id):
            errors.append(f"{prefix}.source_family_id must be a bounded opaque identifier")
        citation_id = item["citation_id"]
        if not isinstance(citation_id, str) or not citation_id.strip():
            errors.append(f"{prefix}.citation_id must be non-empty")
        elif citation_id in citation_ids:
            errors.append(f"{prefix}.citation_id is duplicated")
        else:
            citation_ids.add(citation_id)
        if isinstance(family_id, str) and OPAQUE_ID_RE.fullmatch(family_id):
            source_family_ids.add(family_id)
        excerpt = item["excerpt"]
        start = item["quote_start"]
        end = item["quote_end"]
        quote = item["quoted_text"]
        if not _valid_text(excerpt, 1, 5_000):
            errors.append(f"{prefix}.excerpt must contain 1..5000 characters")
        if (
            not isinstance(start, int) or isinstance(start, bool)
            or not isinstance(end, int) or isinstance(end, bool)
            or not isinstance(excerpt, str)
            or not isinstance(quote, str)
            or start < 0 or end <= start or end > len(excerpt)
            or excerpt[start:end] != quote
        ):
            errors.append(f"{prefix} quote offsets must identify quoted_text exactly")

    annotations = record.get("annotations")
    if not isinstance(annotations, list) or len(annotations) < 2:
        errors.append("annotations must contain at least two independent labels")
        annotations = []
    annotator_ids: set[str] = set()
    annotation_labels: list[str] = []
    for index, annotation in enumerate(annotations):
        prefix = f"annotations[{index}]"
        if not isinstance(annotation, dict) or set(annotation) != {
            "annotator_id", "label", "rationale"
        }:
            errors.append(f"{prefix} has an invalid shape")
            continue
        annotator_id = annotation["annotator_id"]
        if not isinstance(annotator_id, str) or not annotator_id.strip():
            errors.append(f"{prefix}.annotator_id must be non-empty")
        elif annotator_id in annotator_ids:
            errors.append(f"{prefix}.annotator_id must be unique")
        else:
            annotator_ids.add(annotator_id)
        label = annotation["label"]
        if not isinstance(label, str) or label not in LABELS:
            errors.append(f"{prefix}.label is invalid")
        else:
            annotation_labels.append(label)
        if not _valid_text(annotation["rationale"], 10, 500):
            errors.append(f"{prefix}.rationale must contain 10..500 characters")

    adjudicated = record.get("adjudicated_label")
    if adjudicated is not None and (not isinstance(adjudicated, str) or adjudicated not in LABELS):
        errors.append("adjudicated_label is invalid")
    if len(annotation_labels) == len(annotations) and annotation_labels:
        disagreement = len(set(annotation_labels)) > 1
        if disagreement and adjudicated is None:
            errors.append("disagreement requires adjudicated_label")
        if not disagreement and adjudicated not in (None, annotation_labels[0]):
            errors.append("adjudicated_label conflicts with unanimous annotations")

    if not _valid_text(record.get("rationale"), 10, 1_000):
        errors.append("rationale must contain 10..1000 characters")
    effective_label = adjudicated or (
        annotation_labels[0] if annotation_labels and len(set(annotation_labels)) == 1 else None
    )
    if effective_label == "mixed" and len(citation_ids) < 2:
        errors.append("mixed label requires at least two distinct citations")
    if effective_label == "mixed" and len(source_family_ids) < 2:
        errors.append("mixed label requires evidence from at least two distinct source families")
    return errors


def validate_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    errors: list[str] = []
    if not records:
        errors.append("dataset must contain at least one record")
    seen_ids: set[str] = set()
    family_splits: dict[str, str] = {}
    template_splits: dict[str, str] = {}
    counts: Counter[str] = Counter()
    for index, record in enumerate(records, start=1):
        case_id = record.get("case_id")
        if isinstance(case_id, str):
            if case_id in seen_ids:
                errors.append(f"record {index}: duplicate case_id {case_id}")
            seen_ids.add(case_id)
        record_errors = validate_record(record)
        errors.extend(f"record {index}: {error}" for error in record_errors)
        split = record.get("split")
        template_id = record.get("claim_template_id")
        if isinstance(split, str) and split in SPLITS:
            if isinstance(template_id, str) and OPAQUE_ID_RE.fullmatch(template_id):
                prior = template_splits.setdefault(template_id, split)
                if prior != split:
                    errors.append(f"record {index}: claim_template_id {template_id} leaks across dataset splits")
            evidence = record.get("evidence")
            if isinstance(evidence, list):
                for item in evidence:
                    if not isinstance(item, dict):
                        continue
                    family_id = item.get("source_family_id")
                    if isinstance(family_id, str) and OPAQUE_ID_RE.fullmatch(family_id):
                        prior = family_splits.setdefault(family_id, split)
                        if prior != split:
                            errors.append(f"record {index}: source_family_id {family_id} leaks across dataset splits")
        if not record_errors:
            annotations = record["annotations"]
            label = record["adjudicated_label"] or annotations[0]["label"]
            counts[label] += 1
    return {
        "valid": not errors,
        "record_count": len(records),
        "adjudicated_label_counts": dict(sorted(counts.items())),
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="UTF-8 JSONL evaluation dataset")
    args = parser.parse_args()
    try:
        records = parse_jsonl(args.dataset.read_bytes())
    except (OSError, DatasetError) as exc:
        print(json.dumps({"valid": False, "errors": [str(exc)]}, indent=2))
        return 1
    result = validate_records(records)
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
