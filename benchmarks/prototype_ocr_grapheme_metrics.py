"""Research-only comparison of code-point and grapheme-cluster OCR error rates.

The segmenter is a bounded, dependency-free approximation of Unicode extended
grapheme boundaries. It covers combining marks, variation selectors, emoji
modifiers, ZWJ sequences, regional-indicator pairs, CRLF, and Hangul syllable
composition. It is not a complete UAX #29 implementation; do not use it as a
production metric or standards-conformance implementation.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence

MAX_SAMPLES = 100
MAX_PAGE_CHARS = 3_000
MAX_TOTAL_CHARS = 20_000


def _normalize(value: str) -> str:
    return re.sub(r"\\s+", " ", unicodedata.normalize("NFKC", value).casefold()).strip()


def _is_variation_selector(char: str) -> bool:
    point = ord(char)
    return 0xFE00 <= point <= 0xFE0F or 0xE0100 <= point <= 0xE01EF


def _is_emoji_modifier(char: str) -> bool:
    return 0x1F3FB <= ord(char) <= 0x1F3FF


def _is_regional_indicator(char: str) -> bool:
    return 0x1F1E6 <= ord(char) <= 0x1F1FF


def _hangul_class(char: str) -> str | None:
    point = ord(char)
    if 0x1100 <= point <= 0x115F or 0xA960 <= point <= 0xA97C:
        return "L"
    if 0x1160 <= point <= 0x11A7 or 0xD7B0 <= point <= 0xD7C6:
        return "V"
    if 0x11A8 <= point <= 0x11FF or 0xD7CB <= point <= 0xD7FB:
        return "T"
    if 0xAC00 <= point <= 0xD7A3:
        return "LV" if (point - 0xAC00) % 28 == 0 else "LVT"
    return None


def grapheme_clusters(value: str) -> tuple[str, ...]:
    """Split common extended-grapheme sequences; see module caveat re UAX #29."""
    clusters: list[str] = []
    for char in value:
        if not clusters:
            clusters.append(char)
            continue

        previous = clusters[-1][-1]
        previous_hangul = _hangul_class(previous)
        current_hangul = _hangul_class(char)
        join_hangul = (
            previous_hangul == "L" and current_hangul in {"L", "V", "LV", "LVT"}
            or previous_hangul in {"LV", "V"} and current_hangul in {"V", "T"}
            or previous_hangul in {"LVT", "T"} and current_hangul == "T"
        )
        trailing_ri = sum(_is_regional_indicator(item) for item in clusters[-1])
        join_regional_pair = (
            _is_regional_indicator(char)
            and trailing_ri % 2 == 1
            and all(_is_regional_indicator(item) for item in clusters[-1])
        )
        joins_previous = (
            previous == "\\r" and char == "\\n"
            or unicodedata.category(char).startswith("M")
            or _is_variation_selector(char)
            or _is_emoji_modifier(char)
            or char == "\\u200d"
            or previous == "\\u200d"
            or join_hangul
            or join_regional_pair
        )
        if joins_previous:
            clusters[-1] += char
        else:
            clusters.append(char)
    return tuple(clusters)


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


def compare_ocr_units(reference: str, recognized: str) -> dict[str, int | float]:
    """Compare normalized OCR strings using code points and grapheme clusters."""
    if not isinstance(reference, str) or not _normalize(reference):
        raise ValueError("reference must be non-empty text")
    if not isinstance(recognized, str):
        raise TypeError("recognized must be text")
    normalized_reference = _normalize(reference)
    normalized_recognized = _normalize(recognized)
    if (
        len(normalized_reference) > MAX_PAGE_CHARS
        or len(normalized_recognized) > MAX_PAGE_CHARS
    ):
        raise ValueError(f"Each OCR page is limited to {MAX_PAGE_CHARS} normalized characters")

    reference_graphemes = grapheme_clusters(normalized_reference)
    recognized_graphemes = grapheme_clusters(normalized_recognized)
    codepoint_errors = _distance(tuple(normalized_reference), tuple(normalized_recognized))
    grapheme_errors = _distance(reference_graphemes, recognized_graphemes)
    return {
        "codepoint_errors": codepoint_errors,
        "reference_codepoints": len(normalized_reference),
        "codepoint_cer": codepoint_errors / max(len(normalized_reference), 1),
        "grapheme_errors": grapheme_errors,
        "reference_graphemes": len(reference_graphemes),
        "grapheme_cer": grapheme_errors / max(len(reference_graphemes), 1),
    }


def evaluate_grapheme_diagnostics(
    samples: Iterable[Mapping[str, str]],
) -> dict[str, int | float]:
    """Return corpus micro CER under both units, without echoing source text."""
    codepoint_errors = grapheme_errors = 0
    codepoint_count = grapheme_count = total_chars = sample_count = 0
    for sample in samples:
        sample_count += 1
        if sample_count > MAX_SAMPLES:
            raise ValueError(f"OCR diagnostics are limited to {MAX_SAMPLES} pages")
        if not isinstance(sample, Mapping):
            raise TypeError("Each OCR sample must be a mapping")
        reference = sample.get("reference")
        recognized = sample.get("recognized")
        if not isinstance(reference, str) or not isinstance(recognized, str):
            raise TypeError("reference and recognized must be text")
        metrics = compare_ocr_units(reference, recognized)
        total_chars += metrics["reference_codepoints"] + len(_normalize(recognized))
        if total_chars > MAX_TOTAL_CHARS:
            raise ValueError(
                f"OCR diagnostics are limited to {MAX_TOTAL_CHARS} total normalized characters"
            )
        codepoint_errors += metrics["codepoint_errors"]
        grapheme_errors += metrics["grapheme_errors"]
        codepoint_count += metrics["reference_codepoints"]
        grapheme_count += metrics["reference_graphemes"]

    if not sample_count:
        raise ValueError("At least one OCR page is required")
    return {
        "page_count": sample_count,
        "codepoint_errors": codepoint_errors,
        "reference_codepoints": codepoint_count,
        "micro_codepoint_cer": codepoint_errors / max(codepoint_count, 1),
        "grapheme_errors": grapheme_errors,
        "reference_graphemes": grapheme_count,
        "micro_grapheme_cer": grapheme_errors / max(grapheme_count, 1),
    }
