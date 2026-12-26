"""Probe completeness of paginated authenticated Outbox receipt enumeration.

Synthetic HMAC page attestations only. No provider or production store is contacted.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any

PAGE_FIELDS = {
    "operation_id", "scope_fingerprint", "snapshot_id", "page_index",
    "cursor_in", "cursor_out", "receipt_ids", "total_count", "complete",
}


def canonical_json(value: dict[str, Any]) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def bounded_canonical_json(value: dict[str, Any], max_bytes: int) -> bytes:
    """Encode canonical JSON without ever retaining more than max_bytes.

    Callers must preflight field types and lengths first. The page schema is
    deliberately flat and every string field is bounded before this function
    is called, so each encoder fragment is itself small.
    """
    encoder = json.JSONEncoder(
        ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    encoded = bytearray()
    for fragment in encoder.iterencode(value):
        chunk = fragment.encode("utf-8")
        if len(encoded) + len(chunk) > max_bytes:
            raise ValueError("page_byte_limit")
        encoded.extend(chunk)
    return bytes(encoded)


def sign_page(page: dict[str, Any], key: bytes) -> str:
    return hmac.new(key, canonical_json(page), hashlib.sha256).hexdigest()


def make_page(
    *, operation_id: str, scope_fingerprint: str, snapshot_id: str,
    page_index: int, cursor_in: str | None, cursor_out: str | None,
    receipt_ids: list[str], total_count: int, complete: bool, key: bytes,
) -> dict[str, Any]:
    page = {
        "operation_id": operation_id, "scope_fingerprint": scope_fingerprint,
        "snapshot_id": snapshot_id, "page_index": page_index,
        "cursor_in": cursor_in, "cursor_out": cursor_out,
        "receipt_ids": receipt_ids, "total_count": total_count,
        "complete": complete,
    }
    return {**page, "signature": sign_page(page, key)}


@dataclass(frozen=True)
class EnumerationDecision:
    state: str
    receipt_ids: tuple[str, ...] = ()
    pages_read: int = 0
    reason: str = ""


def verify_complete_enumeration(
    pages: list[dict[str, Any]], *, operation_id: str, scope_fingerprint: str,
    provider_key: bytes, max_pages: int = 32, max_receipts: int = 10_000,
    page_size: int = 100, max_page_bytes: int = 65_536,
    max_receipt_id_chars: int = 256,
) -> EnumerationDecision:
    """Accept IDs only after a signed, snapshot-bound terminal page is verified."""
    bounds = (max_pages, max_receipts, page_size, max_page_bytes, max_receipt_id_chars)
    if any(type(value) is not int or value <= 0 for value in bounds):
        return EnumerationDecision("incomplete", reason="invalid_bounds")
    if (
        max_pages > 32 or max_receipts > 10_000 or page_size > 100
        or max_page_bytes > 65_536 or max_receipt_id_chars > 256
    ):
        return EnumerationDecision("incomplete", reason="invalid_bounds")
    if (
        type(operation_id) is not str or not operation_id or len(operation_id) > 256
        or type(scope_fingerprint) is not str or not scope_fingerprint
        or len(scope_fingerprint) > 256
    ):
        return EnumerationDecision("incomplete", reason="invalid_scope")
    if not isinstance(pages, list) or not pages:
        return EnumerationDecision("incomplete", reason="no_pages")
    if len(pages) > max_pages:
        return EnumerationDecision("incomplete", reason="page_limit")

    accepted: list[str] = []
    seen_ids: set[str] = set()
    seen_cursors: set[str] = set()
    snapshot_id: str | None = None
    expected_cursor: str | None = None
    expected_total: int | None = None

    for index, page in enumerate(pages):
        if not isinstance(page, dict) or set(page) != PAGE_FIELDS | {"signature"}:
            return EnumerationDecision(
                "incomplete", pages_read=index, reason="page_shape"
            )

        # Preflight every attacker-controlled field before JSON encoding. This
        # prevents a huge ID, cursor, scope token, or item list from being
        # materialized as a serialized copy before its structural limit fires.
        signature = page["signature"]
        if (
            type(signature) is not str or len(signature) != 64
            or not signature.isascii()
            or any(char not in "0123456789abcdef" for char in signature)
        ):
            return EnumerationDecision(
                "incomplete", pages_read=index, reason="page_authentication"
            )
        if (
            type(page["operation_id"]) is not str or not page["operation_id"]
            or len(page["operation_id"]) > 256
            or type(page["scope_fingerprint"]) is not str
            or not page["scope_fingerprint"] or len(page["scope_fingerprint"]) > 256
            or type(page["snapshot_id"]) is not str or not page["snapshot_id"]
            or len(page["snapshot_id"]) > 256
            or type(page["page_index"]) is not int or page["page_index"] != index
            or page["cursor_in"] != expected_cursor
            or (
                page["cursor_in"] is not None
                and (
                    type(page["cursor_in"]) is not str
                    or not page["cursor_in"] or len(page["cursor_in"]) > 256
                )
            )
            or (
                page["cursor_out"] is not None
                and (
                    type(page["cursor_out"]) is not str
                    or not page["cursor_out"] or len(page["cursor_out"]) > 256
                )
            )
            or type(page["total_count"]) is not int
            or page["total_count"] < 0
            or type(page["complete"]) is not bool
            or not isinstance(page["receipt_ids"], list)
            or len(page["receipt_ids"]) > page_size
        ):
            return EnumerationDecision(
                "incomplete", pages_read=index, reason="page_contract"
            )
        ids = page["receipt_ids"]
        if any(
            type(item) is not str or not item or len(item) > max_receipt_id_chars
            for item in ids
        ):
            return EnumerationDecision(
                "incomplete", pages_read=index, reason="invalid_receipt_id"
            )

        if page["total_count"] > max_receipts:
            return EnumerationDecision(
                "incomplete", pages_read=index, reason="receipt_limit"
            )

        unsigned = {name: page[name] for name in PAGE_FIELDS}
        try:
            encoded_page = bounded_canonical_json(unsigned, max_page_bytes)
        except (TypeError, ValueError, UnicodeEncodeError, OverflowError):
            return EnumerationDecision(
                "incomplete", pages_read=index, reason="page_byte_limit"
            )
        expected_signature = hmac.new(
            provider_key, encoded_page, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected_signature):
            return EnumerationDecision(
                "incomplete", pages_read=index, reason="page_authentication"
            )
        if (
            page["operation_id"] != operation_id
            or page["scope_fingerprint"] != scope_fingerprint
        ):
            return EnumerationDecision(
                "incomplete", pages_read=index + 1, reason="scope_mismatch"
            )

        if snapshot_id is None:
            snapshot_id = page["snapshot_id"]
            expected_total = page["total_count"]
        elif (
            page["snapshot_id"] != snapshot_id
            or page["total_count"] != expected_total
        ):
            return EnumerationDecision(
                "incomplete", pages_read=index + 1, reason="snapshot_changed"
            )

        if len(set(ids)) != len(ids) or any(item in seen_ids for item in ids):
            return EnumerationDecision(
                "incomplete", pages_read=index + 1, reason="duplicate_receipt_id"
            )
        accepted.extend(ids)
        seen_ids.update(ids)

        cursor_out = page["cursor_out"]
        if page["complete"]:
            if cursor_out is not None or len(accepted) != expected_total:
                return EnumerationDecision(
                    "incomplete", pages_read=index + 1, reason="false_completion"
                )
            if index != len(pages) - 1:
                return EnumerationDecision(
                    "incomplete", pages_read=index + 1, reason="trailing_page"
                )
            return EnumerationDecision(
                "complete", tuple(accepted), index + 1, "verified_terminal_page"
            )

        if (
            not isinstance(cursor_out, str) or not cursor_out
            or cursor_out == expected_cursor or cursor_out in seen_cursors
            or not ids or len(accepted) >= expected_total
        ):
            return EnumerationDecision(
                "incomplete", pages_read=index + 1, reason="invalid_continuation"
            )
        seen_cursors.add(cursor_out)
        expected_cursor = cursor_out

    return EnumerationDecision(
        "incomplete", pages_read=len(pages), reason="missing_terminal_page"
    )

def run_scenarios() -> None:
    key = b"synthetic-only-page-key"
    first = make_page(
        operation_id="op-1", scope_fingerprint="scope-1", snapshot_id="snap-1",
        page_index=0, cursor_in=None, cursor_out="cursor-1",
        receipt_ids=["r1", "r2"], total_count=3, complete=False, key=key,
    )
    final = make_page(
        operation_id="op-1", scope_fingerprint="scope-1", snapshot_id="snap-1",
        page_index=1, cursor_in="cursor-1", cursor_out=None,
        receipt_ids=["r3"], total_count=3, complete=True, key=key,
    )
    decision = verify_complete_enumeration(
        [first, final], operation_id="op-1", scope_fingerprint="scope-1",
        provider_key=key,
    )
    assert decision.state == "complete" and decision.receipt_ids == ("r1", "r2", "r3")
    assert verify_complete_enumeration(
        [first], operation_id="op-1", scope_fingerprint="scope-1",
        provider_key=key,
    ).state == "incomplete"
    print("PASS: complete snapshot accepted; truncated enumeration fails closed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_scenarios()


if __name__ == "__main__":
    main()
