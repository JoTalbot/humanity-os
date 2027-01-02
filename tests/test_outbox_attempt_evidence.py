"""Regressions for authenticated, ordered Outbox attempt evidence."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PATH = (
    Path(__file__).resolve().parents[1]
    / "research_prototypes"
    / "outbox_attempt_evidence.py"
)
_SPEC = importlib.util.spec_from_file_location("outbox_attempt_evidence", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)

sign_attempt = probe.sign_attempt
verify_attempt_chain = probe.verify_attempt_chain
KEY = b"research-only-test-key"


def _chain():
    first = sign_attempt(
        signing_key=KEY,
        attempt_index=0,
        operation_id="op-1",
        idempotency_key="idem-1",
        scope_fingerprint="scope-a",
        capability_revision="rev-long",
        max_inflight_commit_delay_seconds=30,
        max_replication_lag_seconds=2,
        clock_uncertainty_seconds=1,
        safety_margin_seconds=1,
    )
    second = sign_attempt(
        signing_key=KEY,
        attempt_index=1,
        operation_id="op-1",
        idempotency_key="idem-1",
        scope_fingerprint="scope-a",
        capability_revision="rev-short",
        max_inflight_commit_delay_seconds=2,
        max_replication_lag_seconds=1,
        clock_uncertainty_seconds=1,
        safety_margin_seconds=1,
        previous_digest=probe._digest(first),
    )
    return first, second


def _verify(records, **overrides):
    args = {
        "signing_key": KEY,
        "expected_operation_id": "op-1",
        "expected_idempotency_key": "idem-1",
        "expected_scope_fingerprint": "scope-a",
        "expected_attempt_count": len(records),
        "expected_chain_head": probe._digest(records[-1]) if records else "",
    }
    args.update(overrides)
    return verify_attempt_chain(records, **args)


def test_valid_chain_preserves_each_capability_revision() -> None:
    result = _verify(_chain())
    assert result.valid
    assert result.reason == "verified"
    assert len(result.record_digests) == 2


def test_truncated_prefix_fails_authoritative_attempt_count() -> None:
    first, second = _chain()
    result = _verify(
        (first,),
        expected_attempt_count=2,
        expected_chain_head=probe._digest(second),
    )
    assert not result.valid
    assert result.reason == "attempt_count_mismatch"


def test_wrong_trusted_chain_head_fails_closed() -> None:
    first, _ = _chain()
    result = _verify((first,), expected_chain_head="0" * 64)
    assert not result.valid
    assert result.reason == "chain_head_mismatch"


def test_tampered_bound_fails_authentication() -> None:
    from dataclasses import replace

    first, second = _chain()
    altered = replace(first, max_inflight_commit_delay_seconds=1)
    result = _verify((altered, second))
    assert not result.valid
    assert result.reason == "attempt_authentication_failed"


def test_reordered_records_fail_sequence_check() -> None:
    first, second = _chain()
    result = _verify((second, first))
    assert not result.valid
    assert result.reason == "attempt_sequence_invalid"


def test_missing_middle_record_breaks_chain() -> None:
    first, second = _chain()
    third = sign_attempt(
        signing_key=KEY,
        attempt_index=2,
        operation_id="op-1",
        idempotency_key="idem-1",
        scope_fingerprint="scope-a",
        capability_revision="rev-third",
        max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1,
        clock_uncertainty_seconds=1,
        safety_margin_seconds=1,
        previous_digest=probe._digest(second),
    )
    result = _verify((first, third))
    assert not result.valid
    assert result.reason == "attempt_sequence_invalid"


def test_cross_scope_record_fails_closed() -> None:
    first, _ = _chain()
    result = _verify(
        (first,),
        expected_scope_fingerprint="scope-b",
    )
    assert not result.valid
    assert result.reason == "attempt_identity_mismatch"


def test_wrong_key_fails_authentication() -> None:
    first, second = _chain()
    result = _verify((first, second), signing_key=b"wrong-key")
    assert not result.valid
    assert result.reason == "attempt_authentication_failed"


def test_empty_chain_and_missing_verification_key_fail_closed() -> None:
    assert _verify(()).reason == "attempt_chain_missing"
    first, _ = _chain()
    assert _verify((first,), signing_key=b"").reason == "verification_key_missing"
