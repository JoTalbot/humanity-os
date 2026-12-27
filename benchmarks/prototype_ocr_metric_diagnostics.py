"""Research prototype for page-balanced OCR quality diagnostics.

This intentionally does not replace humanity_os.ocr_evaluation; it demonstrates
how micro-averaged corpus metrics can hide page-level failures.
"""
from __future__ import annotations

import re
import statistics
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

MAX_SAMPLES = 100
MAX_PAGE_CHARS = 3_000
MAX_TOTAL_CHARS = 20_000


def _normalize(value: str) -> str:
    return re.sub(r"\\s+", " ", unicodedata.normalize("NFKC", value).casefold()).strip()


def _distance(left: Sequence[str], right: Sequence[str]) -> int:
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for row, expected in enumerate(left, 1):
        current = [row]
        for column, actual in enumerate(right, 1):
            current.append(min(
                current[-1] + 1,
                previous[column] + 1,
                previous[column - 1] + (expected != actual),
            ))
        previous = current
    return previous[-1]


def _page_metrics(reference: str, recognized: str) -> dict[str, int | float]:
    reference_chars = tuple(reference)
    recognized_chars = tuple(recognized)
    reference_words = tuple(reference.split())
    recognized_words = tuple(recognized.split())
    char_errors = _distance(reference_chars, recognized_chars)
    word_errors = _distance(reference_words, recognized_words)
    return {
        "character_errors": char_errors,
        "reference_characters": len(reference_chars),
        "cer": char_errors / max(len(reference_chars), 1),
        "word_errors": word_errors,
        "reference_words": len(reference_words),
        # Match the production evaluator's zero-denominator convention.
        "wer": word_errors / max(len(reference_words), 1),
    }


def _aggregate(pages: list[dict]) -> dict[str, int | float]:
    char_errors = sum(page["character_errors"] for page in pages)
    ref_chars = sum(page["reference_characters"] for page in pages)
    word_errors = sum(page["word_errors"] for page in pages)
    ref_words = sum(page["reference_words"] for page in pages)
    return {
        "page_count": len(pages),
        "character_errors": char_errors,
        "reference_characters": ref_chars,
        "micro_cer": char_errors / max(ref_chars, 1),
        "word_errors": word_errors,
        "reference_words": ref_words,
        "micro_wer": word_errors / max(ref_words, 1),
        "macro_page_cer": statistics.fmean(page["cer"] for page in pages),
        "macro_page_wer": statistics.fmean(page["wer"] for page in pages),
        "worst_page_cer": max(page["cer"] for page in pages),
        "worst_page_wer": max(page["wer"] for page in pages),
    }


def _worst_page_rows(pages: list[dict], *, metric: str, limit: int) -> list[dict]:
    other_metric = "wer" if metric == "cer" else "cer"
    ordered = sorted(
        pages,
        key=lambda page: (-page[metric], -page[other_metric], page["page_index"]),
    )
    return [
        {
            "page_index": page["page_index"],
            "language": page["language"],
            "cer": round(page["cer"], 6),
            "wer": round(page["wer"], 6),
            "reference_characters": page["reference_characters"],
            "reference_words": page["reference_words"],
        }
        for page in ordered[:limit]
    ]


def evaluate_page_diagnostics(
    samples: Iterable[Mapping[str, str]], *, worst_limit: int = 10
) -> dict:
    """Return micro/macro metrics and separate CER/WER tails without source text."""
    if type(worst_limit) is not int or not 1 <= worst_limit <= 100:
        raise ValueError("worst_limit must be an integer from 1 through 100")

    pages = []
    languages: dict[str, list[dict]] = defaultdict(list)
    total_chars = 0
    for index, sample in enumerate(samples, 1):
        if index > MAX_SAMPLES:
            raise ValueError(f"OCR diagnostics are limited to {MAX_SAMPLES} pages")
        if not isinstance(sample, Mapping):
            raise TypeError("Each OCR sample must be a mapping")
        language = sample.get("language")
        reference = sample.get("reference")
        recognized = sample.get("recognized")
        if (
            not isinstance(language, str)
            or not re.fullmatch(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*", language)
            or len(language) > 35
        ):
            raise ValueError("Each sample must declare a valid language tag")
        if not isinstance(reference, str) or not _normalize(reference):
            raise ValueError("Each OCR reference must be non-empty text")
        if not isinstance(recognized, str):
            raise TypeError("Each OCR recognition must be text")

        normalized_reference = _normalize(reference)
        normalized_recognized = _normalize(recognized)
        if (
            len(normalized_reference) > MAX_PAGE_CHARS
            or len(normalized_recognized) > MAX_PAGE_CHARS
        ):
            raise ValueError(
                f"Each OCR page is limited to {MAX_PAGE_CHARS} normalized characters"
            )
        total_chars += len(normalized_reference) + len(normalized_recognized)
        if total_chars > MAX_TOTAL_CHARS:
            raise ValueError(
                f"OCR diagnostics are limited to {MAX_TOTAL_CHARS} total normalized characters"
            )

        page = {
            "page_index": index,
            "language": language.lower(),
            **_page_metrics(normalized_reference, normalized_recognized),
        }
        pages.append(page)
        languages[page["language"]].append(page)

    if not pages:
        raise ValueError("At least one OCR page is required")

    return {
        "overall": _aggregate(pages),
        "languages": {
            language: _aggregate(group)
            for language, group in sorted(languages.items())
        },
        "worst_pages_by_cer": _worst_page_rows(
            pages, metric="cer", limit=worst_limit
        ),
        "worst_pages_by_wer": _worst_page_rows(
            pages, metric="wer", limit=worst_limit
        ),
    }
