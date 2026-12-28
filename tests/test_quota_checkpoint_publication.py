from __future__ import annotations

from dataclasses import replace

import pytest

from research_prototypes.quota_checkpoint_publication import (
    Anchor,
    PageCheckpoint,
    PublicationIntent,
    checkpoint_metadata_digest,
    plan_checkpoint_publication,
)

ZERO = "0" * 64
GENESIS = Anchor(0, ZERO, ZERO, 0)
CANDIDATE = PageCheckpoint(
    sequence=10,
    chain_digest="a" * 64,
    semantic_digest="b" * 64,
    cursor="cursor-10",
    snapshot_id="sqlite-snapshot-1",
    prefix_sequence=0,
    prefix_digest=ZERO,
    page_validated=True,
    persisted_atomically=True,
)
INTENT = PublicationIntent(
    operation_id="publish-10",
    expected=GENESIS,
    target_sequence=10,
    target_chain_digest="a" * 64,
    target_semantic_digest="b" * 64,
    target_cursor="cursor-10",
    target_snapshot_id="sqlite-snapshot-1",
)


def test_missing_candidate_restarts_page_verification():
    plan = plan_checkpoint_publication(anchor=GENESIS, candidate=None, pending=None)
    assert plan.action == "verify_next_page"


def test_valid_durable_page_requires_prepare_before_anchor_publication():
    plan = plan_checkpoint_publication(anchor=GENESIS, candidate=CANDIDATE, pending=None)
    assert plan.action == "persist_prepare_intent"


def test_unvalidated_page_is_discarded_before_intent():
    candidate = replace(CANDIDATE, page_validated=False)
    plan = plan_checkpoint_publication(anchor=GENESIS, candidate=candidate, pending=None)
    assert plan.action == "discard_candidate"


def test_cursor_and_checkpoint_must_be_persisted_atomically():
    candidate = replace(CANDIDATE, persisted_atomically=False)
    plan = plan_checkpoint_publication(anchor=GENESIS, candidate=candidate, pending=None)
    assert plan.action == "fail_closed_partial_persist"


def test_partial_persist_fails_closed_even_when_page_is_unvalidated():
    candidate = replace(
        CANDIDATE, page_validated=False, persisted_atomically=False
    )
    plan = plan_checkpoint_publication(anchor=GENESIS, candidate=candidate, pending=None)
    assert plan.action == "fail_closed_partial_persist"


def test_candidate_must_extend_the_trusted_prefix():
    candidate = replace(CANDIDATE, prefix_digest="f" * 64)
    plan = plan_checkpoint_publication(anchor=GENESIS, candidate=candidate, pending=None)
    assert plan.action == "fail_closed_prefix_conflict"


def test_intent_then_crash_before_anchor_cas_retries_publication():
    plan = plan_checkpoint_publication(
        anchor=GENESIS, candidate=CANDIDATE, pending=INTENT
    )
    assert plan.action == "publish_anchor_cas"


def test_intent_cannot_publish_without_durable_checkpoint():
    plan = plan_checkpoint_publication(anchor=GENESIS, candidate=None, pending=INTENT)
    assert plan.action == "fail_closed_missing_checkpoint"


def test_intent_cannot_publish_unvalidated_page():
    candidate = replace(CANDIDATE, page_validated=False)
    plan = plan_checkpoint_publication(anchor=GENESIS, candidate=candidate, pending=INTENT)
    assert plan.action == "fail_closed_unvalidated_page"


def test_competing_anchor_update_fails_closed():
    competing = Anchor(10, "c" * 64, "d" * 64, 1)
    plan = plan_checkpoint_publication(anchor=competing, candidate=CANDIDATE, pending=INTENT)
    assert plan.action == "fail_closed_anchor_conflict"


