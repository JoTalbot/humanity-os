"""Integrated synthetic proof: authenticate per-attempt bounds and derive ages.

Research-only. No provider, production store, clock, or transport is contacted.
The caller supplies a bounded lookup-time interval; attempt timestamps and
capability bounds are authenticated together in the immutable chain.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import asdict, dataclass, replace


@dataclass(frozen=True)
class TimedAttempt:
    attempt_index: int
    operation_id: str
    idempotency_key: str
    scope_fingerprint: str
    capability_revision: str
    transmitted_at_lower_epoch_seconds: int
    transmitted_at_upper_epoch_seconds: int
    max_inflight_commit_delay_seconds: int
    max_replication_lag_seconds: int
    clock_uncertainty_seconds: int
    safety_margin_seconds: int
    previous_digest: str
    authenticator: str
    request_digest: str = ""


@dataclass(frozen=True)
class Decision:
    state: str
    may_replay_same_key: bool
    blocking_attempt_indexes: tuple[int, ...]
    remaining_wait_seconds: int
    maximum_required_age_seconds: int
    age_upper_since_first_attempt_seconds: int


@dataclass(frozen=True)
class Verification:
    valid: bool
    reason: str
    records: tuple[TimedAttempt, ...] = ()


def _payload(record: TimedAttempt) -> bytes:
    values = asdict(record)
    values.pop("authenticator")
    # Preserve the pre-request-binding wire format for legacy records. New
    # coordinator attempts include a non-empty digest in the signed payload.
    if not values.get("request_digest"):
        values.pop("request_digest", None)
    return json.dumps(values, sort_keys=True, separators=(",", ":")).encode("ascii")


def _digest(record: TimedAttempt) -> str:
    return hashlib.sha256(_payload(record) + record.authenticator.encode("ascii")).hexdigest()


def _is_ascii_sha256(value: object) -> bool:
    return (isinstance(value, str) and len(value) == 64
            and all(character in "0123456789abcdef" for character in value))


def _duration(name: str, value: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} cannot be negative")


def sign_attempt(*, signing_key: bytes, attempt_index: int, operation_id: str,
                 idempotency_key: str, scope_fingerprint: str,
                 capability_revision: str, transmitted_at_lower_epoch_seconds: int,
                 transmitted_at_upper_epoch_seconds: int,
                 max_inflight_commit_delay_seconds: int,
                 max_replication_lag_seconds: int, clock_uncertainty_seconds: int,
                 safety_margin_seconds: int, previous_digest: str = "",
                 request_digest: str = "") -> TimedAttempt:
    if not isinstance(signing_key, bytes) or not signing_key:
        raise ValueError("signing key is required")
    values = {
        "attempt_index": attempt_index,
        "operation_id": operation_id,
        "idempotency_key": idempotency_key,
        "scope_fingerprint": scope_fingerprint,
        "capability_revision": capability_revision,
        "transmitted_at_lower_epoch_seconds": transmitted_at_lower_epoch_seconds,
        "transmitted_at_upper_epoch_seconds": transmitted_at_upper_epoch_seconds,
        "max_inflight_commit_delay_seconds": max_inflight_commit_delay_seconds,
        "max_replication_lag_seconds": max_replication_lag_seconds,
        "clock_uncertainty_seconds": clock_uncertainty_seconds,
        "safety_margin_seconds": safety_margin_seconds,
        "previous_digest": previous_digest,
        "request_digest": request_digest,
    }
    for name in ("operation_id", "idempotency_key", "scope_fingerprint", "capability_revision"):
        if not isinstance(values[name], str) or not values[name].isascii() or not values[name]:
            raise ValueError(f"{name} must be a non-empty ASCII string")
    if not isinstance(previous_digest, str) or (previous_digest and not _is_ascii_sha256(previous_digest)):
        raise ValueError("previous_digest must be empty or a lowercase SHA-256 hex digest")
    if not isinstance(request_digest, str) or (request_digest and not _is_ascii_sha256(request_digest)):
        raise ValueError("request_digest must be empty or a lowercase SHA-256 hex digest")
    for name in ("attempt_index", "transmitted_at_lower_epoch_seconds",
                 "transmitted_at_upper_epoch_seconds", "max_inflight_commit_delay_seconds",
                 "max_replication_lag_seconds", "clock_uncertainty_seconds",
                 "safety_margin_seconds"):
        _duration(name, values[name])
    if transmitted_at_upper_epoch_seconds < transmitted_at_lower_epoch_seconds:
        raise ValueError("transmission interval must satisfy lower <= upper")
    record = TimedAttempt(**values, authenticator="")
    tag = hmac.new(signing_key, _payload(record), hashlib.sha256).hexdigest()
    return replace(record, authenticator=tag)


def verify_chain(records: tuple[TimedAttempt, ...], *, signing_key: bytes,
                 expected_operation_id: str, expected_idempotency_key: str,
                 expected_scope_fingerprint: str, expected_attempt_count: int,
                 expected_chain_head: str) -> Verification:
    if not isinstance(records, tuple) or not records:
        return Verification(False, "attempt_chain_missing")
    if not isinstance(signing_key, bytes) or not signing_key:
        return Verification(False, "verification_key_missing")
    if (not isinstance(expected_attempt_count, int)
            or isinstance(expected_attempt_count, bool)
            or expected_attempt_count < 1 or len(records) != expected_attempt_count):
        return Verification(False, "attempt_count_mismatch")
    if not isinstance(expected_chain_head, str) or not expected_chain_head:
        return Verification(False, "chain_head_missing")
    if not _is_ascii_sha256(expected_chain_head):
        return Verification(False, "chain_head_invalid")
    if not all(isinstance(value, str) and value.isascii() and value for value in (
        expected_operation_id, expected_idempotency_key, expected_scope_fingerprint
    )):
        return Verification(False, "expected_identity_invalid")
    previous = ""
    for index, record in enumerate(records):
        if not isinstance(record, TimedAttempt):
            return Verification(False, "attempt_record_invalid")
        if type(record.attempt_index) is not int or record.attempt_index != index:
            return Verification(False, "attempt_sequence_invalid")
        if (record.operation_id != expected_operation_id
                or record.idempotency_key != expected_idempotency_key
                or record.scope_fingerprint != expected_scope_fingerprint):
            return Verification(False, "attempt_identity_mismatch")
        if not all(isinstance(value, str) and value.isascii() and value for value in (
            record.operation_id, record.idempotency_key, record.scope_fingerprint,
            record.capability_revision)):
            return Verification(False, "attempt_field_missing")
        # Empty request digests are the explicitly supported legacy wire format.
        # New coordinator attempts bind a non-empty digest; when present it must
        # be a canonical SHA-256 value and is covered by the record HMAC.
        if not isinstance(record.request_digest, str) or (
            record.request_digest and not _is_ascii_sha256(record.request_digest)
        ):
            return Verification(False, "attempt_request_digest_invalid")
        if not _is_ascii_sha256(record.authenticator):
            return Verification(False, "attempt_authenticator_invalid")
        if index == 0:
            if record.previous_digest != "":
                return Verification(False, "attempt_chain_broken")
        elif not _is_ascii_sha256(record.previous_digest):
            return Verification(False, "attempt_chain_broken")
        if record.previous_digest != previous:
            return Verification(False, "attempt_chain_broken")
        for name in ("transmitted_at_lower_epoch_seconds",
                     "transmitted_at_upper_epoch_seconds",
                     "max_inflight_commit_delay_seconds",
                     "max_replication_lag_seconds", "clock_uncertainty_seconds",
                     "safety_margin_seconds"):
            try:
                _duration(name, getattr(record, name))
            except (TypeError, ValueError):
                return Verification(False, "attempt_bound_invalid")
        if record.transmitted_at_upper_epoch_seconds < record.transmitted_at_lower_epoch_seconds:
            return Verification(False, "attempt_time_interval_invalid")
        if (index > 0 and record.transmitted_at_lower_epoch_seconds
                < records[index - 1].transmitted_at_lower_epoch_seconds):
            return Verification(False, "attempt_time_order_invalid")
        # A later chain index must not have a transmission interval that
        # overlaps its predecessor. If clock uncertainty leaves ordering
        # ambiguous, the chain cannot support a replay decision.
        if (index > 0 and record.transmitted_at_lower_epoch_seconds
                <= records[index - 1].transmitted_at_upper_epoch_seconds):
            return Verification(False, "attempt_time_interval_overlap")
        tag = hmac.new(signing_key, _payload(record), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(record.authenticator, tag):
            return Verification(False, "attempt_authentication_failed")
        previous = _digest(record)
    if not hmac.compare_digest(previous, expected_chain_head):
        return Verification(False, "chain_head_mismatch")
    return Verification(True, "verified", records)


def classify_negative_lookup(records: tuple[TimedAttempt, ...], *,
        signing_key: bytes, expected_operation_id: str,
        expected_idempotency_key: str, expected_scope_fingerprint: str,
        expected_attempt_count: int, expected_chain_head: str,
        lookup_time_lower_epoch_seconds: int, lookup_time_upper_epoch_seconds: int,
        minimum_receipt_retention_seconds: int) -> Decision:
    """Derive every age from authenticated send intervals; never accept caller ages."""
    for name, value in (
        ("lookup_time_lower_epoch_seconds", lookup_time_lower_epoch_seconds),
        ("lookup_time_upper_epoch_seconds", lookup_time_upper_epoch_seconds),
        ("minimum_receipt_retention_seconds", minimum_receipt_retention_seconds),
    ):
        _duration(name, value)
    if lookup_time_upper_epoch_seconds < lookup_time_lower_epoch_seconds:
        raise ValueError("lookup time interval must satisfy lower <= upper")
    if minimum_receipt_retention_seconds == 0:
        raise ValueError("minimum receipt retention must be positive")
    verified = verify_chain(
        records, signing_key=signing_key,
        expected_operation_id=expected_operation_id,
        expected_idempotency_key=expected_idempotency_key,
        expected_scope_fingerprint=expected_scope_fingerprint,
        expected_attempt_count=expected_attempt_count,
        expected_chain_head=expected_chain_head,
    )
    if not verified.valid:
        return Decision(verified.reason, False, (), 0, 0, 0)
    first = verified.records[0]
    age_upper_first = lookup_time_upper_epoch_seconds - first.transmitted_at_lower_epoch_seconds
    if age_upper_first < 0:
        raise ValueError("lookup cannot precede the first possible transmission")
    required_ages = tuple(
        attempt.max_inflight_commit_delay_seconds
        + attempt.max_replication_lag_seconds
        + attempt.clock_uncertainty_seconds
        + attempt.safety_margin_seconds
        for attempt in verified.records
    )
    # This summary field covers the entire authenticated chain, including
    # attempts whose temporal position is still uncertain at lookup time.
    maximum = max(required_ages)
    blocking: list[int] = []
    remaining = 0
    for index, attempt in enumerate(verified.records):
        age_lower = lookup_time_lower_epoch_seconds - attempt.transmitted_at_upper_epoch_seconds
        # Both transmission and lookup bounds are closed intervals. Equality
        # leaves a shared instant at which lookup may coincide with transmission,
        # so strict temporal separation requires age_lower > 0.
        if age_lower <= 0:
            # Keep finite blockers already observed on earlier attempts in the
            # diagnostic set. The overlapping attempt and every later attempt
            # remain blocked because their temporal order relative to lookup
            # is not established. A finite wait is intentionally not reported:
            # overlap is an evidence gap, not a countdown.
            blocking.extend(range(index, len(verified.records)))
            return Decision("lookup_time_overlaps_attempt_interval", False,
                            tuple(blocking), 0, maximum, age_upper_first)
        required = required_ages[index]
        wait = max(0, required - age_lower)
        if wait:
            blocking.append(index)
            remaining = max(remaining, wait)
    if blocking:
        return Decision("negative_not_final", False, tuple(blocking), remaining, maximum, age_upper_first)
    if age_upper_first >= minimum_receipt_retention_seconds:
        return Decision("negative_after_retention", False, (), 0, maximum, age_upper_first)
    return Decision("proven_not_applied", True, (), 0, maximum, age_upper_first)
