"""Model receiver idempotency retention expiry without replaying ambiguous sends.

This is a deterministic, in-memory research model. It does not contact providers.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import StrEnum


class ReceiverPolicy(StrEnum):
    RETAIN_TOMBSTONE = "retain_tombstone"
    FORGET_AFTER_TTL = "forget_after_ttl"


class ReceiptConflict(RuntimeError):
    pass


class RetentionExpired(RuntimeError):
    pass


@dataclass(frozen=True)
class Receipt:
    key: str
    digest: str
    value: str
    accepted_at: int
    expires_at: int


class Receiver:
    def __init__(self, ttl: int, policy: ReceiverPolicy) -> None:
        if not isinstance(ttl, int) or isinstance(ttl, bool) or ttl <= 0:
            raise ValueError("ttl must be a positive integer")
        self.ttl = ttl
        self.policy = policy
        self._receipts: dict[str, Receipt] = {}
        self._tombstones: dict[str, str] = {}
        self._accepted_count = 0

    def accept(self, key: str, digest: str, now: int) -> str:
        if not key or not digest or not isinstance(now, int):
            raise ValueError("key, digest and integer time are required")
        existing = self._receipts.get(key)
        if existing is not None and now < existing.expires_at:
            if existing.digest != digest:
                raise ReceiptConflict("same live key has a different digest")
            return existing.value
        if existing is not None:
            del self._receipts[key]
            if self.policy is ReceiverPolicy.RETAIN_TOMBSTONE:
                self._tombstones[key] = existing.digest
        if key in self._tombstones:
            raise RetentionExpired("key is outside receipt retention; reuse forbidden")
        self._accepted_count += 1
        value = f"receipt:{self._accepted_count}:{key}:{digest}"
        self._receipts[key] = Receipt(
            key=key, digest=digest, value=value,
            accepted_at=now, expires_at=now + self.ttl,
        )
        return value

    def lookup(self, key: str, now: int) -> Receipt | None:
        receipt = self._receipts.get(key)
        if receipt is None:
            return None
        if now >= receipt.expires_at:
            del self._receipts[key]
            if self.policy is ReceiverPolicy.RETAIN_TOMBSTONE:
                self._tombstones[key] = receipt.digest
            return None
        return receipt


@dataclass
class SenderOperation:
    key: str
    digest: str
    state: str = "unknown"
    receipt: str | None = None


def reconcile(
    operation: SenderOperation, receiver: Receiver, now: int,
    *, guaranteed_retention_until: int,
) -> bool:
    """Reconcile only a still-retained exact receipt; never replay on a miss."""
    if operation.state != "unknown":
        return False
    if now >= guaranteed_retention_until:
        raise RetentionExpired("sender's proven receiver-retention horizon expired")
    receipt = receiver.lookup(operation.key, now)
    if receipt is None:
        return False
    if receipt.digest != operation.digest:
        raise ReceiptConflict("receiver receipt digest differs from sender intent")
    operation.state = "delivered"
    operation.receipt = receipt.value
    return True


def run_scenarios() -> dict[str, str]:
    # A receiver's documented TTL is an upper bound on safe lookup/reconciliation.
    receiver = Receiver(ttl=100, policy=ReceiverPolicy.RETAIN_TOMBSTONE)
    original = receiver.accept("k-1", "digest-A", now=10)
    op = SenderOperation(key="k-1", digest="digest-A")
    assert reconcile(op, receiver, 50, guaranteed_retention_until=110)
    assert op.state == "delivered" and op.receipt == original

    expired_receiver = Receiver(ttl=100, policy=ReceiverPolicy.FORGET_AFTER_TTL)
    expired_receiver.accept("k-2", "digest-A", now=10)
    expired_op = SenderOperation(key="k-2", digest="digest-A")
    try:
        reconcile(expired_op, expired_receiver, 110, guaranteed_retention_until=110)
    except RetentionExpired:
        expired = "blocked"
    else:
        raise AssertionError("expired horizon must fail closed")
    assert expired_op.state == "unknown"

    # Demonstrate why key reuse after a provider forgets the receipt is unsafe:
    # the same key can create a second logical side effect.
    forgetful = Receiver(ttl=10, policy=ReceiverPolicy.FORGET_AFTER_TTL)
    first = forgetful.accept("reused", "digest-A", now=0)
    second = forgetful.accept("reused", "digest-A", now=10)
    assert first != second  # expiry + key reuse creates a second logical receipt
    assert forgetful.lookup("reused", 10) is not None
    return {"within_horizon": "reconciled", "expired_horizon": expired,
            "post_expiry_reuse": "receiver policy dependent; unsafe by default"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    for name, result in run_scenarios().items():
        print(f"{name}: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
