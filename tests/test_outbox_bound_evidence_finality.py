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
    with pytest.raises(ValueError, match="cannot precede the first possible transmission"):
        run(records, now_lower=98, now_upper=99)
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




def test_lookup_interval_overlapping_possible_transmission_returns_fail_closed_decision():
    first = sign(signing_key=KEY, attempt_index=0, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="first", transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=110, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1)
    second = sign(signing_key=KEY, attempt_index=1, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="second", transmitted_at_lower_epoch_seconds=111,
        transmitted_at_upper_epoch_seconds=120, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(first))
    result = run((first, second), now_lower=115, now_upper=130)
    assert result.state == "lookup_time_overlaps_attempt_interval"
    assert result.blocking_attempt_indexes == (1,)
    assert not result.may_replay_same_key


def test_touching_closed_transmission_intervals_fail_closed():
    """Equal boundary timestamps do not prove a strict attempt ordering."""
    first = sign(signing_key=KEY, attempt_index=0, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="first", transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=110, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1)
    second = sign(signing_key=KEY, attempt_index=1, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="second", transmitted_at_lower_epoch_seconds=110,
        transmitted_at_upper_epoch_seconds=120, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(first))
    result = run((first, second), now_lower=140, now_upper=141)
    assert result.state == "attempt_time_interval_overlap"
    assert not result.may_replay_same_key


def test_lookup_overlap_reports_maximum_horizon_across_entire_chain():
    """An uncertain later attempt still contributes to the chain-wide maximum."""
    first = sign(signing_key=KEY, attempt_index=0, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="first", transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=110, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1)
    second = sign(signing_key=KEY, attempt_index=1, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="second", transmitted_at_lower_epoch_seconds=111,
        transmitted_at_upper_epoch_seconds=120, max_inflight_commit_delay_seconds=10,
        max_replication_lag_seconds=5, clock_uncertainty_seconds=2, safety_margin_seconds=3,
        previous_digest=probe._digest(first))
    result = run((first, second), now_lower=115, now_upper=130)
    assert result.state == "lookup_time_overlaps_attempt_interval"
    assert result.blocking_attempt_indexes == (1,)
    assert result.maximum_required_age_seconds == 20
    assert not result.may_replay_same_key


def test_overlapping_transmission_intervals_fail_closed():
    first = sign(signing_key=KEY, attempt_index=0, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="first", transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=110, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1)
    second = sign(signing_key=KEY, attempt_index=1, operation_id="op", idempotency_key="same-key",
        scope_fingerprint="scope", capability_revision="second", transmitted_at_lower_epoch_seconds=105,
        transmitted_at_upper_epoch_seconds=115, max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(first))
    result = run((first, second), now_lower=140, now_upper=141)
    assert result.state == "attempt_time_interval_overlap"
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



@pytest.mark.parametrize("invalid_digest", [None, 0, False, []])
def test_non_string_request_digest_is_not_accepted_as_legacy_empty_digest(invalid_digest):
    from dataclasses import replace

    first, second = chain()
    malformed = replace(first, request_digest=invalid_digest)
    result = run((malformed, second), now_lower=140, now_upper=141)
    assert result.state == "attempt_request_digest_invalid"
    assert not result.may_replay_same_key


def test_issue_3039_two_attempt_finality_and_first_attempt_retention_origins():
    """A later retry resets finality, but never resets receipt-retention age."""
    first = sign(
        signing_key=KEY, attempt_index=0, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v1",
        transmitted_at_lower_epoch_seconds=0,
        transmitted_at_upper_epoch_seconds=0,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1, safety_margin_seconds=1,
    )
    second = sign(
        signing_key=KEY, attempt_index=1, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v1",
        transmitted_at_lower_epoch_seconds=11,
        transmitted_at_upper_epoch_seconds=11,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(first),
    )
    records = (first, second)

    # At t=12 the first attempt is old enough, but the retry is only one
    # second old and may still commit or remain hidden by replica lag.
    early = run(records, now_lower=12, now_upper=12, retention=60)
    assert early.state == "negative_not_final"
    assert early.blocking_attempt_indexes == (1,)
    assert early.remaining_wait_seconds == 9
    assert not early.may_replay_same_key

    # At t=21 the latest attempt reaches the 10-second finality horizon.
    # Retention is still measured from the first attempt (21 seconds).
    final = run(records, now_lower=21, now_upper=21, retention=60)
    assert final.state == "proven_not_applied"
    assert final.may_replay_same_key
    assert final.age_upper_since_first_attempt_seconds == 21

    # At t=60 the first receipt's guaranteed retention has elapsed. A retry
    # must not reset that origin and turn an expired negative into proof.
    expired = run(records, now_lower=60, now_upper=60, retention=60)
    assert expired.state == "negative_after_retention"
    assert not expired.may_replay_same_key



