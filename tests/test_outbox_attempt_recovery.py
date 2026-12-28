""""Tests for the synthetic Outbox crash-recovery decision model."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PATH = (
    Path(__file__).resolve().parents[1]
    / "research_prototypes"
    / "outbox_attempt_recovery.py"
)
_SPEC = importlib.util.spec_from_file_location("outbox_attempt_recovery", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)

Stage = probe.DurableStage
Action = probe.RecoveryAction
Facts = probe.RecoveryFacts
decide = probe.decide_recovery


def _facts(stage, **changes):
    values = {
        "stage": stage,
        "intent_and_bounds_atomic": True,
        "send_requires_durable_marker": True,
        "provider_idempotency_dedupe": False,
        "authoritative_remote_lookup": False,
        "same_key_replay_is_contractually_safe": False,
    }
    values.update(changes)
    return Facts(**values)


def test_absent_intent_never_sends() -> None:
    assert decide(_facts(Stage.ABSENT)) is Action.DO_NOT_SEND


def test_committed_intent_without_send_marker_can_send_first_time() -> None:
    assert decide(_facts(Stage.INTENT_COMMITTED)) is Action.SEND_FIRST_TIME


def test_non_atomic_intent_and_bounds_quarantines() -> None:
    facts = _facts(Stage.INTENT_COMMITTED, intent_and_bounds_atomic=False)
    assert decide(facts) is Action.QUARANTINE


def test_protocol_without_durable_send_marker_quarantines() -> None:
    facts = _facts(Stage.INTENT_COMMITTED, send_requires_durable_marker=False)
    assert decide(facts) is Action.QUARANTINE


def test_durable_ack_completes_without_resend() -> None:
    assert decide(_facts(Stage.ACK_COMMITTED)) is Action.COMPLETE


def test_ambiguous_send_uses_authoritative_remote_lookup() -> None:
    facts = _facts(Stage.SEND_MARKER_COMMITTED, authoritative_remote_lookup=True)
    assert decide(facts) is Action.RECONCILE_REMOTE


def test_ambiguous_send_retries_only_with_both_dedupe_contracts() -> None:
    facts = _facts(
        Stage.SEND_MARKER_COMMITTED,
        provider_idempotency_dedupe=True,
        same_key_replay_is_contractually_safe=True,
    )
    assert decide(facts) is Action.RETRY_SAME_IDEMPOTENCY_KEY


def test_ambiguous_send_without_safe_replay_quarantines() -> None:
    facts = _facts(
        Stage.SEND_MARKER_COMMITTED,
        provider_idempotency_dedupe=True,
        same_key_replay_is_contractually_safe=False,
    )
    assert decide(facts) is Action.QUARANTINE


def test_untrusted_or_non_atomic_facts_do_not_enable_retry() -> None:
    facts = _facts(
        Stage.SEND_MARKER_COMMITTED,
        provider_idempotency_dedupe=True,
        same_key_replay_is_contractually_safe=True,
        intent_and_bounds_atomic=False,
    )
    assert decide(facts) is Action.QUARANTINE
