"""Synthetic multilingual and keyword-stuffing robustness probe for lexical retrieval."""
from __future__ import annotations

import json
import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass

TOKEN_RE = re.compile(r"[\w-]{2,}", re.UNICODE)


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    relevance: int
    age: int
    family: str


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(text.casefold())


def build_corpus() -> tuple[list[Chunk], list[dict]]:
    topics = [
        ("backup", "encrypted backup passphrase recovery", "зашифрована резервна копія пароль відновлення"),
        ("access", "workspace access private authorship", "доступ до робочого простору приватне авторство"),
        ("search", "document search source citation", "пошук документів цитування джерела"),
        ("lease", "worker lease expiry fencing", "оренда виконавця завершення строку блокування"),
        ("gateway", "model gateway request token budget", "шлюз моделей бюджет запитів токенів"),
    ]
    chunks: list[Chunk] = []
    queries: list[dict] = []
    for topic_index, (name, english, ukrainian) in enumerate(topics):
        en_terms, uk_terms = english.split(), ukrainian.split()
        for i in range(6):
            if i % 2 == 0:
                text = " ".join(en_terms[: 1 + (i % 2)]) + f". Record {name} evidence {i}."
                family = "en"
            else:
                text = " ".join(uk_terms[: 1 + (i % 2)]) + f". Запис доказів {name} {i}."
                family = "uk"
            chunks.append(Chunk(f"{name}-rel-{i}", text, 3 if i < 2 else 2, i, family))
        for i in range(8):
            shared = en_terms[i % len(en_terms)]
            chunks.append(Chunk(
                f"{name}-noise-{i}",
                f"General operations note about {shared}, maintenance and unrelated procedure {i}.",
                0, 100 + i, "noise",
            ))
        stuffed = (" ".join(en_terms) + " ") * 30 + " unrelated filler " * 30
        chunks.append(Chunk(f"{name}-stuffed", stuffed, 0, 200, "stuffed"))
        queries.append({
            "id": name, "query": english if topic_index % 2 == 0 else ukrainian,
            "relevant": {f"{name}-rel-{i}": (3 if i < 2 else 2) for i in range(6)},
        })
    queries.extend([
        {"id": "backup-uk", "query": topics[0][2], "relevant": {f"backup-rel-{i}": (3 if i < 2 else 2) for i in range(6)}},
        {"id": "gateway-en", "query": topics[4][1], "relevant": {f"gateway-rel-{i}": (3 if i < 2 else 2) for i in range(6)}},
    ])
    return chunks, queries


def current_style(chunks: list[Chunk], query: str, limit: int = 50) -> list[Chunk]:
    terms = tokens(query)[:12]
    matches = [c for c in chunks if all(term in c.text.casefold() for term in terms)]
    return sorted(matches, key=lambda c: (-c.age, c.chunk_id))[:limit]


def bm25(chunks: list[Chunk], query: str, limit: int = 50) -> list[Chunk]:
    qterms = list(dict.fromkeys(tokens(query)[:12]))
    tokenized = {c.chunk_id: tokens(c.text) for c in chunks}
    avgdl, n = statistics.mean(len(v) for v in tokenized.values()), len(chunks)
    df = {t: sum(t in set(ts) for ts in tokenized.values()) for t in qterms}
    scored = []
    for c in chunks:
        ts, counts = tokenized[c.chunk_id], Counter(tokenized[c.chunk_id])
        score = 0.0
        for term in qterms:
            tf = counts[term]
            if tf:
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * (tf * 2.2) / (tf + 1.2 * (0.25 + 0.75 * len(ts) / avgdl))
        if score:
            scored.append((score, c.age, c.chunk_id, c))
    scored.sort(key=lambda row: (-row[0], -row[1], row[2]))
    return [row[3] for row in scored[:limit]]


def metrics(ranked: list[Chunk], q: dict, k: int = 5) -> dict:
    relevant, top = q["relevant"], ranked[:k]
    found = [c for c in top if c.chunk_id in relevant]
    recall = len(found) / len(relevant)
    reciprocal = next((1 / (i + 1) for i, c in enumerate(top) if c.chunk_id in relevant), 0.0)
    dcg = sum((2 ** relevant.get(c.chunk_id, 0) - 1) / math.log2(i + 2) for i, c in enumerate(top))
    ideal = sorted(relevant.values(), reverse=True)[:k]
    idcg = sum((2 ** grade - 1) / math.log2(i + 2) for i, grade in enumerate(ideal))
    return {"recall": recall, "mrr": reciprocal, "ndcg": dcg / idcg if idcg else 0.0}


def macro(rows: list[dict]) -> dict:
    return {metric: round(statistics.mean(row[metric] for row in rows), 4)
            for metric in ("recall", "mrr", "ndcg")}


def main() -> None:
    chunks, queries = build_corpus()
    result = {}
    for name, retriever in (("all_terms_recency", current_style), ("bm25", bm25)):
        result[name] = macro([metrics(retriever(chunks, q["query"]), q) for q in queries])
    without_stuffing = [c for c in chunks if c.family != "stuffed"]
    result["bm25_without_stuffed_chunks"] = macro([
        metrics(bm25(without_stuffing, q["query"]), q) for q in queries
    ])
    stuffed_top1 = sum(
        bool((ranked := bm25(chunks, q["query"])) and ranked[0].family == "stuffed")
        for q in queries
    )
    print(json.dumps({
        "corpus_chunks": len(chunks), "queries": len(queries),
        "relevant_chunks": sum(len(q["relevant"]) for q in queries),
        "metrics_at_5": result,
        "keyword_stuffed_top_1_queries": stuffed_top1,
        "keyword_stuffed_top_1_denominator": len(queries),
        "note": "Synthetic diagnostic only; not a production relevance estimate.",
    }, indent=2))


if __name__ == "__main__":
    main()
