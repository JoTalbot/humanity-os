"""Static quorum-intersection analysis for crash/Byzantine recovery research.

This module is a configuration calculator, not a consensus protocol. It does
not authenticate votes, persist promises, elect leaders, or prove liveness.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class QuorumAnalysis:
    node_count: int
    quorum_size: int
    unavailable_count: int
    byzantine_budget: int
    available_count: int
    can_form_quorum: bool
    crash_tolerance: int
    liveness_margin: int
    minimum_intersection: int
    minimum_honest_intersection: int
    intersection_survives_byzantine_budget: bool


def _exact_nonnegative_int(value: object, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a non-negative integer")
    return value


def majority_quorum_size(node_count: int) -> int:
    """Return the strict-majority threshold for a non-empty membership set."""
    node_count = _exact_nonnegative_int(node_count, "node_count")
    if node_count == 0:
        raise ValueError("node_count must be positive")
    return node_count // 2 + 1


def minimum_quorum_intersection(node_count: int, quorum_size: int) -> int:
    """Lower-bound the intersection of any two q-sized subsets of N nodes."""
    node_count = _exact_nonnegative_int(node_count, "node_count")
    quorum_size = _exact_nonnegative_int(quorum_size, "quorum_size")
    if node_count == 0 or quorum_size == 0 or quorum_size > node_count:
        raise ValueError("quorum_size must be between 1 and node_count")
    return max(0, 2 * quorum_size - node_count)


def minimum_honest_intersection(
    node_count: int, quorum_size: int, byzantine_budget: int
) -> int:
    """Conservative intersection lower bound after removing faulty members."""
    byzantine_budget = _exact_nonnegative_int(byzantine_budget, "byzantine_budget")
    if byzantine_budget > node_count:
        raise ValueError("byzantine_budget cannot exceed node_count")
    return max(
        0,
        minimum_quorum_intersection(node_count, quorum_size) - byzantine_budget,
    )


def minimum_quorum_for_honest_intersection(
    node_count: int, byzantine_budget: int
) -> int:
    """Smallest q whose any two quorums intersect in more than f members."""
    node_count = _exact_nonnegative_int(node_count, "node_count")
    byzantine_budget = _exact_nonnegative_int(byzantine_budget, "byzantine_budget")
    if node_count == 0 or byzantine_budget >= node_count:
        raise ValueError("require 0 <= byzantine_budget < node_count")
    return (node_count + byzantine_budget) // 2 + 1


def analyze_quorum(
    node_ids: tuple[str, ...],
    quorum_size: int,
    *,
    unavailable: tuple[str, ...] = (),
    byzantine_budget: int = 0,
) -> QuorumAnalysis:
    """Analyze static quorum geometry and current crash availability.

    The unavailable set models nodes that cannot vote in this round. The
    byzantine budget is a worst-case membership bound; this function does not
    identify faulty nodes or prove that honest nodes persist consistent state.
    """
    if not isinstance(node_ids, tuple) or not node_ids:
        raise ValueError("node_ids must be a non-empty tuple")
    if any(not isinstance(node, str) or not node for node in node_ids):
        raise ValueError("node IDs must be non-empty strings")
    if len(set(node_ids)) != len(node_ids):
        raise ValueError("node IDs must be unique")
    if not isinstance(unavailable, tuple):
        raise ValueError("unavailable must be a tuple")
    if any(not isinstance(node, str) or not node for node in unavailable):
        raise ValueError("unavailable node IDs must be non-empty strings")
    if len(set(unavailable)) != len(unavailable):
        raise ValueError("unavailable node IDs must be unique")
    if not set(unavailable).issubset(node_ids):
        raise ValueError("unavailable nodes must belong to membership")

    node_count = len(node_ids)
    quorum_size = _exact_nonnegative_int(quorum_size, "quorum_size")
    if quorum_size == 0 or quorum_size > node_count:
        raise ValueError("quorum_size must be between 1 and node_count")
    byzantine_budget = _exact_nonnegative_int(
        byzantine_budget, "byzantine_budget"
    )
    if byzantine_budget >= node_count:
        raise ValueError("byzantine_budget must be smaller than node_count")

    unavailable_count = len(unavailable)
    available_count = node_count - unavailable_count
    intersection = minimum_quorum_intersection(node_count, quorum_size)
    honest_intersection = max(0, intersection - byzantine_budget)
    return QuorumAnalysis(
        node_count=node_count,
        quorum_size=quorum_size,
        unavailable_count=unavailable_count,
        byzantine_budget=byzantine_budget,
        available_count=available_count,
        can_form_quorum=available_count >= quorum_size,
        crash_tolerance=node_count - quorum_size,
        liveness_margin=available_count - quorum_size,
        minimum_intersection=intersection,
        minimum_honest_intersection=honest_intersection,
        intersection_survives_byzantine_budget=honest_intersection > 0,
    )
