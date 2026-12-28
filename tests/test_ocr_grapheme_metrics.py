import pytest

from benchmarks.prototype_ocr_grapheme_metrics import (
    compare_ocr_units,
    evaluate_grapheme_diagnostics,
    grapheme_clusters,
)


def test_emoji_zwj_substitution_has_different_codepoint_and_grapheme_cer():
    result = compare_ocr_units("👩‍💻", "👩‍🔬")
    assert result["reference_codepoints"] == 3
    assert result["reference_graphemes"] == 1
    assert result["codepoint_errors"] == 1
    assert result["codepoint_cer"] == pytest.approx(1 / 3)
    assert result["grapheme_errors"] == 1
    assert result["grapheme_cer"] == 1


def test_zwj_emoji_sequence_is_one_extended_cluster():
    assert grapheme_clusters("👩‍💻") == ("👩‍💻",)


def test_repeated_whitespace_is_normalized_before_comparison():
    result = compare_ocr_units("hello  world", "hello world")
    assert result["codepoint_errors"] == 0
    assert result["grapheme_errors"] == 0


def test_combining_diacritics_are_normalized_before_unit_comparison():
    result = compare_ocr_units("a\u0301", "á")
    assert result["codepoint_errors"] == 0
    assert result["grapheme_errors"] == 0
    assert result["reference_codepoints"] == 1
    assert result["reference_graphemes"] == 1


def test_regional_indicators_are_paired_as_flag_clusters():
    assert grapheme_clusters("🇺🇦🇺🇸") == ("🇺🇦", "🇺🇸")


def test_emoji_modifiers_and_variation_selectors_stay_with_base():
    assert grapheme_clusters("✊🏽✈️") == ("✊🏽", "✈️")


def test_hangul_jamo_sequence_forms_one_cluster():
    assert grapheme_clusters("한") == ("한",)


def test_crlf_and_combining_marks_do_not_split_clusters():
    assert grapheme_clusters("a\u0301\r\nb") == ("a\u0301", "\r\n", "b")


def test_corpus_metrics_report_both_denominators_without_source_text():
    result = evaluate_grapheme_diagnostics([
        {"reference": "👩‍💻", "recognized": "👩‍🔬"},
        {"reference": "hello", "recognized": "hello"},
    ])
    assert result["page_count"] == 2
    assert result["reference_codepoints"] == 8
    assert result["reference_graphemes"] == 6
    assert result["micro_codepoint_cer"] == pytest.approx(1 / 8)
    assert result["micro_grapheme_cer"] == pytest.approx(1 / 6)
    assert "👩‍💻" not in str(result)


def test_empty_and_malformed_inputs_fail_closed():
    with pytest.raises(ValueError, match="reference"):
        compare_ocr_units(" ", "")
    with pytest.raises(TypeError, match="recognized"):
        compare_ocr_units("hello", None)
    with pytest.raises(ValueError, match="At least one"):
        evaluate_grapheme_diagnostics([])


def test_page_and_corpus_work_are_bounded():
    with pytest.raises(ValueError, match="3000"):
        compare_ocr_units("x" * 3001, "x")
    with pytest.raises(ValueError, match="20000"):
        evaluate_grapheme_diagnostics([
            {"reference": "x" * 3000, "recognized": "x" * 3000},
            {"reference": "y" * 3000, "recognized": "y" * 3000},
            {"reference": "z" * 3000, "recognized": "z" * 3000},
            {"reference": "q" * 3000, "recognized": "q" * 3000},
        ])
    with pytest.raises(ValueError, match="100 pages"):
        evaluate_grapheme_diagnostics([
            {"reference": "x", "recognized": "x"} for _ in range(101)
        ])
