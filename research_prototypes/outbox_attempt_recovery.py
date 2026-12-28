""""Crash-recovery decision model for a durable Outbox send protocol.

This is a pure research model. It does not implement storage or transport.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class DurableStage(str, Enum):
    ABSENT = "absent"
    INTENT_COMMITTED = "intent_committed"
    SEND_MARKER_COMMITTED = "send_marker_committed"
    ACK_COMMITTED = "ack_committed"


class RecoveryAction(str, Enum):
    DO_NOT_SEND = "do_not_send"
    SEND_FIRST_TIME = "send_first_time"
    RECONCILE_REMOTE = "reconcile_remote"
    RETRY_SAME_IDEMPOTENCY_KEY = "retry_same_idempotency_key"
    COMPLETE = "complete"
    QUARANTINE = "quarantine"


@dataclass(frozen=True)
class RecoveryFacts:
    stage: DurableStage
    intent_and_bounds_atomic: bool
    send_requires_durable_marker: bool
    provider_idempotency_dedupe: bool
    authoritative_remote_lookup: bool
    same_key_replay_is_contractually_safe: bool


def decide_recovery(facts: RecoveryFacts) -> RecoveryAction:
    """Choose a fail-closed action from durable facts and explicit contracts."""
    if facts.stage is DurableStage.ABSENT:
        return RecoveryAction.DO_NOT_SEND
    if not facts.intent_and_bounds_atomic:
        return RecoveryAction.QUARANTINE
    if facts.stage is DurableStage.INTENT_COMMITTED:
        if not facts.send_requires_durable_marker:
            return RecoveryAction.QUARANTINE
        return RecoveryAction.SEND_FIRST_TIME
    if facts.stage is DurableStage.ACK_COMMITTED:
        return RecoveryAction.COMPLETE
    if facts.stage is DurableStage.SEND_MARKER_COMMITTED:
        if facts.authoritative_remote_lookup:
            return RecoveryAction.RECONCILE_REMOTE
        if (
            facts.provider_idempotency_dedupe
            and facts.same_key_replay_is_contractually_safe
        ):
            return RecoveryAction.RETRY_SAME_IDEMPOTENCY_KEY
        return RecoveryAction.QUARANTINE
    return RecoveryAction.QUARANTINE


def main() -> None:
    facts = RecoveryFacts(
        stage=DurableStage.SEND_MARKER_COMMITTED,
        intent_and_bounds_atomic=True,
        send_requires_durable_marker=True,
        provider_idempotency_dedupe=False,
        authoritative_remote_lookup=False,
        same_key_replay_is_contractually_safe=False,
    )
    assert decide_recovery(facts) is RecoveryAction.QUARANTINE
    print("PASS: ambiguous send recovery fails closed")


if __name__ == "__main__":
    main()
