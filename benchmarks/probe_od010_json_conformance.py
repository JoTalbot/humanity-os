"""Independent raw-byte conformance runner for the OD-010 restricted JSON profile.

Research-only. This is not a production protocol parser or authorization boundary.
Run: python benchmarks/probe_od010_json_conformance.py
"""
from __future__ import annotations

import hashlib
import json
import resource
import sys
from pathlib import Path
from typing import Any

MAX_SAFE_INTEGER = 2**53 - 1
VECTORS = Path(__file__).with_name("od010_json_conformance_vectors.json")


class ProfileError(ValueError):
    """Input is outside the restricted OD-010 JSON profile."""


def _pairs_no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ProfileError(f"duplicate object key: {key!r}")
        result[key] = value
    return result


def _parse_integer(token: str) -> int:
    if token.startswith("-"):
        raise ProfileError("negative integer tokens are outside the profile")
    value = int(token)
    if value > MAX_SAFE_INTEGER:
        raise ProfileError("integer outside 0..2^53-1")
    return value


def _reject_fraction(token: str) -> None:
    raise ProfileError(f"fractional/exponent number is not allowed: {token}")


def _reject_constant(token: str) -> None:
    raise ProfileError(f"non-finite constant is not allowed: {token}")


def _validate_value(value: Any) -> None:
    if isinstance(value, str):
        if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
            raise ProfileError("string contains an unpaired surrogate")
    elif isinstance(value, list):
        for item in value:
            _validate_value(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not key.isascii():
                raise ProfileError("object keys must be ASCII")
            _validate_value(item)
    elif value is None or isinstance(value, bool):
        return
    elif isinstance(value, int):
        if value < 0 or value > MAX_SAFE_INTEGER:
            raise ProfileError("integer outside 0..2^53-1")
    else:
        raise ProfileError(f"unsupported value type: {type(value).__name__}")


def parse_wire(raw: bytes) -> Any:
    """Parse raw UTF-8 JSON while preserving duplicate-key evidence."""
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ProfileError("input is not valid UTF-8") from exc
    if text.startswith("\ufeff"):
        raise ProfileError("UTF-8 BOM is not allowed")
    try:
        value = json.loads(
            text,
            object_pairs_hook=_pairs_no_duplicates,
            parse_int=_parse_integer,
            parse_float=_reject_fraction,
            parse_constant=_reject_constant,
        )
    except ProfileError:
        raise
    except (json.JSONDecodeError, UnicodeError, ValueError) as exc:
        raise ProfileError(str(exc)) from exc
    _validate_value(value)
    return value


def canonical_bytes(value: Any) -> bytes:
    _validate_value(value)
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8", errors="strict")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ProfileError(str(exc)) from exc
    return encoded


def peak_rss_measurement() -> dict[str, int | str]:
    """Normalize ru_maxrss and retain its platform-specific raw unit."""
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Python reports bytes on macOS and KiB on Linux/BSD.
    raw_unit = "bytes" if sys.platform == "darwin" else "kibibytes"
    return {
        "peak_rss_raw": raw,
        "peak_rss_raw_unit": raw_unit,
        "peak_rss_bytes": raw if raw_unit == "bytes" else raw * 1024,
    }


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--raw-input":
        raw = Path(sys.argv[2]).read_bytes()
        parsed = parse_wire(raw)
        canonical = canonical_bytes(parsed)
        print(json.dumps({
            "accepted": True,
            "input_bytes": len(raw),
            "canonical_bytes": len(canonical),
            "sha256": hashlib.sha256(canonical).hexdigest(),
            **peak_rss_measurement(),
            "cpu_user_microseconds": round(resource.getrusage(resource.RUSAGE_SELF).ru_utime * 1_000_000),
            "cpu_system_microseconds": round(resource.getrusage(resource.RUSAGE_SELF).ru_stime * 1_000_000),
        }, sort_keys=True))
        return 0
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))
    accepted = vectors["accepted"]
    rejected = vectors["rejected"]
    for vector in accepted:
        raw = vector.get("raw_json", vector["canonical_utf8"]).encode("utf-8")
        parsed = parse_wire(raw)
        actual = canonical_bytes(parsed)
        digest = hashlib.sha256(actual).hexdigest()
        assert actual == vector["canonical_utf8"].encode("utf-8"), vector["id"]
        assert digest == vector["sha256"], vector["id"]
        print(f"ACCEPT {vector['id']} sha256={digest}")
    for vector in rejected:
        try:
            raw = bytes.fromhex(vector["raw_utf8_hex"]) if "raw_utf8_hex" in vector else vector["raw_json"].encode("utf-8")
            parse_wire(raw)
        except ProfileError:
            print(f"REJECT {vector['id']}")
        else:
            raise AssertionError(f"negative vector unexpectedly accepted: {vector['id']}")
    print(f"PASS accepted={len(accepted)} rejected={len(rejected)} total={len(accepted)+len(rejected)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
