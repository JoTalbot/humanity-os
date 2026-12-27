import pytest

from benchmarks.prototype_ocr_metric_diagnostics import evaluate_page_diagnostics


def test_macro_metrics_expose_short_page_failure_hidden_by_long_page():
    result = evaluate_page_diagnostics([
        {"language": "en", "reference": "a" * 1000, "recognized": "a" * 1000},
        {"language": "en", "reference": "critical", "recognized": "xxxxxxxx"},
    ])
    overall = result["overall"]
    assert overall["micro_cer"] < 0.01
    assert overall["macro_page_cer"] == pytest.approx(0.5)
    assert overall["worst_page_cer"] == 1.0
    assert result["worst_pages_by_cer"][0]["page_index"] == 2


def test_metrics_are_grouped_by_language_without_echoing_text():
    result = evaluate_page_diagnostics([
        {"language": "en", "reference": "hello world", "recognized": "hello world"},
        {"language": "uk", "reference": "привіт світ", "recognized": "привіт світ"},
    ])
    assert result["languages"]["en"]["macro_page_cer"] == 0
    assert result["languages"]["uk"]["macro_page_wer"] == 0
    assert "hello world" not in str(result)
    assert "привіт світ" not in str(result)


def test_empty_or_malformed_corpus_fails_closed():
    with pytest.raises(ValueError, match="At least one"):
        evaluate_page_diagnostics([])
    with pytest.raises(ValueError, match="reference"):
        evaluate_page_diagnostics([
            {"language": "en", "reference": " ", "recognized": ""}
        ])


def test_worst_limit_is_bounded_and_deterministic():
    samples = [
        {"language": "en", "reference": "alpha", "recognized": "beta"},
        {"language": "en", "reference": "gamma", "recognized": "delta"},
    ]
    result = evaluate_page_diagnostics(samples, worst_limit=1)
    assert len(result["worst_pages_by_cer"]) == 1
    assert result["worst_pages_by_cer"][0]["page_index"] == 1
    assert len(result["worst_pages_by_wer"]) == 1
    assert result["worst_pages_by_wer"][0]["page_index"] == 1
    with pytest.raises(ValueError, match="worst_limit"):
        evaluate_page_diagnostics(samples, worst_limit=0)


def test_cer_and_wer_tails_are_ranked_independently_with_page_denominators():
    long_reference = "a" * 100 + " " + " ".join(["b"] * 99)
    long_recognized = "x" * 100 + " " + " ".join(["b"] * 99)
    short_reference = "a " + "b" * 200
    short_recognized = "x " + "b" * 200

    result = evaluate_page_diagnostics([
        {"language": "en", "reference": long_reference, "recognized": long_recognized},
        {"language": "en", "reference": short_reference, "recognized": short_recognized},
    ])

    cer_page = result["worst_pages_by_cer"][0]
    wer_page = result["worst_pages_by_wer"][0]
    assert cer_page["page_index"] == 1
    assert wer_page["page_index"] == 2
    assert cer_page["reference_characters"] == len(long_reference)
    assert cer_page["reference_words"] == 100
    assert wer_page["reference_characters"] == len(short_reference)
    assert wer_page["reference_words"] == 2


def test_page_and_corpus_work_are_bounded():
    with pytest.raises(ValueError, match="limited to 3000"):
        evaluate_page_diagnostics([
            {"language": "en", "reference": "x" * 3001, "recognized": "x"}
        ])
    samples = [
        {"language": "en", "reference": "x" * 1000, "recognized": "x" * 1000}
        for _ in range(11)
    ]
    with pytest.raises(ValueError, match="20000"):
        evaluate_page_diagnostics(samples)
    with pytest.raises(ValueError, match="100 pages"):
        evaluate_page_diagnostics([
            {"language": "en", "reference": "x", "recognized": "x"}
            for _ in range(101)
        ])


def test_punctuation_only_reference_is_a_word_under_production_whitespace_split():
    result = evaluate_page_diagnostics([
        {"language": "en", "reference": "!!!", "recognized": "???"},
    ])
    assert result["overall"]["reference_words"] == 1
    assert result["overall"]["word_errors"] == 1
    assert result["overall"]["micro_wer"] == 1
    assert result["overall"]["macro_page_wer"] == 1
    assert result["overall"]["worst_page_wer"] == 1


@pytest.mark.parametrize("language", ["", "en us", "en\\nuk", "x" * 36, "en/uk"])
def test_language_tag_must_be_bounded_and_non_injectable(language):
    with pytest.raises(ValueError, match="valid language tag"):
        evaluate_page_diagnostics([
            {"language": language, "reference": "hello", "recognized": "hello"},
        ])


def test_normalization_collapses_whitespace_and_applies_unicode_nfkc():
    result = evaluate_page_diagnostics([
        {
            "language": "en",
            "reference": "Ａlpha\\t\\nBeta",
            "recognized": "alpha beta",
        },
    ])
    assert result["overall"]["micro_cer"] == 0
    assert result["overall"]["micro_wer"] == 0
