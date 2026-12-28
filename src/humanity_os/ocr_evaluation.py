"""Offline OCR quality evaluation against manually transcribed page text."""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

MAX_SAMPLES = 100
MAX_SAMPLE_CHARS = 3_000
MAX_TOTAL_CHARS = 20_000
MAX_TEXT_FILE_BYTES = 100_000


def normalize_ocr_text(value: str) -> str:
    """Normalize Unicode, case, and whitespace without dropping language characters."""
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"\s+", " ", normalized).strip()


def edit_distance(reference: Sequence[str], recognized: Sequence[str]) -> int:
    """Compute Levenshtein distance with memory proportional to the shorter input."""
    if len(reference) < len(recognized):
        reference, recognized = recognized, reference
    previous = list(range(len(recognized) + 1))
    for row_index, expected in enumerate(reference, 1):
        current = [row_index]
        for column_index, actual in enumerate(recognized, 1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[column_index] + 1,
                    previous[column_index - 1] + (expected != actual),
                )
            )
        previous = current
    return previous[-1]


def _metrics(samples: list[tuple[str, str]]) -> dict[str, int | float]:
    character_errors = 0
    character_count = 0
    word_errors = 0
    word_count = 0
    for reference, recognized in samples:
        reference_chars = tuple(reference)
        recognized_chars = tuple(recognized)
        reference_words = tuple(reference.split())
        recognized_words = tuple(recognized.split())
        character_errors += edit_distance(reference_chars, recognized_chars)
        character_count += len(reference_chars)
        word_errors += edit_distance(reference_words, recognized_words)
        word_count += len(reference_words)
    return {
        "character_errors": character_errors,
        "reference_characters": character_count,
        "cer": round(character_errors / max(character_count, 1), 6),
        "word_errors": word_errors,
        "reference_words": word_count,
        "wer": round(word_errors / max(word_count, 1), 6),
    }


def evaluate_samples(samples: Iterable[Mapping[str, str]]) -> dict:
    """Return corpus and per-language CER/WER without echoing private source text."""
    grouped: dict[str, list[tuple[str, str]]] = defaultdict(list)
    count = 0
    total_chars = 0
    for sample in samples:
        count += 1
        if count > MAX_SAMPLES:
            raise ValueError(f"OCR evaluation is limited to {MAX_SAMPLES} page samples")
        if not isinstance(sample, Mapping):
            raise TypeError("Each OCR sample must be a mapping")
        language = str(sample.get("language", "")).strip().lower()
        reference = normalize_ocr_text(str(sample.get("reference", "")))
        recognized = normalize_ocr_text(str(sample.get("recognized", "")))
        if not language or len(language) > 35:
            raise ValueError("Every OCR sample must declare a valid language tag")
        if not reference:
            raise ValueError("OCR reference text cannot be empty")
        if len(reference) > MAX_SAMPLE_CHARS or len(recognized) > MAX_SAMPLE_CHARS:
            raise ValueError(f"Each OCR page is limited to {MAX_SAMPLE_CHARS} normalized characters")
        total_chars += len(reference) + len(recognized)
        if total_chars > MAX_TOTAL_CHARS:
            raise ValueError(f"OCR evaluation is limited to {MAX_TOTAL_CHARS} total normalized characters")
        grouped[language].append((reference, recognized))
    if not count:
        raise ValueError("OCR evaluation manifest must contain at least one sample")
    all_samples = [pair for language_samples in grouped.values() for pair in language_samples]
    return {
        "sample_count": count,
        "overall": _metrics(all_samples),
        "languages": {
            language: {"sample_count": len(language_samples), **_metrics(language_samples)}
            for language, language_samples in sorted(grouped.items())
        },
    }


def evaluate_manifest(manifest_path: str | Path) -> dict:
    """Load a JSON manifest whose text files must remain inside its directory."""
    manifest = Path(manifest_path).expanduser().resolve()
    root = manifest.parent
    try:
        document = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("OCR evaluation manifest could not be read as UTF-8 JSON") from exc
    entries = document.get("samples") if isinstance(document, dict) else None
    if not isinstance(entries, list) or len(entries) > MAX_SAMPLES:
        raise ValueError(f"Manifest must contain a samples array with at most {MAX_SAMPLES} entries")
    samples = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise TypeError("Each OCR manifest sample must be an object")
        resolved = []
        for key in ("reference_file", "recognized_file"):
            relative = entry.get(key)
            if not isinstance(relative, str) or not relative:
                raise ValueError(f"Each sample must declare {key}")
            path = (root / relative).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError(f"OCR sample file must exist inside the manifest directory: {key}")
            if path.stat().st_size > MAX_TEXT_FILE_BYTES:
                raise ValueError(f"OCR sample file exceeds {MAX_TEXT_FILE_BYTES} bytes: {key}")
            try:
                resolved.append(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError) as exc:
                raise ValueError(f"OCR sample file must be readable UTF-8 text: {key}") from exc
        samples.append({
            "language": entry.get("language", ""),
            "reference": resolved[0],
            "recognized": resolved[1],
        })
    return evaluate_samples(samples)


def main() -> None:
    parser = argparse.ArgumentParser(prog="humanity-os-ocr-eval")
    parser.add_argument("manifest", help="JSON manifest containing page-level reference/recognized text files")
    args = parser.parse_args()
    try:
        result = evaluate_manifest(args.manifest)
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
