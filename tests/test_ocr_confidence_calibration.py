import pytest

from benchmarks.prototype_ocr_confidence_calibration import (
    MAX_LANGUAGES,
    evaluate_confidence_calibration,
)


def test_perfectly_calibrated_binary_fixture_has_zero_brier_and_ece():
    result = evaluate_confidence_calibration([
        {"language": "en", "confidence": 0, "correct": False},
        {"language": "en", "confidence": 100, "correct": True},
        {"language": "uk", "confidence": 0, "correct": False},
        {"language": "uk", "confidence": 100, "correct": True},
    ])
    assert result["overall"]["expected_calibration_error"] == 0
    assert result["overall"]["brier_score"] == 0
    assert result["languages"]["en"]["sample_count"] == 2
    assert result["languages"]["uk"]["sample_count"] == 2


def test_overconfident_errors_are_visible_in_reliability_bin():
    result = evaluate_confidence_calibration([
        {"language": "en", "confidence": 95, "correct": False},
        {"language": "en", "confidence": 95, "correct": False},
        {"language": "en", "confidence": 95, "correct": True},
    ])
    assert result["overall"]["expected_calibration_error"] == pytest.approx(0.616667)
    occupied = [item for item in result["overall"]["bins"] if item["count"]]
    assert len(occupied) == 1
    assert occupied[0]["accuracy"] == pytest.approx(1 / 3)
    assert occupied[0]["mean_confidence"] == pytest.approx(0.95)
    assert occupied[0]["accuracy_ci_95_low"] <= 1 / 3
    assert occupied[0]["accuracy_ci_95_high"] >= 1 / 3


def test_wilson_accuracy_interval_is_bounded_and_wide_for_small_bins():
    result = evaluate_confidence_calibration([
        {"language": "en", "confidence": 80, "correct": True}
    ], bin_count=5)
    occupied = next(item for item in result["overall"]["bins"] if item["count"])
    assert occupied["accuracy_ci_95_low"] == pytest.approx(0.206549)
    assert occupied["accuracy_ci_95_high"] == 1.0
    assert occupied["accuracy_ci_95_low"] < occupied["accuracy"]


def test_empty_bins_are_explicit_and_empty_input_is_rejected():
    result = evaluate_confidence_calibration([
        {"language": "en", "confidence": 50, "correct": True}
    ], bin_count=5)
    assert len(result["overall"]["bins"]) == 5
    empty = [item for item in result["overall"]["bins"] if item["count"] == 0]
    assert len(empty) == 4
    assert all(item["accuracy_ci_95_low"] is None for item in empty)
    assert all(item["accuracy_ci_95_high"] is None for item in empty)
    with pytest.raises(ValueError, match="At least one"):
        evaluate_confidence_calibration([])


@pytest.mark.parametrize("confidence", [-1, 100.1, float("nan"), float("inf"), True, "90"])
def test_invalid_confidence_is_rejected(confidence):
    with pytest.raises(ValueError, match="confidence"):
        evaluate_confidence_calibration([
            {"language": "en", "confidence": confidence, "correct": True}
        ])


@pytest.mark.parametrize("correct", [0, 1, "true", None])
def test_correctness_requires_a_boolean_human_label(correct):
    with pytest.raises(ValueError, match="correct"):
        evaluate_confidence_calibration([
            {"language": "en", "confidence": 80, "correct": correct}
        ])


def test_sample_and_bin_work_are_bounded():
    with pytest.raises(ValueError, match="bin_count"):
        evaluate_confidence_calibration(
            [{"language": "en", "confidence": 50, "correct": True}],
            bin_count=1,
        )
    samples = [
        {"language": "en", "confidence": 50, "correct": True}
        for _ in range(5_001)
    ]
    with pytest.raises(ValueError, match="limited to"):
        evaluate_confidence_calibration(samples)


def test_oversized_integer_confidence_is_rejected_without_overflow():
    with pytest.raises(ValueError, match="confidence"):
        evaluate_confidence_calibration([
            {"language": "en", "confidence": 10**10000, "correct": True}
        ])


def test_distinct_language_output_is_bounded():
    samples = [
        {"language": f"lang{index:03d}", "confidence": 50, "correct": True}
        for index in range(MAX_LANGUAGES)
    ]
    result = evaluate_confidence_calibration(samples, bin_count=50)
    assert len(result["languages"]) == MAX_LANGUAGES
    assert all(len(item["bins"]) == 50 for item in result["languages"].values())

    samples.append({"language": "lang999", "confidence": 50, "correct": True})
    with pytest.raises(ValueError, match="distinct languages"):
        evaluate_confidence_calibration(samples, bin_count=50)
