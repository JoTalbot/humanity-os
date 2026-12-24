r"""Research-only comparison of code-point CER and grapheme error rate.

Requires the optional third-party `regex` package for UAX #29-style \X
segmentation. This is not a production evaluator and changes no dependencies.
"""
from __future__ import annotations

import json
import re
import unicodedata

import regex

CASES = {
    "latin_precomposed_vs_decomposed": ("café", "cafe\u0301"),
    "ukrainian_combining_mark": ("і\u0308", "ї"),
    "emoji_skin_tone_modifier": ("👍🏽", "👍"),
    "emoji_zwj_sequence": ("👩‍💻", "👩💻"),
    "regional_indicator_flag": ("🇺🇦", "🇺"),
}


def normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"\s+", " ", normalized).strip()


def distance(reference: list[str], recognized: list[str]) -> int:
    previous = list(range(len(recognized) + 1))
    for row, expected in enumerate(reference, 1):
        current = [row]
        for column, actual in enumerate(recognized, 1):
            current.append(min(
                current[-1] + 1,
                previous[column] + 1,
                previous[column - 1] + (expected != actual),
            ))
        previous = current
    return previous[-1]


def measure(reference: str, recognized: str, *, graphemes: bool) -> dict:
    reference, recognized = normalize(reference), normalize(recognized)
    split = (lambda text: regex.findall(r"\X", text)) if graphemes else list
    expected, actual = split(reference), split(recognized)
    errors = distance(expected, actual)
    return {
        "reference_units": len(expected),
        "recognized_units": len(actual),
        "edit_distance": errors,
        "rate": round(errors / max(1, len(expected)), 6),
    }


def main() -> None:
    results = {}
    for name, (reference, recognized) in CASES.items():
        results[name] = {
            "code_point_cer": measure(reference, recognized, graphemes=False),
            "grapheme_error_rate": measure(reference, recognized, graphemes=True),
            "normalized_equal": normalize(reference) == normalize(recognized),
        }
    print(json.dumps({
        "cases": results,
        "note": (
            "Synthetic diagnostic only. Grapheme rate is not a replacement "
            "for standard OCR CER and the fixture is not a real OCR corpus."
        ),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
