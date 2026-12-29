# Outbox external freshness receipt verifier benchmark

## Decision

Decision: close

Close this benchmark as a bounded research probe, not as a production implementation request. Its only acceptable follow-up is to collect reproducible host-specific measurements when a named, controlled runner is available; no production dispatch integration or performance SLO follows from this artifact.

## Purpose

This probe separates three costs in the research-only Python receipt verifier:

1. `serialize` — construct the constrained v1 JSON signing bytes;
2. `ed25519_verify_only` — verify an already-decoded Ed25519 signature over already-serialized bytes;
3. `full_receipt_verify` — execute the public verifier, including input validation, Base64 checks, serialization, signature verification, and caller-binding/freshness-floor comparisons.

Run from the repository root:

```sh
python benchmarks/benchmark_outbox_freshness_receipt_verifier.py
```

The iteration count, warmup count, and repeat count can be changed with `--iterations`, `--warmup`, and `--repeats`. The output reports median and p95 batch-average nanoseconds per operation, plus throughput derived from the median. The p95 is across repeat-level averages, not individual operation latency.

## Interpretation constraints

- This is a microbenchmark of one fixed, small receipt shape on one Python/runtime/CPU/cryptography build. It is not a service throughput, concurrency, tail-latency, or production capacity test.
- The three rows are diagnostic components, not additive independent measurements: full verification includes serialization and cryptographic verification plus validation and binding checks.
- The benchmark uses a deterministic, hard-coded Ed25519 seed solely to make the fixture repeatable. It is not a secret and must never be used as a production signing key.
- Run on an otherwise idle host, record Python version, OS, CPU, and cryptography/OpenSSL versions alongside results, and compare repeated runs on the same host. Do not establish a performance SLO from one run.
- No authority lookup, durable root CAS, database I/O, remote request, provider call, retry, or delivery is measured.

## Research conclusion

The benchmark is intended to identify whether serialization, Ed25519 verification, or the complete Python validation path dominates this narrow verifier workload. It does not demonstrate independent anti-rollback, trusted key distribution, multi-host or power-loss durability, provider semantics, remote delivery guarantees, or exactly-once effects. The prototype remains research-only and must not be wired into production dispatch on the strength of these timings.
