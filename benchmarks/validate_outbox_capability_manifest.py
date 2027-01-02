#!/usr/bin/env python3
"""Research-only validator for endpoint-scoped Outbox idempotency capabilities.

This prototype computes a retry deadline only from a documented minimum
retention guarantee. It never sends requests and is not wired into production.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

STATES = {"unknown", "documented", "verified_sandbox", "enabled", "unsupported"}
VERIFIED = {"verified", "not_applicable"}
REQUIRED = (
    "provider", "api_version", "endpoint", "account_or_merchant", "region",
    "side_effect_type", "key_header", "max_key_length", "key_charset",
    "retention_lower_bound_seconds", "safety_margin_seconds",
    "max_submission_clock_skew_seconds",
    "same_key_same_request", "same_key_different_request",
    "concurrent_duplicate", "response_replay", "status_lookup",
    "webhook_correlation", "evidence_refs", "capability_state",
    "owner_approval",
)
SEMANTIC_FIELDS = (
    "same_key_same_request", "same_key_different_request",
    "concurrent_duplicate", "response_replay",
)
CAPABILITY_FIELDS = (*SEMANTIC_FIELDS, "status_lookup", "webhook_correlation")


def validate(record: dict[str, Any]) -> list[str]:
    if not isinstance(record, dict):
        return ["record must be a JSON object"]
    errors: list[str] = []
    for field in REQUIRED:
        if field not in record:
            errors.append(f"missing required field: {field}")
    if errors:
        return errors

    for field in ("provider", "api_version", "endpoint", "account_or_merchant",
                  "region", "side_effect_type", "key_header", "key_charset"):
        if not isinstance(record[field], str) or not record[field].strip():
            errors.append(f"{field} must be a non-empty string")

    length = record["max_key_length"]
    if isinstance(length, bool) or not isinstance(length, int) or length <= 0:
        errors.append("max_key_length must be a positive integer")

    retention = record["retention_lower_bound_seconds"]
    if retention is not None and (
        isinstance(retention, bool) or not isinstance(retention, int) or retention <= 0
    ):
        errors.append("retention_lower_bound_seconds must be null or a positive integer")

    margin = record["safety_margin_seconds"]
    if isinstance(margin, bool) or not isinstance(margin, int) or margin < 0:
        errors.append("safety_margin_seconds must be a non-negative integer")

    skew = record["max_submission_clock_skew_seconds"]
    if isinstance(skew, bool) or not isinstance(skew, int) or skew < 0:
        errors.append("max_submission_clock_skew_seconds must be a non-negative integer")
    if (
        isinstance(skew, int) and not isinstance(skew, bool) and skew >= 0
        and isinstance(margin, int) and not isinstance(margin, bool) and margin >= 0
        and isinstance(retention, int) and not isinstance(retention, bool)
        and margin + skew >= retention
    ):
        errors.append("safety margin plus submission clock skew must be smaller than the retention lower bound")

    if not isinstance(record["capability_state"], str) or record["capability_state"] not in STATES:
        errors.append(f"capability_state must be one of: {', '.join(sorted(STATES))}")
    if not isinstance(record["owner_approval"], bool):
        errors.append("owner_approval must be boolean")

    allowed_values = {"verified", "documented", "unknown", "unsupported", "not_applicable"}
    for field in CAPABILITY_FIELDS:
        value = record[field]
        if not isinstance(value, str) or value not in allowed_values:
            errors.append(f"{field} has an invalid capability value")

    if not isinstance(record["evidence_refs"], list) or not all(
        isinstance(item, str) and item.strip() for item in record["evidence_refs"]
    ):
        errors.append("evidence_refs must be an array of non-empty strings")

    state = record["capability_state"]
    if state == "enabled":
        if not record["owner_approval"]:
            errors.append("enabled requires explicit owner_approval=true")
        if retention is None:
            errors.append("enabled requires a guaranteed retention lower bound")
        if any(record[field] != "verified" for field in SEMANTIC_FIELDS):
            errors.append("enabled requires every core duplicate semantic to be verified")
        if not record["evidence_refs"]:
            errors.append("enabled requires evidence_refs")
        if not isinstance(record.get("verified_at"), str) or not record["verified_at"].strip():
            errors.append("enabled requires verified_at")
    elif state == "verified_sandbox":
        if any(not isinstance(record[field], str) or record[field] not in VERIFIED for field in SEMANTIC_FIELDS):
            errors.append("verified_sandbox requires verified core duplicate semantics")
        if not record["evidence_refs"]:
            errors.append("verified_sandbox requires evidence_refs")

    return errors


def automatic_retry_deadline(
    record: dict[str, Any], first_submission_at: datetime
) -> datetime | None:
    """Return a deadline after subtracting margin and positive submission-clock skew."""
    if validate(record):
        return None
    if first_submission_at.tzinfo is None or first_submission_at.utcoffset() is None:
        return None
    retention = record["retention_lower_bound_seconds"]
    margin = record["safety_margin_seconds"]
    skew = record["max_submission_clock_skew_seconds"]
    if retention is None or record["capability_state"] not in {
        "verified_sandbox", "enabled"
    }:
        return None
    return first_submission_at.astimezone(UTC) + timedelta(seconds=retention - margin - skew)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="JSON array of capability records")
    parser.add_argument(
        "--first-submission-at",
        help="ISO-8601 timestamp; required to calculate a retry deadline",
    )
    args = parser.parse_args()

    try:
        payload = json.loads(args.manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"invalid manifest: {exc}", file=sys.stderr)
        return 2
    if not isinstance(payload, list):
        print("manifest root must be a JSON array", file=sys.stderr)
        return 2

    failed = False
    first = None
    if args.first_submission_at:
        try:
            first = datetime.fromisoformat(args.first_submission_at)
            if first.tzinfo is None:
                raise ValueError("timestamp must include a timezone")
        except ValueError as exc:
            print(f"invalid first-submission timestamp: {exc}", file=sys.stderr)
            return 2

    for index, record in enumerate(payload):
        if not isinstance(record, dict):
            print(f"[{index}] record must be a JSON object")
            failed = True
            continue
        errors = validate(record)
        if errors:
            failed = True
            for error in errors:
                print(f"[{index}] ERROR: {error}")
            continue
        deadline = automatic_retry_deadline(record, first) if first else None
        print(f"[{index}] valid; state={record['capability_state']}")
        if first:
            print(f"[{index}] automatic_retry_deadline={deadline.isoformat() if deadline else 'DISABLED'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
