"""Synthetic probe for document concentration in bounded answer-context packing.

This benchmark does not call HUMANITY OS or SQLite. It models the ordered candidate
list consumed by AnswerContextBuilder and compares its greedy policy with a
round-robin-by-document alternative while preserving within-document order.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict


def make_candidates(
    documents: int,
    chunks_per_document: int,
    excerpt_chars: int,
) -> list[dict[str, object]]:
    candidates: list[dict[str, object]] = []
    for doc_index in range(documents):
        for chunk_index in range(chunks_per_document):
            candidates.append({
                "document_id": f"doc-{doc_index:02d}",
                "chunk_id": f"doc-{doc_index:02d}-chunk-{chunk_index:02d}",
                "excerpt": "x" * excerpt_chars,
                # Two early passages per document are relevant in this fixture.
                "relevant": chunk_index < 2,
            })
    return candidates


def round_robin(candidates: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    order: list[str] = []
    for item in candidates:
        doc_id = str(item["document_id"])
        if doc_id not in grouped:
            order.append(doc_id)
        grouped[doc_id].append(item)
    result: list[dict[str, object]] = []
    depth = 0
    while True:
        added = False
        for doc_id in order:
            if depth < len(grouped[doc_id]):
                result.append(grouped[doc_id][depth])
                added = True
        if not added:
            return result
        depth += 1


def pack(
    candidates: list[dict[str, object]],
    *,
    max_chunks: int,
    per_document_limit: int,
    max_context_chars: int,
) -> tuple[list[dict[str, object]], Counter[str]]:
    selected: list[dict[str, object]] = []
    omitted: Counter[str] = Counter()
    per_document: Counter[str] = Counter()
    used_chars = 0
    for item in candidates:
        doc_id = str(item["document_id"])
        excerpt_chars = len(str(item["excerpt"]))
        if len(selected) >= max_chunks:
            reason = "max_chunks"
        elif per_document[doc_id] >= per_document_limit:
            reason = "per_document_limit"
        elif used_chars + excerpt_chars > max_context_chars:
            reason = "context_budget"
        else:
            selected.append(item)
            per_document[doc_id] += 1
            used_chars += excerpt_chars
            continue
        omitted[reason] += 1
    return selected, omitted


def metrics(
    selected: list[dict[str, object]], total_relevant: int
) -> dict[str, object]:
    relevant = [item for item in selected if bool(item["relevant"])]
    return {
        "selected_chunks": len(selected),
        "selected_documents": len({str(item["document_id"]) for item in selected}),
        "relevant_chunks": len(relevant),
        "relevant_documents": len({str(item["document_id"]) for item in relevant}),
        "recall_at_k": (
            round(len(relevant) / total_relevant, 4) if total_relevant else 0.0
        ),
        "selected_document_ids": list(dict.fromkeys(
            str(item["document_id"]) for item in selected
        )),
        "omitted_reasons": {},
    }


def run(args: argparse.Namespace) -> dict[str, object]:
    candidates = make_candidates(
        args.documents, args.chunks_per_document, args.excerpt_chars
    )
    total_relevant = sum(bool(item["relevant"]) for item in candidates)
    policies = {
        "current_greedy": candidates,
        "round_robin_document_diversity": round_robin(candidates),
    }
    results: dict[str, object] = {}
    for name, ordered in policies.items():
        selected, omitted = pack(
            ordered,
            max_chunks=args.max_chunks,
            per_document_limit=args.per_document_limit,
            max_context_chars=args.max_context_chars,
        )
        result = metrics(selected, total_relevant)
        result["omitted_reasons"] = dict(sorted(omitted.items()))
        results[name] = result
    return {
        "fixture": {
            "documents": args.documents,
            "chunks_per_document": args.chunks_per_document,
            "candidate_count": len(candidates),
            "relevant_candidates": total_relevant,
            "relevant_chunks_per_document": 2,
            "excerpt_chars": args.excerpt_chars,
            "max_chunks": args.max_chunks,
            "per_document_limit": args.per_document_limit,
            "max_context_chars": args.max_context_chars,
        },
        "results": results,
        "interpretation": (
            "Synthetic candidate-order sensitivity only; not production relevance, "
            "retrieval quality, latency, ACL equivalence, or answer correctness."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=10)
    parser.add_argument("--chunks-per-document", type=int, default=5)
    parser.add_argument("--excerpt-chars", type=int, default=80)
    parser.add_argument("--max-chunks", type=int, default=8)
    parser.add_argument("--per-document-limit", type=int, default=3)
    parser.add_argument("--max-context-chars", type=int, default=640)
    args = parser.parse_args()
    if min(
        args.documents, args.chunks_per_document, args.excerpt_chars,
        args.max_chunks, args.per_document_limit, args.max_context_chars,
    ) < 1:
        parser.error("all numeric arguments must be positive")
    print(json.dumps(run(args), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
