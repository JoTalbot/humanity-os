"""Deterministic synthetic evaluation of lexical retrieval and BM25 ranking.

Research probe only. It does not implement or recommend a production retriever.
"""
from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass

TOKEN = re.compile(r"[\\w-]{2,}", re.UNICODE)
K = 5


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    created_rank: int
    grade: int


def terms(text: str) -> list[str]:
    return TOKEN.findall(text.casefold())[:12]


def corpus() -> tuple[list[Chunk], list[tuple[str, str]]]:
    topics = {
        "wal": ("sqlite wal checkpoint reader snapshot busy writer", [
            ("wal checkpoint progress pinned reader snapshot", 3),
            ("sqlite wal reader prevents checkpoint truncation", 3),
            ("writer lock wait and checkpoint frames sqlite", 2),
            ("wal file size checkpoint status reader", 2),
        ]),
        "ocr": ("ocr pdfium tesseract scanned page pixel timeout", [
            ("pdfium tesseract ocr scanned page render pixels", 3),
            ("ocr timeout per page tesseract language data", 3),
            ("scanned pdf image resolution megapixel bounds", 2),
            ("ocr confidence page provenance metadata", 2),
        ]),
        "gateway": ("model gateway provider timeout cancellation", [
            ("provider generation timeout cancellation cooperative", 3),
            ("model gateway provider deadline token budget", 3),
            ("asyncio cancellation provider adapter cleanup", 2),
            ("request timeout generation concurrency", 2),
        ]),
        "provenance": ("source citation provenance hash offsets chunk", [
            ("citation source chunk hash exact offsets", 3),
            ("document provenance source locator integrity", 3),
            ("verify source excerpt hash and chunk id", 2),
            ("citation manifest digest source metadata", 2),
        ]),
        "memory": ("explicit memory approval proposal audit lifecycle", [
            ("memory proposal requires owner approval", 3),
            ("explicit memory lifecycle approve reject archive", 3),
            ("audit event durable memory decision", 2),
            ("pending memory proposal never auto promotes", 2),
        ]),
        "search": ("document lexical search ranking relevance query", [
            ("lexical retrieval ranks relevant document chunks", 3),
            ("document search query matching ranking", 3),
            ("search recall precision reciprocal rank", 2),
            ("retrieval relevance evaluation metrics", 2),
        ]),
    }
    chunks: list[Chunk] = []
    queries: list[tuple[str, str]] = []
    serial = 0
    for topic, (query, relevant) in topics.items():
        queries.append((topic, query))
        # Recent distractors precede older relevant chunks, exposing recency bias.
        for i in range(12):
            serial += 1
            text = (
                f"general project note {topic} update "
                + ("sqlite reader status " if i % 3 == 0 else "")
                + ("provider request status " if i % 3 == 1 else "")
                + ("document source notes " if i % 3 == 2 else "")
            )
            chunks.append(Chunk(f"{topic}-d{i}", text, serial, 0))
        for i, (text, grade) in enumerate(relevant):
            serial += 1
            chunks.append(Chunk(f"{topic}-{i}", text, serial, grade))
    return chunks, queries


def current_all_terms_recent(chunks: list[Chunk], query: str) -> list[str]:
    query_terms = terms(query)
    matches = [c for c in chunks if all(t in c.text.casefold() for t in query_terms)]
    matches.sort(key=lambda c: c.created_rank, reverse=True)
    return [c.chunk_id for c in matches[:K]]


def bm25_rank(chunks: list[Chunk], query: str) -> list[str]:
    query_terms = list(dict.fromkeys(terms(query)))
    tokenized = {c.chunk_id: TOKEN.findall(c.text.casefold()) for c in chunks}
    document_terms = {key: set(value) for key, value in tokenized.items()}
    average_length = sum(map(len, tokenized.values())) / max(1, len(chunks))
    document_frequency = Counter(
        term for term in query_terms
        for present_terms in document_terms.values() if term in present_terms
    )
    count = len(chunks)
    scored = []
    for chunk in chunks:
        tokens = tokenized[chunk.chunk_id]
        frequencies = Counter(tokens)
        score = 0.0
        for term in query_terms:
            frequency = frequencies[term]
            if not frequency:
                continue
            idf = math.log(
                1 + (count - document_frequency[term] + 0.5)
                / (document_frequency[term] + 0.5)
            )
            denominator = frequency + 1.2 * (
                0.25 + 0.75 * len(tokens) / max(average_length, 1)
            )
            score += idf * (frequency * 2.2) / denominator
        if score:
            scored.append((score, chunk.created_rank, chunk.chunk_id))
    scored.sort(key=lambda row: (-row[0], -row[1], row[2]))
    return [row[2] for row in scored[:K]]


def dcg(grades: list[int]) -> float:
    return sum((2**grade - 1) / math.log2(rank + 2) for rank, grade in enumerate(grades))


def metrics(ranked: list[str], relevant: dict[str, int]) -> tuple[float, float, float]:
    found = [relevant.get(item, 0) for item in ranked[:K]]
    recall = sum(grade > 0 for grade in found) / max(1, len(relevant))
    reciprocal_rank = next(
        (1 / (index + 1) for index, grade in enumerate(found) if grade > 0), 0.0
    )
    ideal = sorted(relevant.values(), reverse=True)[:K]
    ndcg = dcg(found) / dcg(ideal) if dcg(ideal) else 0.0
    return recall, reciprocal_rank, ndcg


def main() -> None:
    chunks, queries = corpus()
    totals = {"current_all_terms_recent": [], "bm25": []}
    for topic, query in queries:
        relevant = {
            chunk.chunk_id: chunk.grade for chunk in chunks
            if chunk.chunk_id.startswith(topic + "-") and chunk.grade > 0
        }
        rankings = {
            "current_all_terms_recent": current_all_terms_recent(chunks, query),
            "bm25": bm25_rank(chunks, query),
        }
        for name, ranked in rankings.items():
            values = metrics(ranked, relevant)
            totals[name].append(values)
            print(
                f"{topic:10s} {name:25s} R@{K}={values[0]:.3f} "
                f"MRR@{K}={values[1]:.3f} nDCG@{K}={values[2]:.3f} "
                f"hits={','.join(ranked) or '-'}"
            )
    print("MACRO")
    for name, rows in totals.items():
        means = [statistics.mean(row[index] for row in rows) for index in range(3)]
        print(
            f"{name:25s} recall@{K}={means[0]:.3f} "
            f"mrr@{K}={means[1]:.3f} ndcg@{K}={means[2]:.3f}"
        )
    print(
        f"FIXTURE chunks={len(chunks)} queries={len(queries)}; "
        "synthetic only; no production relevance claim"
    )


if __name__ == "__main__":
    main()
