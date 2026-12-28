"""Regression tests for static quorum intersection and availability bounds."""
import pytest

from research_prototypes.quorum_intersection import (
    analyze_quorum,
    majority_quorum_size,
    minimum_honest_intersection,
    minimum_quorum_for_honest_intersection,
    minimum_quorum_intersection,
)


@pytest.mark.parametrize(("nodes", "expected"), [(1, 1), (3, 2), (4, 3), (5, 3), (7, 4)])
def test_majority_quorum_size(nodes, expected):
    assert majority_quorum_size(nodes) == expected


@pytest.mark.parametrize(
    ("nodes", "quorum", "intersection"),
    [(3, 2, 1), (4, 3, 2), (5, 3, 1), (7, 4, 1), (7, 5, 3)],
)
def test_majority_intersection_lower_bound(nodes, quorum, intersection):
    assert minimum_quorum_intersection(nodes, quorum) == intersection


def test_majority_is_not_byzantine_safe_for_five_nodes_and_one_fault():
    assert minimum_honest_intersection(5, 3, 1) == 0
    assert minimum_quorum_for_honest_intersection(5, 1) == 4


@pytest.mark.parametrize(
    ("nodes", "faults", "quorum"),
    [(4, 1, 3), (7, 2, 5), (10, 3, 7)],
)
def test_quorum_threshold_preserves_one_honest_intersection(nodes, faults, quorum):
    assert minimum_quorum_for_honest_intersection(nodes, faults) == quorum
    assert minimum_honest_intersection(nodes, quorum, faults) >= 1


def test_state_erasing_recovery_consumes_intersection_budget():
    # A recovered correct signer may have forgotten its earlier vote while
    # retaining the identity/key; count it with Byzantine signers for this
    # conservative non-equivocation intersection check.
    assert minimum_honest_intersection(7, 5, 2, recovery_budget=1) == 0
    assert minimum_quorum_for_honest_intersection(
        7, 2, recovery_budget=1
    ) == 6
    assert minimum_honest_intersection(7, 6, 2, recovery_budget=1) == 2


def test_crash_availability_and_intersection_are_separate_properties():
    analysis = analyze_quorum(
        ("a", "b", "c", "d", "e"),
        3,
        unavailable=("d", "e"),
        byzantine_budget=1,
    )
    assert analysis.can_form_quorum
    assert analysis.crash_tolerance == 2
    assert analysis.liveness_margin == 0
    assert analysis.minimum_intersection == 1
    assert analysis.minimum_honest_intersection == 0
    assert not analysis.intersection_survives_fault_budget


def test_four_of_five_can_preserve_honest_intersection_but_tolerates_one_crash():
    analysis = analyze_quorum(
        ("a", "b", "c", "d", "e"),
        4,
        unavailable=("e",),
        byzantine_budget=1,
    )
    assert analysis.can_form_quorum
    assert analysis.crash_tolerance == 1
    assert analysis.minimum_honest_intersection == 2
    assert analysis.intersection_survives_fault_budget
    # The Byzantine member may withhold its vote. Nominal crash tolerance
    # does not imply a safe quorum remains available.
    assert analysis.worst_case_state_retaining_available_count == 3
    assert not analysis.can_form_state_retaining_quorum
    assert analysis.state_retaining_liveness_margin == -1


def test_seven_node_recovery_threshold_is_safe_but_not_live_under_worst_case_withholding():
    analysis = analyze_quorum(
        tuple("abcdefg"),
        6,
        byzantine_budget=2,
        recovery_budget=1,
    )
    assert analysis.minimum_honest_intersection == 2
    assert analysis.worst_case_state_retaining_available_count == 4
    assert not analysis.can_form_state_retaining_quorum
    assert analysis.state_retaining_liveness_margin == -2


@pytest.mark.parametrize(
    "call",
    [
        lambda: majority_quorum_size(True),
        lambda: majority_quorum_size(0),
        lambda: minimum_quorum_intersection(5, True),
        lambda: minimum_quorum_intersection(5, 0),
        lambda: minimum_quorum_intersection(5, 6),
        lambda: minimum_honest_intersection(5, 3, True),
        lambda: minimum_quorum_for_honest_intersection(5, 5),
        lambda: minimum_quorum_for_honest_intersection(7, 2, 5),
        lambda: analyze_quorum(("a", "a"), 1),
        lambda: analyze_quorum(("a", "b"), 1, unavailable=("c",)),
        lambda: analyze_quorum(("a", "b"), True),
        lambda: analyze_quorum(("a", "b"), 1, byzantine_budget=2),
    ],
)
def test_malformed_configuration_fails_closed(call):
    with pytest.raises(ValueError):
        call()


def test_intersection_formula_matches_exhaustive_adversarial_set_oracle():
    """Check the closed-form bound against all small quorum/fault subsets."""
    from itertools import combinations

    for node_count in range(2, 8):
        members = tuple(range(node_count))
        for quorum_size in range(1, node_count + 1):
            quorums = tuple(combinations(members, quorum_size))
            for byzantine in range(node_count):
                for recovery in range(node_count - byzantine):
                    budget = byzantine + recovery
                    for left in quorums:
                        for right in quorums:
                            overlap = set(left).intersection(right)
                            # Enumerate every possible set of identities whose
                            # state cannot be trusted, up to the combined
                            # Byzantine + state-erasure budget.
                            worst_remaining = node_count
                            for lost_count in range(min(budget, len(overlap)) + 1):
                                for lost in combinations(overlap, lost_count):
                                    worst_remaining = min(
                                        worst_remaining,
                                        len(overlap.difference(lost)),
                                    )
                            assert worst_remaining >= minimum_honest_intersection(
                                node_count,
                                quorum_size,
                                byzantine,
                                recovery,
                            )
                            assert worst_remaining == max(0, len(overlap) - budget)


def test_analyze_quorum_rejects_non_tuple_unavailable_collection():
    with pytest.raises(TypeError):
        analyze_quorum(("a", "b"), 1, unavailable=["b"])
