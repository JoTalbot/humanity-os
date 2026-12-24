"""Probe lexical matching boundaries in DocumentStore.search.

This is a deterministic standard-library semantic probe. It mirrors the
production query tokenizer and substring predicate; it does not connect to
SQLite, DocumentStore, an API route, or a representative document corpus.
"""
from __future__ import annotations

import json
import re


def production_terms(query: str) -> list[str]:
    """Mirror documents.py: Unicode casefold, regex, and first-12 cap."""
    return re.findall(r"[\w-]{2,}", query.casefold())[:12]


def production_match(query: str, excerpt: str) -> bool:
    terms = production_terms(query)
    if not terms:
        raise ValueError("Search query must contain at least one word")
    normalized = excerpt.casefold()
    return all(term in normalized for term in terms)


def whole_token_all_terms_match(query: str, excerpt: str) -> bool:
    """Comparison only: require every uncapped query token as an excerpt token."""
    terms = re.findall(r"[\w-]{2,}", query.casefold())
    if not terms:
        raise ValueError("Search query must contain at least one word")
    excerpt_tokens = set(re.findall(r"[\w-]{2,}", excerpt.casefold()))
    return all(term in excerpt_tokens for term in terms)


def run_case(name: str, query: str, excerpt: str) -> dict:
    terms = production_terms(query)
    try:
        production = production_match(query, excerpt)
        error = None
    except ValueError as exc:
        production = None
        error = str(exc)
    try:
        comparison = whole_token_all_terms_match(query, excerpt)
    except ValueError:
        comparison = None
    return {
        "case": name,
        "query_terms_used": terms,
        "query_terms_uncapped_count": len(re.findall(r"[\w-]{2,}", query.casefold())),
        "production_substring_match": production,
        "whole_token_all_terms_comparison": comparison,
        "error": error,
    }


def main() -> None:
    fixtures = [
        ("substring_collision", "art", "This is a partial result."),
        (
            "thirteenth_term_absent",
            "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu",
            "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu",
        ),
        ("punctuation_only_short_token", "C++", "C++ systems programming"),
        ("unicode_casefold", "CAFÉ", "A café is nearby."),
        ("hyphenated_phrase", "state-of-the-art", "A state-of-the-art design."),
        ("duplicate_query_term", "alpha alpha", "alpha appears once."),
    ]
    report = {
        "method": "production-shaped tokenizer and substring predicate vs whole-token comparison",
        "fixtures": [run_case(*fixture) for fixture in fixtures],
        "interpretation": [
            "Substring matching can accept a term embedded inside a longer token.",
            "Terms after the first twelve do not affect production-shaped matching.",
            "Queries that produce no tokens raise ValueError.",
            "Unicode casefold and hyphenated tokens are preserved by the current regex shape.",
            "Repeated terms do not add a distinct constraint to the all() predicate.",
        ],
        "limitations": [
            "Synthetic semantic fixtures only; no corpus precision/recall or user-query distribution.",
            "No SQLite scan cost, HTTP latency, ranking, ACL, or end-to-end answer-context measurement.",
            "Whole-token behavior is a comparison baseline, not an asserted product requirement.",
            "No production search behavior or API contract is changed.",
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
