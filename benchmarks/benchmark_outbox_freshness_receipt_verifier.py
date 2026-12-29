"""Microbenchmark the research-only Outbox freshness receipt verifier.

Run from the repository root:
    python benchmarks/benchmark_outbox_freshness_receipt_verifier.py
"""
from __future__ import annotations

import argparse
import base64
import math
import statistics
import time
from dataclasses import replace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from research_prototypes.outbox_external_freshness_receipt import (
    ExpectedReceiptBinding,
    FreshnessReceipt,
    verify_freshness_receipt,
)


def _fixture() -> tuple[FreshnessReceipt, ExpectedReceiptBinding, object, bytes]:
    # Deterministic benchmark-only key. Never use this seed outside this probe.
    private_key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    public_key = private_key.public_key()
    scope = "a" * 64
    request = "b" * 64
    previous = "c" * 64
    next_digest = "d" * 64
    unsigned = FreshnessReceipt(
        protocol_version=1,
        root_id="benchmark-root",
        root_epoch=7,
        authority_id="benchmark-authority",
        authority_epoch=4,
        scope_digest=scope,
        request_id="benchmark-request",
        request_digest=request,
        previous_tuple=(2, 1, previous),
        next_tuple=(3, 2, next_digest),
        root_commit_sequence=91,
        result_code="committed",
        signing_key_id="benchmark-key",
        signature="",
    )
    signature = base64.b64encode(
        private_key.sign(unsigned.signing_bytes())
    ).decode("ascii")
    receipt = replace(unsigned, signature=signature)
    expected = ExpectedReceiptBinding(
        root_id=receipt.root_id,
        minimum_root_epoch=receipt.root_epoch,
        minimum_root_commit_sequence=receipt.root_commit_sequence,
        authority_id=receipt.authority_id,
        authority_epoch=receipt.authority_epoch,
        scope_digest=scope,
        request_id=receipt.request_id,
        request_digest=request,
        previous_tuple=receipt.previous_tuple,
        next_tuple=receipt.next_tuple,
        signing_key_id=receipt.signing_key_id,
    )
    signature_bytes = base64.b64decode(signature, validate=True)
    return receipt, expected, public_key, signature_bytes


def _measure(
    operation: object, *, warmup: int, iterations: int, repeats: int
) -> tuple[float, float, float]:
    call = operation
    for _ in range(warmup):
        call()  # type: ignore[operator]
    samples: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        for _ in range(iterations):
            call()  # type: ignore[operator]
        elapsed = time.perf_counter_ns() - started
        samples.append(elapsed / iterations)
    ordered = sorted(samples)
    p95_index = min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)
    return statistics.median(samples), ordered[p95_index], 1_000_000_000 / statistics.median(samples)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warmup", type=int, default=500)
    parser.add_argument("--iterations", type=int, default=5_000)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if args.warmup < 0 or args.iterations < 1 or args.repeats < 1:
        parser.error("warmup must be >= 0; iterations and repeats must be >= 1")

    receipt, expected, public_key, signature_bytes = _fixture()
    payload = receipt.signing_bytes()

    operations = (
        ("serialize", receipt.signing_bytes),
        ("ed25519_verify_only", lambda: public_key.verify(signature_bytes, payload)),
        (
            "full_receipt_verify",
            lambda: verify_freshness_receipt(
                receipt, public_key=public_key, expected=expected
            ),
        ),
    )
    print(
        f"python benchmark | warmup={args.warmup} "
        f"iterations={args.iterations} repeats={args.repeats}"
    )
    print(f"signed_payload_bytes={len(payload)} signature_bytes={len(signature_bytes)}")
    print("operation,median_ns_per_op,p95_ns_per_op,median_ops_per_second")
    for name, operation in operations:
        median_ns, p95_ns, ops_per_second = _measure(
            operation,
            warmup=args.warmup,
            iterations=args.iterations,
            repeats=args.repeats,
        )
        print(f"{name},{median_ns:.1f},{p95_ns:.1f},{ops_per_second:.1f}")


if __name__ == "__main__":
    main()
