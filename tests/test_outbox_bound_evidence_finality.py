"""Tests for authenticated per-attempt timing and derived finality."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "research_prototypes" / "outbox_bound_evidence_finality.py"
_SPEC = importlib.util.spec_from_file_location("outbox_bound_evidence_finality", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)

KEY = b"synthetic-only-key"
sign = probe.sign_attempt
classify = probe.classify_negative_lookup


def chain():
    first = sign(signing_key=KEY, attempt_index=0, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="long", transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=101, max_inflight_commit_delay_seconds=30,
        max_replication_lag_seconds=2, clock_uncertainty_seconds=1, safety_margin_seconds=1)
    second = sign(signing_key=KEY, attempt_index=1, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="short", transmitted_at_lower_epoch_seconds=120,
        transmitted_at_upper_epoch_seconds=121, max_inflight_commit_delay_seconds=2,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(first))
    return first, second


def run(records, *, now_lower, now_upper, retention=100, **overrides):
    values = {
        "signing_key": KEY, "expected_operation_id": "op", "expected_idempotency_key": "same-key",
        "expected_scope_fingerprint": "scope", "expected_attempt_count": len(records),
        "expected_chain_head": probe._digest(records[-1]), "lookup_time_lower_epoch_seconds": now_lower,
        "lookup_time_upper_epoch_seconds": now_upper, "minimum_receipt_retention_seconds": retention,
    }
    values.update(overrides)
    return classify(records, **values)


def test_authenticated_older_long_bound_blocks_newer_short_bound():
    records = chain()
    result = run(records, now_lower=125, now_upper=126)
    assert result.state == "negative_not_final"
    assert result.blocking_attempt_indexes == (0, 1)
    assert result.remaining_wait_seconds == 10
    assert not result.may_replay_same_key


def test_all_attempts_clear_but_first_attempt_retention_remains_valid():
    records = chain()
    result = run(records, now_lower=140, now_upper=141, retention=100)
    assert result.state == "proven_not_applied"
    assert result.may_replay_same_key
    assert result.age_upper_since_first_attempt_seconds == 41


def test_first_attempt_retention_cutoff_blocks_replay():
    records = chain()
    result = run(records, now_lower=200, now_upper=201, retention=100)
    assert result.state == "negative_after_retention"
    assert not result.may_replay_same_key


def test_truncated_chain_rejected_against_independent_count_and_head():
    first, second = chain()
    result = run((first,), now_lower=140, now_upper=141,
        expected_attempt_count=2, expected_chain_head=probe._digest(second))
    assert result.state == "attempt_count_mismatch"
    assert not result.may_replay_same_key


def test_tampered_timestamp_or_bound_fails_authentication():
    from dataclasses import replace
    first, second = chain()
    altered = replace(first, transmitted_at_upper_epoch_seconds=110)
    result = run((altered, second), now_lower=140, now_upper=141)
    assert result.state == "attempt_authentication_failed"
    assert not result.may_replay_same_key


def test_cross_scope_and_wrong_key_fail_closed():
    records = chain()
    wrong_scope = run(records, now_lower=140, now_upper=141, expected_scope_fingerprint="other")
    assert wrong_scope.state == "attempt_identity_mismatch"
    wrong_key = run(records, now_lower=140, now_upper=141, signing_key=b"wrong")
    assert wrong_key.state == "attempt_authentication_failed"


def test_future_attempt_and_invalid_lookup_interval_rejected():
    records = chain()
    with pytest.raises(ValueError, match="future transmission"):
        run(records, now_lower=120, now_upper=122)
    with pytest.raises(ValueError, match="lookup time interval"):
        run(records, now_lower=140, now_upper=139)


def test_invalid_duration_types_fail_closed():
    records = chain()
    with pytest.raises(TypeError):
        run(records, now_lower=True, now_upper=140)
    with pytest.raises(ValueError):
        run(records, now_lower=140, now_upper=141, retention=0)


def test_out_of_order_transmission_intervals_fail_closed():
    first = sign(signing_key=KEY, attempt_index=0, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="first", transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=101, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1)
    second = sign(signing_key=KEY, attempt_index=1, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="second", transmitted_at_lower_epoch_seconds=90,
        transmitted_at_upper_epoch_seconds=91, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(first))
    result = run((first, second), now_lower=140, now_upper=141)
    assert result.state == "attempt_time_order_invalid"
    assert not result.may_replay_same_key


def test_non_ascii_authenticator_and_chain_head_fail_closed():
    from dataclasses import replace
    first, second = chain()
    malformed = replace(first, authenticator="é" + first.authenticator[1:])
    bad_auth = run((malformed, second), now_lower=140, now_upper=141)
    assert bad_auth.state == "attempt_authenticator_invalid"
    assert not bad_auth.may_replay_same_key

    bad_head = run((first, second), now_lower=140, now_upper=141,
        expected_chain_head="é" + probe._digest(second)[1:])
    assert bad_head.state == "chain_head_invalid"
    assert not bad_head.may_replay_same_key


def test_non_ascii_signed_fields_fail_closed_without_encoding_exception():
    from dataclasses import replace
    first, second = chain()
    malformed = replace(first, capability_revision="revision-é")
    result = run((malformed, second), now_lower=140, now_upper=141)
    assert result.state == "attempt_field_missing"
    assert not result.may_replay_same_key


def test_signed_non_integer_attempt_index_fails_closed():
    import hashlib
    import hmac
    from dataclasses import replace

    first, = chain()[:1]
    malformed = replace(first, attempt_index=0.0, authenticator="")
    authenticator = hmac.new(KEY, probe._payload(malformed), hashlib.sha256).hexdigest()
    malformed = replace(malformed, authenticator=authenticator)
    result = run(
        (malformed,),
        now_lower=140,
        now_upper=141,
        expected_attempt_count=1,
        expected_chain_head=probe._digest(malformed),
    )
    assert result.state == "attempt_sequence_invalid"
    assert not result.may_replay_same_key
