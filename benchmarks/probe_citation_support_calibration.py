"""Synthetic diagnostic for citation-support labels; not a semantic verifier."""
from __future__ import annotations

import json
import re

TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
STOP = {"a", "an", "and", "are", "as", "at", "by", "for", "from", "in", "is", "it",
        "of", "on", "or", "the", "to", "was", "were", "with"}


CASES = [
    ("s01", "The backup is encrypted with AES-256-GCM.",
     "Encrypted backups use AES-256-GCM.", "supported"),
    ("s02", "The service requires explicit consent before provider processing.",
     "Provider processing requires explicit consent for each request.", "supported"),
    ("s03", "A deleted source invalidates an answer generated from it.",
     "If a source is deleted during generation, the answer is discarded.", "supported"),
    ("s04", "The workspace is private to its owner.",
     "Only the workspace owner can access private workspace records.", "supported"),
    ("s05", "The model gateway has a 20,000-character prompt limit.",
     "The gateway rejects prompts longer than 20,000 characters.", "supported"),
    ("c01", "The backup is encrypted with AES-256-GCM.",
     "The backup is not encrypted and is stored as plaintext.", "contradicted"),
    ("c02", "Provider processing requires explicit consent.",
     "Provider processing occurs without requiring user consent.", "contradicted"),
    ("c03", "The answer is discarded when a cited source changes.",
     "The answer is retained even if a cited source changes during generation.", "contradicted"),
    ("c04", "Only the owner can access this workspace.",
     "All authenticated collaborators can access this workspace.", "contradicted"),
    ("c05", "The gateway prompt limit is 20,000 characters.",
     "The gateway prompt limit is 200,000 characters.", "contradicted"),
    ("i01", "The backup is encrypted with AES-256-GCM.",
     "Backups are created every night at 02:00 UTC.", "insufficient"),
    ("i02", "Provider processing requires explicit consent.",
     "The provider supports JSON mode and streaming responses.", "insufficient"),
    ("i03", "The answer is discarded when a cited source changes.",
     "The user can export notes as Markdown.", "insufficient"),
    ("i04", "Only the owner can access this workspace.",
     "The application supports keyboard navigation.", "insufficient"),
    ("i05", "The gateway prompt limit is 20,000 characters.",
     "The service uses SQLite for local persistence.", "insufficient"),
    # Adversarial lexical overlap: shared terms but a changed actor, negation,
    # scope, or number. These expose why token overlap is not entailment.
    ("a01", "Only the owner can access private workspace records.",
     "The owner cannot access private workspace records.", "contradicted"),
    ("a02", "Provider processing requires explicit consent for every request.",
     "Explicit consent is recorded, but provider processing is enabled by default.", "contradicted"),
    ("a03", "The prompt limit is 20,000 characters.",
     "The prompt limit is 20,000 tokens.", "insufficient"),
]


def tokens(text: str) -> set[str]:
    return {token.casefold() for token in TOKEN_RE.findall(text)} - STOP


def lexical_candidate(claim: str, evidence: str, threshold: float = 0.35) -> str:
    """A deliberately weak overlap baseline; it cannot predict contradiction."""
    claim_terms = tokens(claim)
    evidence_terms = tokens(evidence)
    if not claim_terms:
        return "insufficient"
    overlap = len(claim_terms & evidence_terms) / len(claim_terms)
    return "candidate_support" if overlap >= threshold else "insufficient"


def main() -> None:
    rows = []
    for case_id, claim, evidence, expected in CASES:
        predicted = lexical_candidate(claim, evidence)
        # Candidate support is intentionally not mapped to semantic support.
        # The only safe operational output from this baseline is "review".
        operational = "needs_review" if predicted == "candidate_support" else "abstain"
        rows.append({
            "id": case_id,
            "expected": expected,
            "lexical_baseline": predicted,
            "operational_disposition": operational,
        })
    contradiction_cases = [row for row in rows if row["expected"] == "contradicted"]
    contradiction_detection_count = sum(
        row["lexical_baseline"] == "contradicted" for row in contradiction_cases
    )
    print(json.dumps({
        "case_count": len(CASES),
        "expected_label_counts": {
            label: sum(row["expected"] == label for row in rows)
            for label in ("supported", "contradicted", "insufficient")
        },
        "lexical_candidate_count": sum(
            row["lexical_baseline"] == "candidate_support" for row in rows
        ),
        "candidate_support_false_positive_count": sum(
            row["lexical_baseline"] == "candidate_support"
            and row["expected"] != "supported" for row in rows
        ),
        "contradiction_case_count": len(contradiction_cases),
        "contradiction_detection_count": contradiction_detection_count,
        "operational_policy": "never auto-verify; route lexical candidates to review",
        "cases": rows,
        "limitations": [
            "Hand-authored synthetic English pairs only.",
            "Token overlap is not entailment and cannot establish truth.",
            "No model, provider, private data, or production corpus is used.",
            "No calibration, human inter-annotator agreement, or domain coverage is measured.",
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
