"""Research-only OD-010 canonicalization and wire-parser compatibility probe.

Source-derived models of the current HUMANITY OS, PICKLANG and WEAVE
serializers. This is not a cross-runtime integration test and invokes no
external runtime, authorization path, or dispatcher.
"""
from __future__ import annotations

import argparse
import hashlib
import json

MAX_SAFE_INTEGER = 2**53 - 1


def humanity_canonical_json(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def picklang_canonical_json(value: object) -> bytes:
    # Mirrors durable_weave.cas.canonical_json at the inspected source snapshot.
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def weave_canonical_json(value: object) -> bytes:
    # Mirrors prolepsis.canonical.dumps: null/bool/int/string/list/map only;
    # Python code-point key ordering; arbitrary-precision integers; no floats.
    def write(item: object) -> str:
        if item is None:
            return "null"
        if item is True:
            return "true"
        if item is False:
            return "false"
        if isinstance(item, int):
            return str(item)
        if isinstance(item, str):
            return json.dumps(item, ensure_ascii=False)
        if isinstance(item, (list, tuple)):
            return "[" + ",".join(write(value) for value in item) + "]"
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                raise ValueError("WEAVE map keys must be strings")
            pairs = (
                json.dumps(key, ensure_ascii=False) + ":" + write(item[key])
                for key in sorted(item)
            )
            return "{" + ",".join(pairs) + "}"
        raise ValueError("value is outside WEAVE canonical types")

    return write(value).encode("utf-8")


def strict_loads(text: str) -> object:
    """Parse the proposed OD-010 wire profile without ambiguous JSON values."""
    def pairs(items: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON object property")
            result[key] = value
        return result

    def reject_float(_token: str) -> None:
        raise ValueError("floating-point values are outside the envelope profile")

    def reject_constant(_token: str) -> None:
        raise ValueError("NaN and Infinity are not JSON envelope values")

    def parse_int(token: str) -> int:
        value = int(token)
        if abs(value) > MAX_SAFE_INTEGER:
            raise ValueError("integer exceeds the interoperable safe range")
        return value

    value = json.loads(
        text,
        object_pairs_hook=pairs,
        parse_float=reject_float,
        parse_constant=reject_constant,
        parse_int=parse_int,
    )

    def check_unicode(item: object) -> None:
        if isinstance(item, str):
            if any(0xD800 <= ord(char) <= 0xDFFF for char in item):
                raise ValueError("lone surrogate is not Unicode scalar data")
        elif isinstance(item, list):
            for child in item:
                check_unicode(child)
        elif isinstance(item, dict):
            for key, child in item.items():
                check_unicode(key)
                check_unicode(child)

    check_unicode(value)
    return value


def expect_reject(callback) -> bool:
    try:
        callback()
    except (ValueError, TypeError, UnicodeError):
        return True
    return False


def sample_envelope() -> dict[str, object]:
    return {
        "protocol": "humanity.execution-envelope/0.1",
        "producer": {
            "runtime": "picklang",
            "version": "0.1.0",
            "program_sha256": "a" * 64,
        },
        "execution": {"execution_id": "e-interop-001", "status": "completed"},
        "request": {
            "task_id": "task-1",
            "workspace_id": "workspace:alpha",
            "principal_id": "principal:owner",
            "requested_tools": ["documents.search"],
        },
        "result": {
            "summary": "Привет 🌍; café; e\u0301",
            "artifacts": [
                {
                    "sha256": "b" * 64,
                    "media_type": "application/json",
                    "size_bytes": 128,
                }
            ],
        },
    }


def run_probe() -> dict[str, object]:
    checks: list[str] = []
    envelope = sample_envelope()
    canonical = humanity_canonical_json(envelope)
    assert canonical == picklang_canonical_json(envelope)
    assert canonical == weave_canonical_json(envelope)
    digest = hashlib.sha256(canonical).hexdigest()
    assert len(canonical) == 578
    assert digest == "1e5f600e73f8b958dc2df475e5616ae7b49d3691081be95e1c165e6d6d962b0a"
    checks.append("valid-envelope-byte-and-digest-parity")

    nfc_nfd = {"nfc": "é", "nfd": "e\u0301"}
    assert humanity_canonical_json(nfc_nfd) == picklang_canonical_json(nfc_nfd)
    assert humanity_canonical_json(nfc_nfd) == weave_canonical_json(nfc_nfd)
    assert nfc_nfd["nfc"] != nfc_nfd["nfd"]
    checks.append("unicode-preserved-without-normalization")

    assert json.loads('{"a":1,"a":2}') == {"a": 2}
    assert expect_reject(lambda: strict_loads('{"a":1,"a":2}'))
    checks.append("duplicate-wire-properties-rejected")

    assert picklang_canonical_json({"n": float("nan")}) == b'{"n":NaN}'
    assert expect_reject(lambda: humanity_canonical_json({"n": float("nan")}))
    assert expect_reject(lambda: weave_canonical_json({"n": 1.0}))
    assert expect_reject(lambda: strict_loads('{"n":1.0}'))
    assert expect_reject(lambda: strict_loads('{"n":NaN}'))
    checks.append("non-finite-and-floating-numbers-outside-profile")

    assert expect_reject(lambda: strict_loads('{"n":9007199254740993}'))
    checks.append("unsafe-integer-rejected")

    codepoint_order = sorted(["\ue000", "😀"])
    utf16_order = sorted(["\ue000", "😀"], key=lambda key: key.encode("utf-16-be"))
    assert codepoint_order == ["\ue000", "😀"]
    assert utf16_order == ["😀", "\ue000"]
    checks.append("non-ascii-key-order-difference-is-outside-fixed-schema")

    assert expect_reject(lambda: strict_loads('"\\ud800"'))
    checks.append("lone-surrogate-rejected")

    return {
        "checks_passed": len(checks),
        "checks": checks,
        "canonical_bytes": len(canonical),
        "canonical_sha256": digest,
        "scope": "source-derived Python serializer models; not external-runtime conformance",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if not args.self_test:
        parser.error("choose --self-test")
    print(json.dumps(run_probe(), ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
