from benchmarks.benchmark_knowledge_list_search_scaling import (
    measure_case,
    percentile,
    query_plan,
    seed_corpus,
)
from humanity_os.store import KnowledgeStore


def test_knowledge_search_benchmark_seeds_known_match_positions(tmp_path):
    store = KnowledgeStore(tmp_path / "knowledge.sqlite3")
    counts = seed_corpus(store, 25)

    assert counts == {
        "recent_dense": 25,
        "sparse": 1,
        "old_single": 1,
        "no_match": 0,
    }
    assert len(store.list(query="needle_recent")) == 25
    assert len(store.list(query="needle_sparse")) == 1
    assert len(store.list(query="needle_old")) == 1
    assert store.list(query="needle_absent") == []


def test_knowledge_search_benchmark_measures_real_store_and_query_plan(tmp_path):
    database = tmp_path / "knowledge.sqlite3"
    store = KnowledgeStore(database)
    seed_corpus(store, 60)

    result = measure_case(store, "needle_old", repeats=3, limit=50)
    plan = query_plan(database)

    assert result["returned"] == 1
    assert len(result["samples_ms"]) == 3
    assert result["p50_ms"] >= 0
    assert result["p95_ms"] >= result["p50_ms"]
    assert plan
    assert any("knowledge" in step.lower() for step in plan)


def test_nearest_rank_percentile_handles_small_samples():
    assert percentile([4.0, 1.0, 3.0, 2.0], 0.50) == 2.0
    assert percentile([4.0, 1.0, 3.0, 2.0], 0.95) == 4.0
