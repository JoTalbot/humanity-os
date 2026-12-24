"""Research-only, fail-closed envelope validator for PICK/WEAVE adapters.

This module validates metadata and emits an informational projection only.
It does not authorize, execute, dispatch, sign, or persist external work.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import time
from pathlib import Path
from typing import Any

PROTOCOL = "humanity.execution-envelope/0.1"
ALLOWED_PRODUCERS = {"picklang", "prolepsis"}
READ_ONLY_TOOLS = {
    "knowledge.search",
    "documents.search",
    "documents.context",
}
HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")
MAX_SUMMARY_CHARS = 2_000
MAX_ARTIFACTS = 32
MAX_ARTIFACT_BYTES = 10 * 1024 * 1024
MAX_REQUESTED_TOOLS = len(READ_ONLY_TOOLS)
MAX_ENVELOPE_BYTES = 256 * 1024

ENVELOPE_KEYS = {"protocol", "producer", "execution", "request", "result", "integrity"}


class EnvelopeError(ValueError):
    """Raised when an adapter envelope violates the research contract."""


def canonical_json_bytes(value: Any) -> bytes:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise EnvelopeError("payload is not canonical JSON data") from exc


def payload_digest(value: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def _exact_keys(value: Any, keys: set[str], label: str) -> dict[str, Any]:
    if type(value) is not dict or set(value) != keys:
        raise EnvelopeError(f"{label} has missing or unexpected fields")
    return value


def _nonempty_string(value: Any, label: str) -> str:
    if type(value) is not str or not value.strip():
        raise EnvelopeError(f"{label} must be a non-empty string")
    return value


def _sha256(value: Any, label: str) -> str:
    if type(value) is not str or HEX_SHA256.fullmatch(value) is None:
        raise EnvelopeError(f"{label} must be a lowercase SHA-256 digest")
    return value


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise EnvelopeError("JSON object contains a duplicate key")
        result[key] = value
    return result


def _reject_non_finite(token: str) -> None:
    raise EnvelopeError(f"non-finite JSON number is not permitted: {token}")


def parse_envelope_json(raw: bytes) -> dict[str, Any]:
    """Parse raw UTF-8 JSON without losing duplicate-key or numeric evidence."""
    if type(raw) is not bytes:
        raise EnvelopeError("wire payload must be UTF-8 bytes")
    if len(raw) > MAX_ENVELOPE_BYTES:
        raise EnvelopeError("wire payload exceeds the bounded envelope size")
    try:
        text = raw.decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise EnvelopeError("wire payload is not valid UTF-8 JSON") from exc
    if type(value) is not dict:
        raise EnvelopeError("wire payload root must be a JSON object")
    # Also rejects escaped lone surrogates before they can enter a projection.
    canonical_json_bytes(value)
    return value


def validate_envelope(envelope: Any) -> dict[str, Any]:
    """Validate a metadata envelope; never treat it as authorization."""
    root = _exact_keys(envelope, ENVELOPE_KEYS, "envelope")
    if root["protocol"] != PROTOCOL:
        raise EnvelopeError("unsupported protocol version")

    producer = _exact_keys(
        root["producer"], {"runtime", "version", "program_sha256"}, "producer"
    )
    runtime = _nonempty_string(producer["runtime"], "producer.runtime")
    if runtime not in ALLOWED_PRODUCERS:
        raise EnvelopeError("unrecognized producer")
    _nonempty_string(producer["version"], "producer.version")
    _sha256(producer["program_sha256"], "producer.program_sha256")

    execution = _exact_keys(
        root["execution"], {"execution_id", "status"}, "execution"
    )
    _nonempty_string(execution["execution_id"], "execution.execution_id")
    status = _nonempty_string(execution["status"], "execution.status")
    if status not in {"completed", "failed"}:
        raise EnvelopeError("execution.status must be completed or failed")

    request = _exact_keys(
        root["request"],
        {"task_id", "workspace_id", "principal_id", "requested_tools"},
        "request",
    )
    for field in ("task_id", "workspace_id", "principal_id"):
        _nonempty_string(request[field], f"request.{field}")
    tools = request["requested_tools"]
    if type(tools) is not list or any(type(tool) is not str for tool in tools):
        raise EnvelopeError("request.requested_tools must be a string list")
    if len(tools) > MAX_REQUESTED_TOOLS:
        raise EnvelopeError("request.requested_tools exceeds the bounded tool catalog")
    if len(tools) != len(set(tools)):
        raise EnvelopeError("request.requested_tools contains duplicates")
    if not set(tools).issubset(READ_ONLY_TOOLS):
        raise EnvelopeError("requested tool is outside the research read-only allowlist")

    result = _exact_keys(root["result"], {"summary", "artifacts"}, "result")
    summary = result["summary"]
    if type(summary) is not str or len(summary) > MAX_SUMMARY_CHARS:
        raise EnvelopeError("result.summary exceeds the bounded text contract")
    artifacts = result["artifacts"]
    if type(artifacts) is not list or len(artifacts) > MAX_ARTIFACTS:
        raise EnvelopeError("result.artifacts exceeds the bounded list contract")
    total_bytes = 0
    for artifact in artifacts:
        item = _exact_keys(
            artifact, {"sha256", "media_type", "size_bytes"}, "artifact"
        )
        _sha256(item["sha256"], "artifact.sha256")
        media_type = _nonempty_string(item["media_type"], "artifact.media_type")
        if "/" not in media_type:
            raise EnvelopeError("artifact.media_type must be a media type")
        size = item["size_bytes"]
        if type(size) is not int or size < 0:
            raise EnvelopeError("artifact.size_bytes must be a non-negative integer")
        total_bytes += size
    if total_bytes > MAX_ARTIFACT_BYTES:
        raise EnvelopeError("artifact byte budget exceeded")

    integrity = _exact_keys(root["integrity"], {"payload_sha256"}, "integrity")
    claimed = _sha256(integrity["payload_sha256"], "integrity.payload_sha256")
    payload = {key: value for key, value in root.items() if key != "integrity"}
    if claimed != payload_digest(payload):
        raise EnvelopeError("payload digest mismatch")

    # This is deliberately not an authorization decision or an execution request.
    return {
        "protocol": PROTOCOL,
        "producer": producer["runtime"],
        "producer_version": producer["version"],
        "execution_id": execution["execution_id"],
        "workspace_id": request["workspace_id"],
        "principal_id": request["principal_id"],
        "requested_tools": sorted(tools),
        "artifact_count": len(artifacts),
        "artifact_bytes": total_bytes,
        "payload_sha256": claimed,
        "authorization": "NOT_EVALUATED",
        "dispatch": "NOT_PERFORMED",
    }


def demo_envelope() -> dict[str, Any]:
    envelope = {
        "protocol": PROTOCOL,
        "producer": {
            "runtime": "picklang",
            "version": "0.1.0",
            "program_sha256": "a" * 64,
        },
        "execution": {"execution_id": "demo-001", "status": "completed"},
        "request": {
            "task_id": "task-demo",
            "workspace_id": "workspace:local-owner",
            "principal_id": "principal:owner",
            "requested_tools": ["documents.search"],
        },
        "result": {
            "summary": "Read-only search completed.",
            "artifacts": [
                {
                    "sha256": "b" * 64,
                    "media_type": "application/json",
                    "size_bytes": 128,
                }
            ],
        },
    }
    envelope["integrity"] = {"payload_sha256": payload_digest(envelope)}
    return envelope


def self_test() -> int:
    good = demo_envelope()
    projection = validate_envelope(good)
    assert projection["authorization"] == "NOT_EVALUATED"
    assert projection["dispatch"] == "NOT_PERFORMED"

    negative_cases = []
    bad = demo_envelope()
    bad["request"]["requested_tools"] = ["memory.propose"]
    bad["integrity"]["payload_sha256"] = payload_digest(
        {key: value for key, value in bad.items() if key != "integrity"}
    )
    negative_cases.append(bad)

    bad = demo_envelope()
    bad["request"]["requested_tools"] = ["documents.search"] * (MAX_REQUESTED_TOOLS + 1)
    bad["integrity"]["payload_sha256"] = payload_digest(
        {key: value for key, value in bad.items() if key != "integrity"}
    )
    negative_cases.append(bad)

    bad = demo_envelope()
    bad["request"]["requested_tools"] = ["documents.search", "documents.search"]
    bad["integrity"]["payload_sha256"] = payload_digest(
        {key: value for key, value in bad.items() if key != "integrity"}
    )
    negative_cases.append(bad)

    bad = demo_envelope()
    bad["result"]["artifacts"][0]["size_bytes"] = True
    bad["integrity"]["payload_sha256"] = payload_digest(
        {key: value for key, value in bad.items() if key != "integrity"}
    )
    negative_cases.append(bad)

    bad = demo_envelope()
    bad["result"]["summary"] = "tampered after digest"
    negative_cases.append(bad)

    bad = demo_envelope()
    bad["producer"]["runtime"] = "unknown-runtime"
    bad["integrity"]["payload_sha256"] = payload_digest(
        {key: value for key, value in bad.items() if key != "integrity"}
    )
    negative_cases.append(bad)

    for case in negative_cases:
        try:
            validate_envelope(case)
        except EnvelopeError:
            continue
        raise AssertionError("negative envelope was accepted")

    raw_positive = parse_envelope_json(canonical_json_bytes(good))
    validate_envelope(raw_positive)
    raw_negative_cases = (
        b'{"outer":{"a":1,"a":2}}',
        b'{"number":NaN}',
        b'{"number":Infinity}',
        b'{"text":"\\ud800"}',
        b'{"text":"' + bytes([0xff]) + b'"}',
        b'[]',
        b"[" * 1_100 + b"0" + b"]" * 1_100,
        b" " * (MAX_ENVELOPE_BYTES + 1),
    )
    for raw in raw_negative_cases:
        try:
            parse_envelope_json(raw)
        except EnvelopeError:
            continue
        raise AssertionError("invalid raw JSON payload was accepted")
    return 2 + len(negative_cases) + len(raw_negative_cases)


def benchmark(iterations: int = 5_000, repeats: int = 7) -> dict[str, float]:
    envelope = demo_envelope()
    samples = []
    for _ in range(repeats):
        started = time.perf_counter()
        for _ in range(iterations):
            validate_envelope(envelope)
        samples.append((time.perf_counter() - started) * 1_000_000 / iterations)
    return {
        "iterations_per_repeat": float(iterations),
        "repeats": float(repeats),
        "p50_us_per_envelope": statistics.median(samples),
        "min_us_per_envelope": min(samples),
        "max_us_per_envelope": max(samples),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--input", type=Path)
    args = parser.parse_args()
    if args.self_test:
        print(json.dumps({"checks_passed": self_test()}, sort_keys=True))
    if args.benchmark:
        print(json.dumps(benchmark(), sort_keys=True))
    if args.input:
        envelope = parse_envelope_json(args.input.read_bytes())
        print(json.dumps(validate_envelope(envelope), ensure_ascii=False, sort_keys=True))
    if not (args.self_test or args.benchmark or args.input):
        parser.error("choose --self-test, --benchmark, or --input")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
