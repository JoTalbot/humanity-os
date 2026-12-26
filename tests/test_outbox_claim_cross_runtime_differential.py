"""Regression tests for deterministic cross-runtime Outbox canonicalization."""

import hashlib
import importlib.util
import json
import shutil
import subprocess
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE_PATH = ROOT / "benchmarks" / "probe_outbox_claim_cross_runtime_differential.py"
SPEC = importlib.util.spec_from_file_location("outbox_cross_runtime_probe", PROBE_PATH)
assert SPEC and SPEC.loader
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)

# One source-level escape creates an actual lone surrogate at runtime.
LONE_SURROGATE = "bad-\ud800"


def test_corpus_is_deterministic_and_includes_safe_integer_boundaries() -> None:
    first = PROBE.build_corpus(32)
    second = PROBE.build_corpus(32)
    assert first == second
    assert [item["operation_version"] for item in first[:6]] == [
        1, 2, 2**31 - 1, 2**32, 2**53 - 2, 2**53 - 1
    ]


def test_python_canonicalization_rejects_malformed_envelopes() -> None:
    valid = PROBE.build_corpus(1)[0]
    invalid_envelopes = [
        {**valid, "operation_version": True},
        {**valid, "operation_version": 0},
        {**valid, "operation_version": -1},
        {**valid, "operation_version": 1.0},
        {**valid, "operation_version": 2**53},
        {**valid, "workspace_id": ""},
        {**valid, "workspace_id": LONE_SURROGATE},
        {**valid, "payload_sha256": "g" * 64},
        {**valid, "claim_token_digest": "0" * 63},
        {**valid, "unexpected": "field"},
        {key: value for key, value in valid.items() if key != "attempt_id"},
    ]
    for envelope in invalid_envelopes:
        with pytest.raises((ValueError, UnicodeEncodeError)):
            PROBE.canonical_python(envelope)


def test_node_canonicalizer_rejects_malformed_envelopes() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    valid = PROBE.build_corpus(1)[0]
    invalid_envelopes = [
        {**valid, "workspace_id": LONE_SURROGATE},
        {**valid, "operation_version": 2**53},
        {**valid, "workspace_id": ""},
        {**valid, "payload_sha256": "g" * 64},
        {**valid, "claim_token_digest": "0" * 63},
        {**valid, "unexpected": "field"},
        {key: value for key, value in valid.items() if key != "attempt_id"},
    ]
    for envelope in invalid_envelopes:
        completed = subprocess.run(
            ["node", str(ROOT / "scripts" / "check_outbox_claim_cross_runtime.mjs")],
            input=json.dumps([envelope], ensure_ascii=True),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=10,
        )
        assert completed.returncode != 0


def test_python_and_node_match_deterministic_unicode_corpus() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    result = PROBE.run_differential(512)
    assert result["python_matches_node"] is True
    assert result["cases"] == 512

def test_default_json_parsers_collapse_duplicate_members_last_value_wins() -> None:
    """Pin the raw-wire limitation: parsing erases duplicate member evidence."""
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    valid = PROBE.build_corpus(1)[0]
    pairs = list(valid.items())
    workspace_index = next(
        index for index, (key, _) in enumerate(pairs) if key == "workspace_id"
    )
    pairs.insert(workspace_index + 1, ("workspace_id", "shadow-value"))
    raw_json = "{" + ",".join(
        json.dumps(key) + ":" + json.dumps(value, ensure_ascii=True)
        for key, value in pairs
    ) + "}"

    assert json.loads(raw_json)["workspace_id"] == "shadow-value"
    completed = subprocess.run(
        ["node", str(ROOT / "scripts" / "check_outbox_claim_cross_runtime.mjs")],
        input="[" + raw_json + "]",
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    )
    parsed_cli_result = json.loads(completed.stdout)
    assert json.loads(parsed_cli_result[0]["canonical_json"])["workspace_id"] == "shadow-value"


def test_canonicalization_preserves_nfc_and_nfd_as_distinct_wire_values() -> None:
    """Canonically equivalent Unicode spellings are not silently normalized."""
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    nfc = "café"
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfc != nfd
    base = PROBE.build_corpus(1)[0]
    envelopes = [
        {**base, "workspace_id": nfc},
        {**base, "workspace_id": nfd},
    ]
    python_bytes = [PROBE.canonical_python(item) for item in envelopes]
    assert python_bytes[0] != python_bytes[1]
    assert hashlib.sha256(python_bytes[0]).digest() != hashlib.sha256(python_bytes[1]).digest()

    completed = subprocess.run(
        ["node", str(ROOT / "scripts" / "check_outbox_claim_cross_runtime.mjs")],
        input=json.dumps(envelopes, ensure_ascii=True),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    )
    node_results = json.loads(completed.stdout)
    assert [item["canonical_json"] for item in node_results] == [
        item.decode("utf-8") for item in python_bytes
    ]
    assert [item["sha256"] for item in node_results] == [
        hashlib.sha256(item).hexdigest() for item in python_bytes
    ]
    assert node_results[0]["sha256"] != node_results[1]["sha256"]


def test_unicode_scalar_edge_values_match_python_and_node() -> None:
    """Pin scalar boundaries and formatting characters beyond the random corpus."""
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable")
    edge_values = [
        "\u007f", "\u0085", "\u00ad", "\u034f", "\u061c",
        "\u200d", "\u2066", "\u2067", "\u2068", "\u2069",
        "\ufe0f", "\ufeff", "\ufdd0", "\ufffe", "\uffff",
        "\ue000", "\U0001f1fa\U0001f1f8", "\U0001f469\u200d\U0001f4bb",
        "\U0010ffff",
    ]
    base = PROBE.build_corpus(1)[0]
    envelopes = [{**base, "workspace_id": f"edge-{value}"} for value in edge_values]
    python_bytes = [PROBE.canonical_python(item) for item in envelopes]

    completed = subprocess.run(
        ["node", str(ROOT / "scripts" / "check_outbox_claim_cross_runtime.mjs")],
        input=json.dumps(envelopes, ensure_ascii=True),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    )
    node_results = json.loads(completed.stdout)
    assert [item["canonical_json"] for item in node_results] == [
        item.decode("utf-8") for item in python_bytes
    ]
    assert [item["sha256"] for item in node_results] == [
        hashlib.sha256(item).hexdigest() for item in python_bytes
    ]
