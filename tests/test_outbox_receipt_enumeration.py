"""Regressions for bounded, snapshot-consistent receipt enumeration."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "probe_outbox_receipt_enumeration.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "outbox_receipt_enumeration_probe", _PATH
)
assert _SPEC is not None and _SPEC.loader is not None
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)

KEY = b"synthetic-only-page-key"


def page(
    index: int, cursor_in: str | None, cursor_out: str | None, ids: list[str],
    *, snapshot: str = "snap-1", total: int = 3, complete: bool = False,
    operation: str = "op-1", scope: str = "scope-1",
) -> dict:
    return probe.make_page(
        operation_id=operation, scope_fingerprint=scope, snapshot_id=snapshot,
        page_index=index, cursor_in=cursor_in, cursor_out=cursor_out,
        receipt_ids=ids, total_count=total, complete=complete, key=KEY,
    )


def verify(pages: list[dict], **kwargs):
    return probe.verify_complete_enumeration(
        pages, operation_id="op-1", scope_fingerprint="scope-1",
        provider_key=KEY, **kwargs,
    )


def test_accepts_complete_signed_snapshot_across_pages():
    result = verify([
        page(0, None, "c1", ["r1", "r2"]),
        page(1, "c1", None, ["r3"], complete=True),
    ])
    assert result.state == "complete"
    assert result.receipt_ids == ("r1", "r2", "r3")
    assert result.pages_read == 2


def test_truncated_pages_without_terminal_attestation_stay_incomplete():
    result = verify([page(0, None, "c1", ["r1", "r2"])])
    assert result.state == "incomplete"
    assert result.reason == "missing_terminal_page"
    assert result.receipt_ids == ()


def test_false_terminal_page_with_missing_receipt_count_fails_closed():
    result = verify([page(0, None, None, ["r1", "r2"], complete=True)])
    assert result.reason == "false_completion"


def test_snapshot_change_between_pages_fails_closed():
    result = verify([
        page(0, None, "c1", ["r1", "r2"]),
        page(1, "c1", None, ["r3"], snapshot="snap-2", complete=True),
    ])
    assert result.reason == "snapshot_changed"


def test_operation_or_scope_change_fails_closed():
    result = verify([
        page(0, None, None, ["r1", "r2", "r3"], complete=True, scope="scope-other")
    ])
    assert result.reason == "scope_mismatch"


def test_cursor_replay_or_skip_fails_closed():
    result = verify([
        page(0, None, "c1", ["r1"]),
        page(1, "wrong", None, ["r2", "r3"], complete=True),
    ])
    assert result.reason == "page_contract"


def test_duplicate_receipt_id_across_pages_fails_closed():
    result = verify([
        page(0, None, "c1", ["r1", "r2"]),
        page(1, "c1", None, ["r2"], total=3, complete=True),
    ])
    assert result.reason == "duplicate_receipt_id"


def test_repeated_cursor_fails_closed():
    result = verify([
        page(0, None, "c1", ["r1"]),
        page(1, "c1", "c1", ["r2"]),
    ])
    assert result.reason == "invalid_continuation"


def test_unsigned_or_tampered_page_fails_closed():
    item = page(0, None, None, ["r1", "r2", "r3"], complete=True)
    item["receipt_ids"] = ["r1", "r2", "evil"]
    assert verify([item]).reason == "page_authentication"


def test_receipt_and_page_limits_fail_closed():
    item = page(0, None, "c1", ["r1", "r2"], total=3)
    assert verify([item], max_receipts=2).reason == "receipt_limit"
    assert verify([item], max_pages=0).reason == "invalid_bounds"
    assert verify([item], page_size=1).reason == "page_contract"


@pytest.mark.parametrize("value", [True, 1.0, "2", 0, -1])
def test_bounds_require_positive_exact_integers(value):
    result = verify(
        [page(0, None, None, ["r1", "r2", "r3"], complete=True)],
        max_pages=value,
    )
    assert result.reason == "invalid_bounds"


def test_empty_complete_snapshot_is_valid():
    result = verify([page(0, None, None, [], total=0, complete=True)])
    assert result.state == "complete"
    assert result.receipt_ids == ()


def test_extra_page_after_terminal_attestation_is_rejected():
    result = verify([
        page(0, None, None, ["r1", "r2", "r3"], complete=True),
        page(1, None, None, [], total=3, complete=True),
    ])
    assert result.reason == "trailing_page"


def test_page_byte_budget_and_receipt_id_length_are_enforced():
    item = page(0, None, None, ["r1", "r2", "r3"], complete=True)
    assert verify([item], max_page_bytes=1).reason == "page_byte_limit"
    assert verify([item], max_receipt_id_chars=1).reason == "invalid_receipt_id"


def test_non_json_page_values_fail_closed():
    item = page(0, None, None, ["r1", "r2", "r3"], complete=True)
    item["receipt_ids"] = [object()]
    assert verify([item]).reason == "invalid_receipt_id"


def test_structural_limits_are_checked_before_json_encoding(monkeypatch):
    def forbidden_encoder(*args, **kwargs):
        raise AssertionError("encoding must not run before structural preflight")

    monkeypatch.setattr(probe, "bounded_canonical_json", forbidden_encoder)
    too_many = page(0, None, None, ["r1", "r2", "r3"], complete=True)
    assert verify([too_many], page_size=2).reason == "page_contract"

    oversized_id = page(0, None, None, ["x" * 1024], total=1, complete=True)
    result = verify([oversized_id], max_receipt_id_chars=32)
    assert result.reason == "invalid_receipt_id"

    oversized_cursor = page(
        0, None, "c" * 1024, ["r1"], total=2, complete=False
    )
    assert verify([oversized_cursor]).reason == "page_contract"


def test_bounded_encoder_stops_at_byte_budget():
    with pytest.raises(ValueError, match="page_byte_limit"):
        probe.bounded_canonical_json({"payload": "x" * 1024}, 64)

    encoded = probe.bounded_canonical_json({"id": "r1"}, 64)
    assert encoded == b'{"id":"r1"}'
    assert len(encoded) <= 64


def test_page_encoding_budget_rejects_before_signature_verification():
    item = page(0, None, None, ["r1", "r2", "r3"], complete=True)
    assert verify([item], max_page_bytes=16).reason == "page_byte_limit"


def test_expected_scope_tokens_must_be_bounded_strings():
    item = page(0, None, None, ["r1", "r2", "r3"], complete=True)
    assert verify([item], operation_id="x" * 257).reason == "invalid_scope"
    assert verify([item], scope_fingerprint="x" * 257).reason == "invalid_scope"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("max_pages", 33),
        ("max_receipts", 10_001),
        ("page_size", 101),
        ("max_page_bytes", 65_537),
        ("max_receipt_id_chars", 257),
    ],
)
def test_configured_budgets_cannot_exceed_protocol_hard_caps(name, value):
    item = page(0, None, None, ["r1", "r2", "r3"], complete=True)
    assert verify([item], **{name: value}).reason == "invalid_bounds"
