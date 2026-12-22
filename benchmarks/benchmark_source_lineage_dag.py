"""Bounded source-lineage DAG microbenchmark; research-only, no application imports."""
from __future__ import annotations
import argparse, json, platform, statistics, time
from collections.abc import Callable

def make_graph(size: int, shape: str) -> dict[str, list[str]]:
    graph: dict[str, list[str]] = {}
    for index in range(size):
        if shape == "chain": parents = [str(index - 1)] if index else []
        elif shape == "layered": parents = [str(parent) for parent in range(max(0, index - 4), index)]
        elif shape == "dense": parents = [str(parent) for parent in range(index)]
        else: parents = [str(parent) for parent in range(index) if parent % 3 == 0][-100:]
        graph[str(index)] = parents
    return graph

def recursive_memoized(graph: dict[str, list[str]]) -> dict[str, set[str]]:
    memo: dict[str, set[str]] = {}
    def roots(node: str) -> set[str]:
        if node in memo: return memo[node]
        parents = graph[node]
        result: set[str] = set()
        if not parents: result.add(node)
        else:
            for parent in parents: result.update(roots(parent))
        memo[node] = result
        return result
    return {node: roots(node) for node in graph}

def iterative_topological(graph: dict[str, list[str]]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for node, parents in graph.items():
        if not parents: result[node] = {node}
        else:
            roots: set[str] = set()
            for parent in parents: roots.update(result[parent])
            result[node] = roots
    return result

def measure(operation: Callable[[], object], repetitions: int) -> dict[str, float]:
    samples = []
    for _ in range(repetitions):
        started = time.perf_counter_ns()
        operation()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    ordered = sorted(samples)
    return {"p50_ms": round(statistics.median(samples), 4),
            "p95_ms": round(ordered[int(0.95 * len(ordered)) - 1], 4)}

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=100)
    parser.add_argument("--repetitions", type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.size <= 100 or not 10 <= args.repetitions <= 10_000:
        parser.error("size must be 1..100 and repetitions 10..10000")
    report = {"python": platform.python_version(), "size_per_record": args.size,
              "max_request_sources": 500, "repetitions": args.repetitions, "shapes": {}}
    for shape in ("chain", "layered", "dense", "fan_in"):
        graph = make_graph(args.size, shape)
        recursive, iterative = recursive_memoized(graph), iterative_topological(graph)
        assert recursive == iterative, f"root-set mismatch for {shape}"
        report["shapes"][shape] = {
            "edges": sum(map(len, graph.values())),
            "recursive_memoized": measure(lambda: recursive_memoized(graph), args.repetitions),
            "iterative_topological": measure(lambda: iterative_topological(graph), args.repetitions),
            "root_sets_equivalent": True}
    dense = make_graph(args.size, "dense")
    if args.size == 100:
        report["five_record_dense_max_request"] = measure(
            lambda: [recursive_memoized(dense) for _ in range(5)], args.repetitions)
    print(json.dumps(report, indent=2, sort_keys=True))

if __name__ == "__main__": main()