def test_three_attempts_require_every_horizon_and_keep_first_retention_origin():
    """A later retry extends finality without extending the first receipt TTL."""
    first = sign(
        signing_key=KEY, attempt_index=0, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v1",
        transmitted_at_lower_epoch_seconds=0,
        transmitted_at_upper_epoch_seconds=0,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1, safety_margin_seconds=1,
    )
    second = sign(
        signing_key=KEY, attempt_index=1, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v1",
        transmitted_at_lower_epoch_seconds=11,
        transmitted_at_upper_epoch_seconds=11,
        max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1,
        clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(first),
    )
    third = sign(
        signing_key=KEY, attempt_index=2, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v2",
        transmitted_at_lower_epoch_seconds=18,
        transmitted_at_upper_epoch_seconds=18,
        max_inflight_commit_delay_seconds=3,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(second),
    )
    records = (first, second, third)

    # At t=25, attempts 0 and 1 have cleared their own horizons, but
    # attempt 2 is only 7s old against an 8s bound.
    blocked = run(records, now_lower=25, now_upper=25, retention=60)
    assert blocked.state == "negative_not_final"
    assert blocked.blocking_attempt_indexes == (2,)
    assert blocked.remaining_wait_seconds == 1
    assert not blocked.may_replay_same_key

    # At t=26 every attempt clears its own signed bound.
    final = run(records, now_lower=26, now_upper=26, retention=60)
    assert final.state == "proven_not_applied"
    assert final.may_replay_same_key
    assert final.age_upper_since_first_attempt_seconds == 26

    # The retry at t=18 must not reset the original retention origin.
    expired = run(records, now_lower=60, now_upper=60, retention=60)
    assert expired.state == "negative_after_retention"
    assert not expired.may_replay_same_key


def test_lookup_touching_closed_transmission_endpoint_fails_closed():
    """A shared endpoint does not prove lookup occurred after transmission."""
    record = sign(
        signing_key=KEY, attempt_index=0, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v1",
        transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=110,
        max_inflight_commit_delay_seconds=0,
        max_replication_lag_seconds=0,
        clock_uncertainty_seconds=0, safety_margin_seconds=0,
    )
    result = run((record,), now_lower=110, now_upper=111, retention=100)
    assert result.state == "lookup_time_overlaps_attempt_interval"
    assert result.blocking_attempt_indexes == (0,)
    assert not result.may_replay_same_key


def test_uncertain_lookup_interval_uses_earliest_finality_and_latest_retention_age():
    """Clock uncertainty must never turn an interval into optimistic replay proof."""
    first = sign(
        signing_key=KEY, attempt_index=0, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v1",
        transmitted_at_lower_epoch_seconds=0,
        transmitted_at_upper_epoch_seconds=0,
        max_inflight_commit_delay_seconds=5,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1, safety_margin_seconds=1,
    )
    second = sign(
        signing_key=KEY, attempt_index=1, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v2",
        transmitted_at_lower_epoch_seconds=18,
        transmitted_at_upper_epoch_seconds=18,
        max_inflight_commit_delay_seconds=3,
        max_replication_lag_seconds=3,
        clock_uncertainty_seconds=1, safety_margin_seconds=1,
        previous_digest=probe._digest(first),
    )
    records = (first, second)

    # The upper endpoint reaches t=26, but the lower endpoint is only t=25:
    # the latest attempt has not cleared its 8-second horizon for all times.
    uncertain_finality = run(records, now_lower=25, now_upper=26, retention=60)
    assert uncertain_finality.state == "negative_not_final"
    assert uncertain_finality.blocking_attempt_indexes == (1,)
    assert uncertain_finality.remaining_wait_seconds == 1
    assert not uncertain_finality.may_replay_same_key

    # Conversely, once all finality horizons clear, the upper endpoint controls
    # retention: a possible age of 60s is already outside guaranteed retention.
    uncertain_retention = run(records, now_lower=26, now_upper=60, retention=60)
    assert uncertain_retention.state == "negative_after_retention"
    assert uncertain_retention.age_upper_since_first_attempt_seconds == 60
    assert not uncertain_retention.may_replay_same_key



def test_lookup_overlap_preserves_earlier_finite_blockers():
    """An overlap later in the chain must not erase blockers already found."""
    first, second = chain()
    # Attempt 0 is 19s old against a 34s horizon (15s remain). The lookup
    # interval also overlaps attempt 1, so no finite overall wait is claimed.
    result = run((first, second), now_lower=120, now_upper=125)
    assert result.state == "lookup_time_overlaps_attempt_interval"
    assert result.blocking_attempt_indexes == (0, 1)
    assert result.remaining_wait_seconds == 0
    assert not result.may_replay_same_key


def test_integral_float_attempt_index_is_rejected_even_with_valid_authenticator():
    """Persisted sequence indexes must be integers, not numerically equal floats."""
    import hashlib
    import hmac
    from dataclasses import replace

    first = sign(
        signing_key=KEY, attempt_index=0, operation_id="op",
        idempotency_key="same-key", scope_fingerprint="scope",
        capability_revision="provider-v1",
        transmitted_at_lower_epoch_seconds=100,
        transmitted_at_upper_epoch_seconds=100,
        max_inflight_commit_delay_seconds=1,
        max_replication_lag_seconds=1, clock_uncertainty_seconds=1,
        safety_margin_seconds=1,
    )
    malformed = replace(first, attempt_index=0.0, authenticator="")
    authenticator = hmac.new(KEY, probe._payload(malformed), hashlib.sha256).hexdigest()
    malformed = replace(malformed, authenticator=authenticator)

    result = run((malformed,), now_lower=140, now_upper=141)
    assert result.state == "attempt_sequence_invalid"
    assert not result.may_replay_same_key
