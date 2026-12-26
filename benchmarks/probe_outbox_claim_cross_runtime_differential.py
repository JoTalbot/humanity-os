"""Deterministic Python/Node differential probe for Outbox claim canonicalization."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
NODE_CHECK = ROOT / "scripts" / "check_outbox_claim_cross_runtime.mjs"
_FIELDS = (
    "event_id",
    "attempt_id",
    "operation_id",
    "operation_version",
    "workspace_id",
    "payload_sha256",
    "authorization_revision",
    "claim_token_digest",
)
_ALPHABET = (
    "a", "Z", "0", "é", "中", "🙂", "e", "\u0301", "\u2028", "\u2029",
    "\n", "\r", "\t", "\b", "\f", "\u0000", "\u001f", '"', "\\", "/",
)
_VERSION_BOUNDARIES = (1, 2, 2**31 - 1, 2**32, 2**53 - 2, 2**53 - 1)


def _random_text(rng: random.Random, minimum: int = 1, maximum: int = 24) -> str:
    return "".join(rng.choice(_ALPHABET) for _ in range(rng.randint(minimum, maximum)))


def build_corpus(count: int, seed: int = 0x0B0_271) -> list[dict[str, Any]]:
    """Build a repeatable corpus without generating invalid Unicode surrogates."""
    if type(count) is not int or not 1 <= count <= 10_000:
        raise ValueError("count must be an integer in [1, 10000]")

    rng = random.Random(seed)
    corpus: list[dict[str, Any]] = []
    for index in range(count):
        payload_digest = hashlib.sha256(f"payload:{index}".encode()).hexdigest()
        token_digest = hashlib.sha256(f"claim-token:{index}".encode()).hexdigest()
        version = (
            _VERSION_BOUNDARIES[index % len(_VERSION_BOUNDARIES)]
            if index < len(_VERSION_BOUNDARIES)
            else rng.randint(1, 2**53 - 1)
        )
        corpus.append(
            {
                "event_id": f"evt-{index}-" + _random_text(rng),
                "attempt_id": f"attempt-{index}-" + _random_text(rng),
                "operation_id": f"op-{index}-" + _random_text(rng),
                "operation_version": version,
                "workspace_id": f"ws-{index}-" + _random_text(rng),
                "payload_sha256": payload_digest,
                "authorization_revision": f"auth-" + _random_text(rng),
                "claim_token_digest": token_digest,
            }
        )
    return corpus


def canonical_python(envelope: dict[str, Any]) -> bytes:
    """Serialize the closed eight-field envelope using the constrained v1 profile."""
    if set(envelope) != set(_FIELDS):
        raise ValueError("envelope fields do not match the v1 schema")
    version = envelope["operation_version"]
    if type(version) is not int or not 1 <= version <= 2**53 - 1:
        raise ValueError("operation_version is outside the positive safe-integer range")
    for key in _FIELDS:
        value = envelope[key]
        if key == "operation_version":
            continue
        if type(value) is not str or not value:
            raise ValueError(f"{key} must be a non-empty string")
        value.encode("utf-8", errors="strict")
    for key in ("payload_sha256", "claim_token_digest"):
        value = envelope[key]
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError(f"{key} must be lowercase SHA-256 hex")
    text = json.dumps(
        envelope,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    )
    return text.encode("utf-8", errors="strict")


def run_differential(count: int = 512, seed: int = 0x0B0_271) -> dict[str, Any]:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js is required for cross-runtime differential verification")
    corpus = build_corpus(count, seed)
    expected = [
        {
            "canonical_json": canonical_python(envelope).decode("utf-8"),
            "sha256": hashlib.sha256(canonical_python(envelope)).hexdigest(),
        }
        for envelope in corpus
    ]
    completed = subprocess.run(
        [node, str(NODE_CHECK)],
        input=json.dumps(corpus, ensure_ascii=True, separators=(",", ":")),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    actual = json.loads(completed.stdout)
    if actual != expected:
        for index, (left, right) in enumerate(zip(expected, actual, strict=False)):
            if left != right:
                raise AssertionError(f"cross-runtime mismatch at corpus item {index}")
        raise AssertionError(f"cross-runtime result count mismatch: {len(actual)} != {len(expected)}")
    return {
        "cases": count,
        "seed": seed,
        "python_matches_node": True,
        "boundary_versions": list(_VERSION_BOUNDARIES),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=int, default=512)
    parser.add_argument("--seed", type=int, default=0x0B0_271)
    args = parser.parse_args()
    print(json.dumps(run_differential(args.cases, args.seed), sort_keys=True))


if __name__ == "__main__":
    main()
