"""Synthetic verifier for authenticated, ordered Outbox attempt snapshots.

This research-only module models provenance and chain integrity. It does not
provide durable storage, provider authentication, or production delivery.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import asdict, dataclass, replace


@dataclass(frozen=True)
class AttemptEvidence:
    """Immutable snapshot of the capability bounds used for one transmission."""

    attempt_index: int
    operation_id: str
    idempotency_key: str
    scope_fingerprint: str
    capability_revision: str
    max_inflight_commit_delay_seconds: int
    max_replication_lag_seconds: int
    clock_uncertainty_seconds: int
    safety_margin_seconds: int
    previous_digest: str
    authenticator: str


@dataclass(frozen=True)
class Verification:
    valid: bool
    reason: str
    record_digests: tuple[str, ...] = ()


def _payload(record: AttemptEvidence) -> bytes:
    values = asdict(record)
    values.pop("authenticator")
    return json.dumps(
        values, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")


def _digest(record: AttemptEvidence) -> str:
    authenticated = _payload(record) + record.authenticator.encode("ascii")
    return hashlib.sha256(authenticated).hexdigest()


def sign_attempt(
    *,
    signing_key: bytes,
    attempt_index: int,
    operation_id: str,
    idempotency_key: str,
    scope_fingerprint: str,
    capability_revision: str,
    max_inflight_commit_delay_seconds: int,
    max_replication_lag_seconds: int,
    clock_uncertainty_seconds: int,
    safety_margin_seconds: int,
    previous_digest: str = "",
) -> AttemptEvidence:
    """Create one authenticated snapshot; caller must persist it before send."""
    record = AttemptEvidence(
        attempt_index=attempt_index,
        operation_id=operation_id,
        idempotency_key=idempotency_key,
        scope_fingerprint=scope_fingerprint,
        capability_revision=capability_revision,
        max_inflight_commit_delay_seconds=max_inflight_commit_delay_seconds,
        max_replication_lag_seconds=max_replication_lag_seconds,
        clock_uncertainty_seconds=clock_uncertainty_seconds,
        safety_margin_seconds=safety_margin_seconds,
        previous_digest=previous_digest,
        authenticator="",
    )
    tag = hmac.new(signing_key, _payload(record), hashlib.sha256).hexdigest()
    return replace(record, authenticator=tag)


def verify_attempt_chain(
    records: tuple[AttemptEvidence, ...],
    *,
    signing_key: bytes,
    expected_operation_id: str,
    expected_idempotency_key: str,
    expected_scope_fingerprint: str,
    expected_attempt_count: int,
    expected_chain_head: str,
) -> Verification:
    """Fail closed on missing, reordered, altered, or cross-scope evidence."""
    if not isinstance(records, tuple) or not records:
        return Verification(False, "attempt_chain_missing")
    if not isinstance(signing_key, bytes) or not signing_key:
        return Verification(False, "verification_key_missing")
    if (
        not isinstance(expected_attempt_count, int)
        or isinstance(expected_attempt_count, bool)
        or expected_attempt_count < 1
        or len(records) != expected_attempt_count
    ):
        return Verification(False, "attempt_count_mismatch")
    if not isinstance(expected_chain_head, str) or not expected_chain_head:
        return Verification(False, "chain_head_missing")

    previous_digest = ""
    digests: list[str] = []
    for expected_index, record in enumerate(records):
        if not isinstance(record, AttemptEvidence):
            return Verification(False, "attempt_record_invalid")
        if (
            record.attempt_index != expected_index
            or isinstance(record.attempt_index, bool)
        ):
            return Verification(False, "attempt_sequence_invalid")
        if (
            record.operation_id != expected_operation_id
            or record.idempotency_key != expected_idempotency_key
            or record.scope_fingerprint != expected_scope_fingerprint
        ):
            return Verification(False, "attempt_identity_mismatch")
        if not all(
            isinstance(value, str) and value
            for value in (
                record.operation_id,
                record.idempotency_key,
                record.scope_fingerprint,
                record.capability_revision,
                record.authenticator,
            )
        ):
            return Verification(False, "attempt_field_missing")
        if record.previous_digest != previous_digest:
            return Verification(False, "attempt_chain_broken")
        for name in (
            "max_inflight_commit_delay_seconds",
            "max_replication_lag_seconds",
            "clock_uncertainty_seconds",
            "safety_margin_seconds",
        ):
            value = getattr(record, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                return Verification(False, "attempt_bound_invalid")
        expected_tag = hmac.new(signing_key, _payload(record), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(record.authenticator, expected_tag):
            return Verification(False, "attempt_authentication_failed")
        previous_digest = _digest(record)
        digests.append(previous_digest)

    if not hmac.compare_digest(previous_digest, expected_chain_head):
        return Verification(False, "chain_head_mismatch", tuple(digests))
    return Verification(True, "verified", tuple(digests))


def main() -> None:
    first = sign_attempt(
        signing_key=b"synthetic-probe-key",
        attempt_index=0,
        operation_id="probe-operation",
        idempotency_key="probe-key",
        scope_fingerprint="probe-scope",
        capability_revision="revision-1",
        max_inflight_commit_delay_seconds=30,
        max_replication_lag_seconds=2,
        clock_uncertainty_seconds=1,
        safety_margin_seconds=1,
    )
    result = verify_attempt_chain(
        (first,),
        signing_key=b"synthetic-probe-key",
        expected_operation_id="probe-operation",
        expected_idempotency_key="probe-key",
        expected_scope_fingerprint="probe-scope",
        expected_attempt_count=1,
        expected_chain_head=_digest(first),
    )
    assert result.valid
    print("PASS: authenticated attempt evidence chain")


if __name__ == "__main__":
    main()
