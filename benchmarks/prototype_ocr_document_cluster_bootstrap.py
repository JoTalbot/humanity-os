"""Research-only document-cluster bootstrap for OCR calibration metrics.

The prototype accepts confidence values and human correctness labels, never OCR
source text. Documents are resampled as whole clusters to avoid pretending
that words from the same document are independent observations.
"""
from __future__ import annotations

import math
import random
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping

MAX_SAMPLES = 5_000
MAX_DOCUMENTS = 500
MAX_BOOTSTRAP_REPLICATES = 2_000
MAX_BOOTSTRAP_WORK = 2_000_000
DEFAULT_REPLICATES = 500
DEFAULT_BINS = 10
_DOCUMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _metrics(samples: list[tuple[float, bool]], bin_count: int) -> tuple[float, float]:
    buckets: list[list[tuple[float, bool]]] = [[] for _ in range(bin_count)]
    brier_total = 0.0
    for confidence, correct in samples:
        index = min(int(confidence * bin_count), bin_count - 1)
        buckets[index].append((confidence, correct))
        brier_total += (confidence - float(correct)) ** 2

    weighted_error = 0.0
    for bucket in buckets:
        if bucket:
            mean_confidence = sum(item[0] for item in bucket) / len(bucket)
            accuracy = sum(item[1] for item in bucket) / len(bucket)
            weighted_error += abs(mean_confidence - accuracy) * len(bucket)
    count = len(samples)
    return weighted_error / count, brier_total / count


def bootstrap_document_cluster_intervals(
    samples: Iterable[Mapping[str, object]],
    *,
    bin_count: int = DEFAULT_BINS,
    replicates: int = DEFAULT_REPLICATES,
    seed: int = 0,
) -> dict:
    """Estimate percentile intervals by resampling whole documents.

    Returns two-sided 95% percentile intervals for ECE and Brier score. This
    quantifies sampling variability under document-level exchangeability; it
    does not correct corpus-selection bias or guarantee representativeness.
    """
    if type(bin_count) is not int or not 2 <= bin_count <= 50:
        raise ValueError("bin_count must be an integer from 2 through 50")
    if type(replicates) is not int or not 100 <= replicates <= MAX_BOOTSTRAP_REPLICATES:
        raise ValueError(
            f"replicates must be an integer from 100 through {MAX_BOOTSTRAP_REPLICATES}"
        )
    if type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("seed must be an integer from 0 through 2**32-1")

    documents: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    sample_count = 0
    for sample in samples:
        sample_count += 1
        if sample_count > MAX_SAMPLES:
            raise ValueError(f"OCR calibration is limited to {MAX_SAMPLES} samples")
        if not isinstance(sample, Mapping):
            raise TypeError("Each OCR calibration sample must be a mapping")
        document_id = sample.get("document_id")
        if (
            not isinstance(document_id, str)
            or not _DOCUMENT_ID.fullmatch(document_id)
        ):
            raise ValueError("Each sample must declare a valid document_id")
        language = sample.get("language")
        if (
            not isinstance(language, str)
            or len(language) > 35
            or not re.fullmatch(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*", language)
        ):
            raise ValueError("Each sample must declare a valid language tag")
        confidence = sample.get("confidence")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= confidence <= 100
            or not math.isfinite(confidence)
        ):
            raise ValueError("confidence must be a finite number from 0 through 100")
        correct = sample.get("correct")
        if type(correct) is not bool:
            raise ValueError("correct must be a boolean human-verified label")
        documents[document_id].append((float(confidence) / 100.0, correct))
        if len(documents) > MAX_DOCUMENTS:
            raise ValueError(f"OCR calibration is limited to {MAX_DOCUMENTS} documents")

    if sample_count == 0:
        raise ValueError("At least one OCR calibration sample is required")
    if len(documents) < 2:
        raise ValueError("At least two distinct documents are required")

    document_ids = sorted(documents)
    rng = random.Random(seed)
    ece_values: list[float] = []
    brier_values: list[float] = []
    processed_samples = 0

    for _ in range(replicates):
        resampled: list[tuple[float, bool]] = []
        for _ in document_ids:
            cluster = documents[rng.choice(document_ids)]
            next_work = processed_samples + len(cluster)
            if next_work > MAX_BOOTSTRAP_WORK:
                raise ValueError(
                    f"bootstrap work is limited to {MAX_BOOTSTRAP_WORK} sample evaluations"
                )
            resampled.extend(cluster)
            processed_samples = next_work
        ece, brier = _metrics(resampled, bin_count)
        ece_values.append(ece)
        brier_values.append(brier)

    point_ece, point_brier = _metrics(
        [item for group in documents.values() for item in group], bin_count
    )
    return {
        "method": "document_cluster_percentile_bootstrap",
        "confidence_level": 0.95,
        "document_count": len(documents),
        "sample_count": sample_count,
        "replicates": replicates,
        "seed": seed,
        "overall": {
            "expected_calibration_error": round(point_ece, 6),
            "brier_score": round(point_brier, 6),
            "expected_calibration_error_ci_95": [
                round(_percentile(ece_values, 0.025), 6),
                round(_percentile(ece_values, 0.975), 6),
            ],
            "brier_score_ci_95": [
                round(_percentile(brier_values, 0.025), 6),
                round(_percentile(brier_values, 0.975), 6),
            ],
        },
        "limitations": [
            "documents are treated as exchangeable sampling clusters",
            "intervals do not correct corpus-selection or annotation bias",
            "few documents produce unstable intervals regardless of token count",
            "fixed-width ECE remains sensitive to bin count and sample mix",
        ],
    }
