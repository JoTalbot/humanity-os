import json

import pytest

from humanity_os.ocr_evaluation import evaluate_manifest, evaluate_samples, normalize_ocr_text


def test_ocr_metrics_are_normalized_and_grouped_by_language():
    result = evaluate_samples([
        {"language": "en", "reference": "Hello   world", "recognized": "hello world"},
        {"language": "en", "reference": "cat", "recognized": "cut"},
        {"language": "uk", "reference": "Привіт світ", "recognized": "Привіт світ"},
    ])

    assert result["sample_count"] == 3
    assert result["overall"]["cer"] > 0
    assert result["languages"]["en"]["sample_count"] == 2
    assert result["languages"]["uk"]["cer"] == 0
    assert normalize_ocr_text("  ЇЖАК\nТЕСТ  ") == "їжак тест"


def test_ocr_evaluation_requires_reference_and_bounds_page_size():
    with pytest.raises(ValueError, match="cannot be empty"):
        evaluate_samples([{"language": "en", "reference": " ", "recognized": ""}])
    with pytest.raises(ValueError, match="limited to"):
        evaluate_samples([{
            "language": "en",
            "reference": "x" * 3001,
            "recognized": "x",
        }])


def test_ocr_evaluation_bounds_total_work():
    with pytest.raises(ValueError, match="total normalized characters"):
        evaluate_samples([
            {"language": "en", "reference": "a" * 3000, "recognized": "a" * 3000},
            {"language": "en", "reference": "b" * 3000, "recognized": "b" * 3000},
            {"language": "en", "reference": "c" * 3000, "recognized": "c" * 3000},
            {"language": "en", "reference": "d" * 3000, "recognized": "d" * 3000},
        ])


def test_ocr_manifest_rejects_paths_outside_its_directory(tmp_path):
    outside = tmp_path.parent / "outside-reference.txt"
    outside.write_text("private reference", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "samples": [{
            "language": "en",
            "reference_file": "../outside-reference.txt",
            "recognized_file": "recognized.txt",
        }]
    }), encoding="utf-8")
    (tmp_path / "recognized.txt").write_text("private recognized", encoding="utf-8")

    with pytest.raises(ValueError, match="inside the manifest directory"):
        evaluate_manifest(manifest)


def test_ocr_manifest_calculates_page_level_metrics(tmp_path):
    (tmp_path / "reference").mkdir()
    (tmp_path / "recognized").mkdir()
    (tmp_path / "reference" / "page-1.txt").write_text("hello world", encoding="utf-8")
    (tmp_path / "recognized" / "page-1.txt").write_text("hello word", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "samples": [{
            "language": "en",
            "reference_file": "reference/page-1.txt",
            "recognized_file": "recognized/page-1.txt",
        }]
    }), encoding="utf-8")

    result = evaluate_manifest(manifest)
    assert result["sample_count"] == 1
    assert result["overall"]["word_errors"] == 1
    assert result["overall"]["reference_words"] == 2