def test_finalized_anchor_requires_local_checkpoint_and_matching_receipt():
    committed = Anchor(10, "a" * 64, "b" * 64, 1, checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"))
    no_receipt = plan_checkpoint_publication(
        anchor=committed, candidate=CANDIDATE, pending=INTENT
    )
    assert no_receipt.action == "fail_closed_receipt_conflict"
    exact = plan_checkpoint_publication(
        anchor=committed, candidate=CANDIDATE, pending=INTENT,
        anchor_operation_id="publish-10",
    )
    assert exact.action == "complete"


def test_anchor_advanced_without_local_checkpoint_fails_closed():
    committed = Anchor(10, "a" * 64, "b" * 64, 1, checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"))
    plan = plan_checkpoint_publication(
        anchor=committed, candidate=None, pending=INTENT,
        anchor_operation_id="publish-10",
    )
    assert plan.action == "fail_closed_anchor_without_checkpoint"


def test_anchor_advanced_with_unvalidated_checkpoint_fails_closed():
    committed = Anchor(10, "a" * 64, "b" * 64, 1, checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"))
    candidate = replace(CANDIDATE, page_validated=False)
    plan = plan_checkpoint_publication(
        anchor=committed, candidate=candidate, pending=INTENT,
        anchor_operation_id="publish-10",
    )
    assert plan.action == "fail_closed_anchor_without_checkpoint"


def test_anchor_advanced_with_forked_local_prefix_fails_closed():
    committed = Anchor(10, "a" * 64, "b" * 64, 1, checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"))
    candidate = replace(CANDIDATE, prefix_digest="f" * 64)
    plan = plan_checkpoint_publication(
        anchor=committed, candidate=candidate, pending=INTENT,
        anchor_operation_id="publish-10",
    )
    assert plan.action == "fail_closed_local_target_conflict"


def test_finalized_anchor_requires_exact_local_semantic_state_digest():
    committed = Anchor(10, "a" * 64, "c" * 64, 1, checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"))
    plan = plan_checkpoint_publication(
        anchor=committed, candidate=CANDIDATE, pending=INTENT,
        anchor_operation_id="publish-10",
    )
    assert plan.action == "fail_closed_anchor_conflict"


@pytest.mark.parametrize(
    "candidate",
    [
        PageCheckpoint(10, "a" * 64, "b" * 64, "", "snap", 0, ZERO, True, True),
        PageCheckpoint(10, "a" * 64, "b" * 64, "cursor", "", 0, ZERO, True, True),
        PageCheckpoint(10, "a" * 64, "b" * 64, "cursor", "snap", 0, "bad", True, True),
        PageCheckpoint(0, ZERO, "b" * 64, "cursor", "snap", 0, ZERO, True, True),
    ],
)
def test_malformed_page_checkpoints_are_rejected(candidate):
    with pytest.raises(ValueError, match="invalid page checkpoint"):
        plan_checkpoint_publication(anchor=GENESIS, candidate=candidate, pending=None)


def test_boolean_sequence_is_not_an_integer():
    invalid = Anchor(True, ZERO, ZERO, 0)
    with pytest.raises(ValueError, match="invalid anchor"):
        plan_checkpoint_publication(anchor=invalid, candidate=None, pending=None)


@pytest.mark.parametrize(
    "intent",
    [
        replace(INTENT, operation_id=""),
        replace(INTENT, target_sequence=True),
        replace(INTENT, target_sequence=0),
        replace(INTENT, target_chain_digest="not-a-digest"),
        replace(INTENT, target_semantic_digest="f" * 63),
        replace(INTENT, target_cursor=""),
        replace(INTENT, target_snapshot_id=""),
        replace(INTENT, expected=Anchor(True, ZERO, ZERO, 0)),
    ],
)
def test_malformed_publication_intents_are_rejected(intent):
    with pytest.raises(ValueError, match="invalid publication intent"):
        plan_checkpoint_publication(anchor=GENESIS, candidate=CANDIDATE, pending=intent)


@pytest.mark.parametrize(
    "anchor",
    [
        Anchor(True, ZERO, ZERO, 0),
        Anchor(-1, ZERO, ZERO, 0),
        Anchor(0, "f" * 64, ZERO, 0),
        Anchor(0, ZERO, ZERO, True),
        Anchor(0, ZERO, "b" * 64, 0),
        Anchor(0, ZERO, ZERO, 0, "c" * 64),
        Anchor(1, "a" * 64, "b" * 64, -1),
    ],
)
def test_malformed_trust_anchors_are_rejected(anchor):
    with pytest.raises(ValueError, match="invalid anchor"):
        plan_checkpoint_publication(anchor=anchor, candidate=None, pending=None)


@pytest.mark.parametrize("receipt", ["", 1, True])
def test_malformed_anchor_receipts_are_rejected(receipt):
    with pytest.raises(ValueError, match="invalid anchor operation receipt"):
        plan_checkpoint_publication(
            anchor=GENESIS,
            candidate=None,
            pending=None,
            anchor_operation_id=receipt,
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("cursor", "cursor-11"),
        ("snapshot_id", "sqlite-snapshot-2"),
    ],
)
def test_prepared_intent_binds_cursor_and_source_snapshot(field, value):
    candidate = replace(CANDIDATE, **{field: value})
    plan = plan_checkpoint_publication(
        anchor=GENESIS, candidate=candidate, pending=INTENT
    )
    assert plan.action == "fail_closed_candidate_conflict"


@pytest.mark.parametrize(
    "field,value",
    [
        ("cursor", "cursor-11"),
        ("snapshot_id", "sqlite-snapshot-2"),
    ],
)
def test_finalized_anchor_rejects_cursor_or_snapshot_substitution(field, value):
    committed = Anchor(10, "a" * 64, "b" * 64, 1, checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"))
    candidate = replace(CANDIDATE, **{field: value})
    plan = plan_checkpoint_publication(
        anchor=committed,
        candidate=candidate,
        pending=INTENT,
        anchor_operation_id="publish-10",
    )
    assert plan.action == "fail_closed_local_target_conflict"


def test_finalized_anchor_binds_cursor_and_snapshot_metadata_digest():
    committed = Anchor(10, "a" * 64, "b" * 64, 1, "c" * 64)
    plan = plan_checkpoint_publication(
        anchor=committed,
        candidate=CANDIDATE,
        pending=INTENT,
        anchor_operation_id="publish-10",
    )
    assert plan.action == "fail_closed_anchor_conflict"

def test_old_backup_without_checkpoint_cannot_restart_from_advanced_anchor():
    committed = Anchor(
        10, "a" * 64, "b" * 64, 1,
        checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"),
    )
    plan = plan_checkpoint_publication(anchor=committed, candidate=None, pending=None)
    assert plan.action == "fail_closed_anchor_without_checkpoint"


def test_old_backup_checkpoint_behind_trusted_anchor_fails_closed():
    committed = Anchor(
        20, "c" * 64, "d" * 64, 2,
        checkpoint_metadata_digest("cursor-20", "sqlite-snapshot-2"),
    )
    plan = plan_checkpoint_publication(
        anchor=committed, candidate=CANDIDATE, pending=None
    )
    assert plan.action == "fail_closed_stale_candidate"


def test_completed_checkpoint_matching_anchor_can_resume_without_intent():
    committed = Anchor(
        10, "a" * 64, "b" * 64, 1,
        checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"),
    )
    plan = plan_checkpoint_publication(
        anchor=committed, candidate=CANDIDATE, pending=None
    )
    assert plan.action == "verify_next_page"


def test_same_sequence_checkpoint_with_wrong_metadata_fails_closed():
    committed = Anchor(
        10, "a" * 64, "b" * 64, 1,
        checkpoint_metadata_digest("cursor-10", "sqlite-snapshot-1"),
    )
    substituted = replace(CANDIDATE, cursor="cursor-from-old-backup")
    plan = plan_checkpoint_publication(
        anchor=committed, candidate=substituted, pending=None
    )
    assert plan.action == "fail_closed_local_anchor_conflict"


def test_checkpoint_metadata_digest_is_domain_separated_and_unambiguous():
    assert checkpoint_metadata_digest("ab", "c") != checkpoint_metadata_digest(
        "a", "bc"
    )
    assert checkpoint_metadata_digest("cursor", "snapshot") != (
        __import__("hashlib").sha256(b"cursor:snapshot").hexdigest()
    )
