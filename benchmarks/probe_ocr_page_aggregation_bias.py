"""Research-only probe: page-weighted versus character-weighted OCR error."""

from __future__ import annotations

import json
import random
import statistics
from collections.abc import Sequence

SEED = 20261224
BOOTSTRAP_REPLICATES = 5_000


def edit_distance(reference: str, recognized: str) -> int:
    """Levenshtein distance using O(min(n, m)) memory."""
    if len(reference) < len(recognized):
        reference, recognized = recognized, reference
    previous = list(range(len(recognized) + 1))
    for row, expected in enumerate(reference, 1):
        current = [row]
        for column, actual in enumerate(recognized, 1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[column] + 1,
                    previous[column - 1] + (expected != actual),
                )
            )
        previous = current
    return previous[-1]


def make_fixture(clean_pages: int, clean_chars: int, bad_pages: int, bad_chars: int) -> list[tuple[str, str]]:
    """Create clean long pages plus fully misrecognized short pages."""
    return [
        *[("a" * clean_chars, "a" * clean_chars) for _ in range(clean_pages)],
        *[("a" * bad_chars, "b" * bad_chars) for _ in range(bad_pages)],
    ]


def bootstrap_macro_ci(page_cers: Sequence[float]) -> tuple[float, float]:
    rng = random.Random(SEED)
    estimates = sorted(
        statistics.mean(rng.choices(page_cers, k=len(page_cers)))
        for _ in range(BOOTSTRAP_REPLICATES)
    )
    low = estimates[int(0.025 * BOOTSTRAP_REPLICATES)]
    high = estimates[int(0.975 * BOOTSTRAP_REPLICATES)]
    return round(low, 6), round(high, 6)


def evaluate(pages: Sequence[tuple[str, str]]) -> dict:
    page_errors = [edit_distance(reference, recognized) for reference, recognized in pages]
    page_cers = [
        errors / max(len(reference), 1)
        for (reference, _), errors in zip(pages, page_errors, strict=True)
    ]
    total_errors = sum(page_errors)
    total_reference_chars = sum(len(reference) for reference, _ in pages)
    return {
        "page_count": len(pages),
        "micro_cer": round(total_errors / max(total_reference_chars, 1), 6),
        "macro_page_cer": round(statistics.mean(page_cers), 6),
        "pages_cer_at_least_50_percent": sum(cer >= 0.5 for cer in page_cers),
        "page_failure_fraction_at_50_percent": round(
            sum(cer >= 0.5 for cer in page_cers) / len(page_cers), 6
        ),
        "macro_page_cer_bootstrap_95_percentile_ci": list(bootstrap_macro_ci(page_cers)),
        "min_page_cer": round(min(page_cers), 6),
        "max_page_cer": round(max(page_cers), 6),
    }


def main() -> None:
    scenarios = {
        "many_long_clean_few_short_failed": (90, 1_000, 10, 10),
        "one_very_long_clean_many_short_failed": (1, 3_000, 9, 10),
        "mostly_long_clean_five_short_failed": (95, 1_000, 5, 200),
    }
    print(json.dumps({
        "seed": SEED,
        "bootstrap_replicates": BOOTSTRAP_REPLICATES,
        "scenarios": {
            name: evaluate(make_fixture(*dimensions))
            for name, dimensions in scenarios.items()
        },
        "limitations": [
            "Synthetic deterministic fixtures, not OCR engine output.",
            "The bootstrap resamples pages and assumes pages are independent sampling units.",
            "No language, scanner, document-family, or within-document clustering is modeled.",
            "Macro CER and page failure rate are supplementary diagnostics, not replacements for conventional corpus micro CER.",
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
