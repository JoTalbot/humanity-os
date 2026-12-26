from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
FIXTURE = ROOT / "benchmarks" / "outbox_claim_canonical_vectors.json"
JS_CHECK = ROOT / "scripts" / "check_outbox_claim_canonical_vectors.mjs"
PROBE = ROOT / "benchmarks" / "probe_outbox_claim_event_equivocation.py"

SPEC = importlib.util.spec_from_file_location("claim_equivocation_probe", PROBE)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_python_claim_fingerprints_match_golden_utf8_vectors() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["profile"] == "humanity-os-outbox-claim-envelope-v1"
    assert fixture["unicode_normalization"] == "none"
    for vector in fixture["vectors"]:
        envelope = MODULE.ClaimEnvelope(**vector["envelope"])
        assert envelope.is_well_formed(), vector["name"]
        assert 1 <= envelope.operation_version <= (2**53 - 1)
        canonical = envelope.canonical_bytes()
        assert canonical.decode("utf-8") == vector["canonical_json"], vector["name"]
        assert hashlib.sha256(canonical).hexdigest() == vector["sha256"], vector["name"]
        assert envelope.fingerprint() == vector["sha256"]


def test_unicode_normalization_is_not_implicit() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    vectors = {item["name"]: item for item in fixture["vectors"]}
    composed = vectors["composed-accent"]["envelope"]["authorization_revision"]
    decomposed = vectors["combining-sequence"]["envelope"]["authorization_revision"]
    assert composed == "é"
    assert decomposed == "e\u0301"
    assert vectors["composed-accent"]["sha256"] != vectors["combining-sequence"]["sha256"]


def test_javascript_runtime_matches_the_same_golden_vectors() -> None:
    node = shutil.which("node")
    if node is None:
        import pytest

        pytest.skip("Node.js is unavailable; Python golden-vector checks still run")
    result = subprocess.run(
        [node, str(JS_CHECK)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert json.loads(result.stdout) == {"vectors": 6, "verified": True}
