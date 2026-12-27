"""Research-only calibration diagnostics for OCR confidence scores.

Inputs are confidence values in Tesseract's 0..100 scale and human-verified
correctness labels. The prototype never accepts or emits OCR source text.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping

MAX_SAMPLES = 5_000
DEFAULT_BINS = 10


def _validate_sample(sample: Mapping[str, object]) -> tuple[str, float, bool]:
    language = sample.get("language")
    confidence = sample.get("confidence")
    correct = sample.get("correct")
    if (
        not isinstance(language, str)
        or len(language) > 35
        or not re.fullmatch(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*", language)
    ):
        raise ValueError("Each sample must declare a valid language tag")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not math.isfinite(confidence)
        or not 0 <= confidence <= 100
    ):
        raise ValueError("confidence must be a finite number from 0 through 100")
    if type(correct) is not bool:
        raise ValueError("correct must be a boolean human-verified label")
    return language.lower(), float(confidence) / 100.0, correct


def _summarize(samples: list[tuple[float, bool]], bin_count: int) -> dict:
    buckets: list[list[tuple[float, bool]]] = [[] for _ in range(bin_count)]
    brier_total = 0.0
    for confidence, correct in samples:
        bucket_index = min(int(confidence * bin_count), bin_count - 1)
        buckets[bucket_index].append((confidence, correct))
        brier_total += (confidence - float(correct)) ** 2

    bins = []
    weighted_error = 0.0
    max_error = 0.0
    for index, bucket in enumerate(buckets):
        if bucket:
            mean_confidence = sum(item[0] for item in bucket) / len(bucket)
            accuracy = sum(item[1] for item in bucket) / len(bucket)
            gap = abs(mean_confidence - accuracy)
            weighted_error += gap * len(bucket)
            max_error = max(max_error, gap)
        else:
            mean_confidence = None
            accuracy = None
        bins.append({
            "lower_bound": index / bin_count,
            "upper_bound": (index + 1) / bin_count,
            "count": len(bucket),
            "mean_confidence": round(mean_confidence, 6) if mean_confidence is not None else None,
            "accuracy": round(accuracy, 6) if accuracy is not None else None,
        })

    count = len(samples)
    return {
        "sample_count": count,
        "expected_calibration_error": round(weighted_error / count, 6),
        "maximum_calibration_error": round(max_error, 6),
        "brier_score": round(brier_total / count, 6),
        "bins": bins,
    }


def evaluate_confidence_calibration(
    samples: Iterable[Mapping[str, object]], *, bin_count: int = DEFAULT_BINS
) -> dict:
    """Summarize confidence calibration overall and per language.

    Confidence is interpreted as a percentage (0..100); correctness must be
    independently labeled by a human. Empty bins are retained explicitly.
    """
    if type(bin_count) is not int or not 2 <= bin_count <= 50:
        raise ValueError("bin_count must be an integer from 2 through 50")

    normalized: list[tuple[str, float, bool]] = []
    grouped: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    for index, sample in enumerate(samples, 1):
        if index > MAX_SAMPLES:
            raise ValueError(f"OCR calibration is limited to {MAX_SAMPLES} samples")
        if not isinstance(sample, Mapping):
            raise TypeError("Each OCR calibration sample must be a mapping")
        language, confidence, correct = _validate_sample(sample)
        normalized.append((language, confidence, correct))
        grouped[language].append((confidence, correct))

    if not normalized:
        raise ValueError("At least one OCR calibration sample is required")

    return {
        "confidence_scale": "0_to_100",
        "bin_count": bin_count,
        "overall": _summarize(
            [(confidence, correct) for _, confidence, correct in normalized],
            bin_count,
        ),
        "languages": {
            language: _summarize(group, bin_count)
            for language, group in sorted(grouped.items())
        },
    }
