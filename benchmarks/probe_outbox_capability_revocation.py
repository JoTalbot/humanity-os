"""Finite-state research probe for Outbox capability revocation ordering.

This abstract model is not a SQLite/store/provider concurrency test.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Operation(str, Enum):
    PENDING = "pending"
    CLAIMED = "claimed"
    IN_FLIGHT = "in_flight"
    UNKNOWN = "unknown"
    CANCELLED = "cancelled"
    DELIVERED = "delivered"
    FAILED = "failed"


@dataclass
class Model:
    capability_active: bool = True
    revoked: bool = False
    operation: Operation = Operation.PENDING
    attempt_id: str | None = None
    claim_count: int = 0

    def claim(self, attempt_id: str) -> bool:
        if not self.capability_active or self.revoked:
            return False
        if self.operation is not Operation.PENDING:
            return False
        self.operation = Operation.CLAIMED
        self.attempt_id = attempt_id
        self.claim_count += 1
        return True

    def begin_send(self) -> bool:
        """Model the worker's final durable revocation-fence check."""
        if self.operation is not Operation.CLAIMED:
            return False
        if self.revoked or not self.capability_active:
            self.operation = Operation.CANCELLED
            return False
        self.operation = Operation.IN_FLIGHT
        return True

    def revoke(self) -> None:
        self.revoked = True
        self.capability_active = False
        if self.operation is Operation.IN_FLIGHT:
            # The remote request may already have started. Preserve ambiguity.
            self.operation = Operation.UNKNOWN

    def record_late_success(self, attempt_id: str) -> bool:
        if self.operation is not Operation.UNKNOWN or attempt_id != self.attempt_id:
            return False
        self.operation = Operation.DELIVERED
        return True

    def record_late_failure(self, attempt_id: str) -> bool:
        if self.operation is not Operation.UNKNOWN or attempt_id != self.attempt_id:
            return False
        self.operation = Operation.FAILED
        return True


def run_probe() -> list[str]:
    traces: list[str] = []

    revoke_first = Model()
    revoke_first.revoke()
    assert revoke_first.claim("attempt-1") is False
    assert revoke_first.operation is Operation.PENDING
    assert revoke_first.claim_count == 0
    traces.append("revoke -> claim: rejected, no attempt")

    revoke_between_claim_and_send = Model()
    assert revoke_between_claim_and_send.claim("attempt-1") is True
    revoke_between_claim_and_send.revoke()
    assert revoke_between_claim_and_send.begin_send() is False
    assert revoke_between_claim_and_send.operation is Operation.CANCELLED
    assert revoke_between_claim_and_send.claim_count == 1
    traces.append("claim -> revoke -> final send fence: cancelled, no request")

    claim_first = Model()
    assert claim_first.claim("attempt-1") is True
    assert claim_first.begin_send() is True
    claim_first.revoke()
    assert claim_first.operation is Operation.UNKNOWN
    assert claim_first.claim("attempt-2") is False
    assert claim_first.claim_count == 1
    traces.append("send fence -> revoke: unknown, subsequent claim fenced")

    late_success = Model()
    assert late_success.claim("attempt-1") is True
    assert late_success.begin_send() is True
    late_success.revoke()
    assert late_success.record_late_success("wrong-attempt") is False
    assert late_success.operation is Operation.UNKNOWN
    assert late_success.record_late_success("attempt-1") is True
    assert late_success.operation is Operation.DELIVERED
    assert late_success.claim("attempt-2") is False
    assert late_success.revoked and not late_success.capability_active
    traces.append("late result: original attempt reconciled; capability remains revoked")

    late_failure = Model()
    assert late_failure.claim("attempt-1") is True
    assert late_failure.begin_send() is True
    late_failure.revoke()
    assert late_failure.record_late_failure("wrong-attempt") is False
    assert late_failure.operation is Operation.UNKNOWN
    assert late_failure.record_late_failure("attempt-1") is True
    assert late_failure.operation is Operation.FAILED
    assert late_failure.claim("attempt-2") is False
    assert late_failure.revoked and not late_failure.capability_active
    traces.append("late definitive rejection: original attempt reconciled to failed; no retry")

    return traces


if __name__ == "__main__":
    for trace in run_probe():
        print(trace)
