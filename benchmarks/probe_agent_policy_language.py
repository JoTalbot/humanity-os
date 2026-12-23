"""Synthetic spike for agent-policy evaluation semantics and dispatch cost.

This is a research-only benchmark. It does not import or modify HUMANITY OS
production code and must not be used as an authorization implementation.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import time
from typing import Iterable

Rule = tuple[str, str, str]


def evaluate_scan(rules: Iterable[Rule], agent: str, tool: str) -> bool:
    """Exact-match rules; any matching deny overrides matching allows."""
    allowed = False
    denied = False
    for rule_agent, rule_tool, effect in rules:
        if rule_agent != agent or rule_tool != tool:
            continue
        if effect == "deny":
            denied = True
        elif effect == "allow":
            allowed = True
        else:
            raise ValueError("unknown effect")
    return allowed and not denied


def compile_index(rules: Iterable[Rule]) -> dict[tuple[str, str], str]:
    """Compile exact-match rules; deny wins when duplicate keys conflict."""
    index: dict[tuple[str, str], str] = {}
    for agent, tool, effect in rules:
        if effect not in {"allow", "deny"}:
            raise ValueError("unknown effect")
        key = (agent, tool)
        if effect == "deny" or key not in index:
            index[key] = effect
    return index


def evaluate_index(index: dict[tuple[str, str], str], agent: str, tool: str) -> bool:
    return index.get((agent, tool)) == "allow"


def evaluate_static(allowlists: dict[str, frozenset[str]], agent: str, tool: str) -> bool:
    return tool in allowlists.get(agent, frozenset())


def validate_semantics() -> dict[str, str]:
    cases = {
        "allow_exact_match": (
            evaluate_scan([("researcher", "documents.search", "allow")],
                          "researcher", "documents.search"),
            True,
        ),
        "default_deny": (
            evaluate_scan([], "researcher", "documents.search"),
            False,
        ),
        "unknown_agent_denied": (
            evaluate_scan([("researcher", "documents.search", "allow")],
                          "unknown", "documents.search"),
            False,
        ),
        "unknown_tool_denied": (
            evaluate_scan([("researcher", "documents.search", "allow")],
                          "researcher", "shell.exec"),
            False,
        ),
        "deny_overrides_allow": (
            evaluate_scan([
                ("researcher", "documents.search", "allow"),
                ("researcher", "documents.search", "deny"),
            ], "researcher", "documents.search"),
            False,
        ),
        "agent_scope_is_exact": (
            evaluate_scan([("researcher", "documents.search", "allow")],
                          "curator", "documents.search"),
            False,
        ),
        "index_deny_overrides_allow": (
            evaluate_index(compile_index([
                ("researcher", "documents.search", "allow"),
                ("researcher", "documents.search", "deny"),
            ]), "researcher", "documents.search"),
            False,
        ),
    }
    failures = {
        name: f"expected {expected}, got {actual}"
        for name, (actual, expected) in cases.items()
        if actual is not expected
    }
    if failures:
        raise AssertionError(failures)
    return {name: "PASS" for name in cases}


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def run_benchmark(iterations: int, repeats: int) -> dict:
    agents = [f"agent-{i:02d}" for i in range(16)]
    tools = [f"tool-{i:02d}" for i in range(16)]
    rules: list[Rule] = []
    allowlists: dict[str, frozenset[str]] = {}
    for agent in agents:
        allowed = set()
        for tool_index, tool in enumerate(tools):
            effect = "allow" if tool_index < 8 else "deny"
            rules.append((agent, tool, effect))
            if effect == "allow":
                allowed.add(tool)
        allowlists[agent] = frozenset(allowed)
    # Add an explicit conflicting deny to exercise deny-overrides semantics.
    rules.append(("agent-15", "tool-07", "deny"))

    compile_started = time.perf_counter_ns()
    index = compile_index(rules)
    compile_ns = time.perf_counter_ns() - compile_started
    target = ("agent-15", "tool-06")
    methods = {
        "static_allowlist": lambda: evaluate_static(allowlists, *target),
        "linear_rule_scan": lambda: evaluate_scan(rules, *target),
        "compiled_exact_index": lambda: evaluate_index(index, *target),
    }
    measurements: dict[str, list[float]] = {name: [] for name in methods}
    for method in methods.values():
        for _ in range(1_000):
            method()
    for _ in range(repeats):
        for name, method in methods.items():
            started = time.perf_counter_ns()
            accepted = 0
            for _ in range(iterations):
                accepted += bool(method())
            elapsed = time.perf_counter_ns() - started
            if accepted != iterations:
                raise AssertionError(f"{name} returned unexpected decision count")
            measurements[name].append(elapsed / iterations)

    summary = {}
    for name, samples in measurements.items():
        summary[name] = {
            "median_ns_per_decision": round(statistics.median(samples), 1),
            "p95_ns_per_decision": round(percentile(samples, 0.95), 1),
            "samples": len(samples),
        }
    baseline = summary["static_allowlist"]["median_ns_per_decision"]
    for item in summary.values():
        item["relative_to_static"] = round(
            item["median_ns_per_decision"] / baseline, 2
        )
    return {
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "workload": {
            "rules": len(rules),
            "agents": len(agents),
            "tools_per_agent": len(tools),
            "target": list(target),
            "decisions_per_method": iterations * repeats,
            "repeats": repeats,
            "iterations_per_repeat": iterations,
            "compiled_index_build_ns": compile_ns,
        },
        "semantics": validate_semantics(),
        "results": summary,
        "limitations": [
            "Synthetic exact-match decisions only; no HTTP, database, policy I/O, or concurrency.",
            "The benchmark measures interpreter overhead, not authorization correctness in production.",
            "A compiled index is an in-memory optimization, not a policy language or secure PDP.",
            "No wildcard, attribute expression, time, revocation, or approval semantics are modeled.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=20_000)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if args.iterations < 1 or args.repeats < 3:
        parser.error("iterations must be positive and repeats must be at least 3")
    print(json.dumps(run_benchmark(args.iterations, args.repeats), indent=2))


if __name__ == "__main__":
    main()
