import pytest

from benchmarks.prototype_ocr_document_cluster_bootstrap import (
    bootstrap_document_cluster_intervals,
)


def _samples():
    return [
        {"document_id": "doc-a", "language": "en", "confidence": 95, "correct": True},
        {"document_id": "doc-a", "language": "en", "confidence": 90, "correct": False},
        {"document_id": "doc-b", "language": "uk", "confidence": 40, "correct": False},
        {"document_id": "doc-b", "language": "uk", "confidence": 60, "correct": True},
        {"document_id": "doc-c", "language": "en", "confidence": 80, "correct": True},
    ]


def test_cluster_bootstrap_is_reproducible_and_reports_document_level_intervals():
    first = bootstrap_document_cluster_intervals(_samples(), replicates=100, seed=17)
    second = bootstrap_document_cluster_intervals(_samples(), replicates=100, seed=17)
    assert first == second
    assert first["method"] == "document_cluster_percentile_bootstrap"
    assert first["document_count"] == 3
    assert first["sample_count"] == 5
    for key in ("expected_calibration_error", "brier_score"):
        low, high = first["overall"][f"{key}_ci_95"]
        assert 0 <= low <= high <= 1
        assert 0 <= first["overall"][key] <= 1


def test_resampling_unit_is_document_not_individual_sample():
    # With two documents, all samples in a selected document move together.
    # Repeated calls with the same seed must therefore preserve the same result.
    samples = [
        {"document_id": "large", "language": "en", "confidence": 100, "correct": True}
        for _ in range(20)
    ] + [
        {"document_id": "small", "language": "en", "confidence": 0, "correct": False}
    ]
    result = bootstrap_document_cluster_intervals(samples, replicates=100, seed=4)
    assert result["document_count"] == 2
    assert result["overall"]["brier_score"] == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"replicates": 99},
        {"replicates": 2_001},
        {"replicates": True},
        {"bin_count": 1},
        {"seed": -1},
        {"seed": True},
    ],
)
def test_invalid_work_parameters_are_rejected(kwargs):
    with pytest.raises(ValueError):
        bootstrap_document_cluster_intervals(_samples(), **kwargs)


def test_one_document_is_rejected_even_with_many_word_samples():
    samples = [
        {"document_id": "only", "language": "en", "confidence": 80, "correct": True},
        {"document_id": "only", "language": "en", "confidence": 70, "correct": False},
    ]
    with pytest.raises(ValueError, match="two distinct documents"):
        bootstrap_document_cluster_intervals(samples, replicates=100)


@pytest.mark.parametrize(
    "field,value",
    [
        ("document_id", "../secret"),
        ("document_id", ""),
        ("language", "en/../../x"),
        ("confidence", float("nan")),
        ("confidence", True),
        ("correct", 1),
    ],
)
def test_malformed_samples_fail_closed(field, value):
    sample = _samples()[0].copy()
    sample[field] = value
    with pytest.raises(ValueError):
        bootstrap_document_cluster_intervals(
            [sample, _samples()[2]], replicates=100
        )


def test_sample_and_document_cardinality_are_bounded():
    samples = _samples() * 1_001
    with pytest.raises(ValueError, match=r"limited to 5000 samples"):
        bootstrap_document_cluster_intervals(samples, replicates=100)

    many_documents = [
        {"document_id": f"doc-{index}", "language": "en", "confidence": 50, "correct": True}
        for index in range(501)
    ]
    with pytest.raises(ValueError, match="limited to 500 documents"):
        bootstrap_document_cluster_intervals(many_documents, replicates=100)



def test_bootstrap_work_cap_is_checked_before_extending_next_cluster(monkeypatch):
    import benchmarks.prototype_ocr_document_cluster_bootstrap as probe

    # Avoid spending time calculating metrics: this regression targets only
    # incremental work accounting across the 2,000,000-evaluation budget.
    monkeypatch.setattr(probe, "_metrics", lambda samples, bin_count: (0.0, 0.0))
    samples = [
        {
            "document_id": f"doc-{document:03d}",
            "language": "en",
            "confidence": 50,
            "correct": True,
        }
        for document in range(500)
        for _ in range(10)
    ]
    with pytest.raises(ValueError, match="bootstrap work is limited"):
        bootstrap_document_cluster_intervals(
            samples, replicates=2_000, seed=0
        )
