"""Synthetic resource-envelope probe for bounded evidence-lineage analysis.

Run from the repository root:
    python benchmarks/probe_evidence_lineage_expansion.py
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from humanity_os.independence import EvidenceIndependenceEngine, IndependenceQuery


class InMemoryKnowledge:
    def __init__(self, records: list[SimpleNamespace]) -> None:
        self.records = {record.id: record for record in records}

    def get(self, record_id: str, *, workspace_id: str | None, principal_id: str | None):
        del workspace_id, principal_id
        return self.records.get(record_id)


def make_records(shape: str, record_count: int, sources_per_record: int):
    records = []
    edge_count = 0
    for record_index in range(record_count):
        record_id = f"knowledge-{record_index}"
        sources = []
        root_count = max(1, (sources_per_record + 1) // 2)
        for source_index in range(sources_per_record):
            if source_index == 0 or (shape == "dense-dag" and source_index < root_count):
                parents = []
            elif shape == "chain":
                parents = [f"source-{source_index - 1}"]
            elif shape == "star":
                parents = ["source-0"]
            else:
                parents = [f"source-{parent}" for parent in range(root_count)]
            edge_count += len(parents)
            sources.append(SimpleNamespace(
                id=f"source-{source_index}",
                uri=f"https://example.invalid/{record_index}/{source_index}",
                canonical_uri=f"https://example.invalid/{record_index}/{source_index}",
                publisher=None,
                source_type="unknown",
                independence_group_id=None,
                derived_from_source_ids=parents,
            ))
        records.append(SimpleNamespace(id=record_id, sources=sources))
    return records, edge_count


def run_once(shape: str, record_count: int, sources_per_record: int):
    records, edge_count = make_records(shape, record_count, sources_per_record)
    source_count = record_count * sources_per_record
    engine = EvidenceIndependenceEngine(InMemoryKnowledge(records))
    request = IndependenceQuery(
        knowledge_ids=[record.id for record in records],
        max_sources=source_count,
    )
    tracemalloc.start()
    started = time.perf_counter()
    report = engine.analyze(request)
    elapsed_ms = (time.perf_counter() - started) * 1_000
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    payload = report.model_dump_json()
    lineage_root_refs = sum(len(item.lineage_roots) for item in report.sources)
    cluster_member_refs = sum(
        len(cluster.member_source_ids) for cluster in report.dependent_clusters
    )
    return {
        "elapsed_ms": round(elapsed_ms, 3),
        "peak_tracemalloc_bytes": peak_bytes,
        "serialized_report_bytes": len(payload.encode("utf-8")),
        "source_count": source_count,
        "derived_edge_count": edge_count,
        "lineage_root_refs": lineage_root_refs,
        "dependent_cluster_count": len(report.dependent_clusters),
        "cluster_member_refs": cluster_member_refs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shape", choices=("chain", "star", "dense-dag"), default="dense-dag")
    parser.add_argument("--records", type=int, default=5)
    parser.add_argument("--sources-per-record", type=int, default=100)
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.records <= 50:
        parser.error("--records must be in [1, 50]")
    if not 1 <= args.sources_per_record <= 100:
        parser.error("--sources-per-record must be in [1, 100]")
    if not 1 <= args.records * args.sources_per_record <= 500:
        parser.error("total declared sources must be in [1, 500]")
    if not 1 <= args.repeat <= 25:
        parser.error("--repeat must be in [1, 25]")

    samples = [
        run_once(args.shape, args.records, args.sources_per_record)
        for _ in range(args.repeat)
    ]
    result = dict(samples[-1])
    result["shape"] = args.shape
    result["records"] = args.records
    result["sources_per_record"] = args.sources_per_record
    result["repeat"] = args.repeat
    result["median_elapsed_ms"] = round(
        statistics.median(sample["elapsed_ms"] for sample in samples), 3
    )
    result["max_peak_tracemalloc_bytes"] = max(
        sample["peak_tracemalloc_bytes"] for sample in samples
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
