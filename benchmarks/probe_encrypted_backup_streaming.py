"""Measure streaming encrypted-backup resource scaling.

Research-only probe. Run from the repository root:
    python benchmarks/probe_encrypted_backup_streaming.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CHUNK_BYTES = 1024 * 1024
RESEARCH_PASSPHRASE = "research-only-not-a-user-secret"


def high_water_kib() -> int:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    except OSError:
        pass
    import resource

    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform.startswith("linux") else value / 1024)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def write_source(path: Path, size_bytes: int) -> str:
    block = bytes(range(256)) * (CHUNK_BYTES // 256)
    digest = hashlib.sha256()
    with path.open("wb") as stream:
        remaining = size_bytes
        while remaining:
            chunk = block[: min(len(block), remaining)]
            stream.write(chunk)
            digest.update(chunk)
            remaining -= len(chunk)
    return digest.hexdigest()


def worker(source: Path, encrypted: Path, restored: Path) -> dict[str, object]:
    from humanity_os.backup_encryption import decrypt_backup_file, encrypt_backup_file

    baseline_kib = high_water_kib()
    started = time.perf_counter()
    encrypt_backup_file(source, encrypted, RESEARCH_PASSPHRASE)
    encrypt_ms = (time.perf_counter() - started) * 1000

    started = time.perf_counter()
    decrypt_backup_file(encrypted, restored, RESEARCH_PASSPHRASE)
    decrypt_ms = (time.perf_counter() - started) * 1000

    source_hash = sha256_file(source)
    restored_hash = sha256_file(restored)
    peak_kib = high_water_kib()
    size_bytes = source.stat().st_size
    encrypted_bytes = encrypted.stat().st_size
    return {
        "source_bytes": size_bytes,
        "encrypted_bytes": encrypted_bytes,
        "envelope_overhead_bytes": encrypted_bytes - size_bytes,
        "round_trip_sha256_matches": source_hash == restored_hash,
        "encrypt_ms": round(encrypt_ms, 3),
        "decrypt_ms": round(decrypt_ms, 3),
        "baseline_hwm_mib": round(baseline_kib / 1024, 3),
        "peak_hwm_mib": round(peak_kib / 1024, 3),
        "peak_hwm_delta_mib": round(max(0, peak_kib - baseline_kib) / 1024, 3),
    }


def run_case(size_mib: int, repeats: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-os-encrypted-backup-probe-") as directory:
        root = Path(directory)
        source = root / "source.sqlite3"
        expected_hash = write_source(source, size_mib * 1024 * 1024)
        samples = []
        for index in range(repeats):
            encrypted = root / f"backup-{index}.hosb"
            restored = root / f"restored-{index}.sqlite3"
            command = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--worker",
                str(source),
                str(encrypted),
                str(restored),
            ]
            completed = subprocess.run(command, capture_output=True, text=True, check=False)
            if completed.returncode:
                raise RuntimeError(
                    f"worker failed for {size_mib} MiB: {completed.stderr.strip()}"
                )
            samples.append(json.loads(completed.stdout))

        encrypt_times = [item["encrypt_ms"] for item in samples]
        decrypt_times = [item["decrypt_ms"] for item in samples]
        peak_deltas = [item["peak_hwm_delta_mib"] for item in samples]
        return {
            "requested_size_mib": size_mib,
            "source_bytes": samples[0]["source_bytes"],
            "encrypted_bytes": samples[0]["encrypted_bytes"],
            "envelope_overhead_bytes": samples[0]["envelope_overhead_bytes"],
            "round_trip_sha256_matches": all(
                item["round_trip_sha256_matches"] for item in samples
            ),
            "source_sha256_matches_expected": all(
                sha256_file(root / f"restored-{index}.sqlite3") == expected_hash
                for index in range(repeats)
            ),
            "repeats": repeats,
            "encrypt_ms_p50": round(statistics.median(encrypt_times), 3),
            "decrypt_ms_p50": round(statistics.median(decrypt_times), 3),
            "encrypt_mib_per_second_p50": round(
                size_mib / max(statistics.median(encrypt_times) / 1000, 1e-9), 3
            ),
            "decrypt_mib_per_second_p50": round(
                size_mib / max(statistics.median(decrypt_times) / 1000, 1e-9), 3
            ),
            "peak_hwm_delta_mib_max": round(max(peak_deltas), 3),
            "per_run": samples,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes-mib", type=int, nargs="+", default=[4, 16, 64])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument(
        "--worker", nargs=3, metavar=("SOURCE", "ENCRYPTED", "RESTORED")
    )
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(*(Path(item) for item in args.worker)), sort_keys=True))
        return 0
    if args.repeats < 1 or any(size < 1 for size in args.sizes_mib):
        parser.error("sizes and repeats must be positive")
    results = [run_case(size, args.repeats) for size in args.sizes_mib]
    report = {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "chunk_bytes": CHUNK_BYTES,
        "repeats": args.repeats,
        "scrypt_parameters": {
            "n": 2**14, "r": 8, "p": 1, "nominal_memory_mib": 16
        },
        "results": results,
        "limits": [
            "Synthetic byte files, not representative SQLite page distributions.",
            "Measures encrypt/decrypt helpers, not full restore or temporary-disk peak.",
            "Peak RSS delta is a per-process high-water observation; it is environment-dependent.",
            "Does not measure concurrent backups, disk contention, SIGKILL residue, "
            "or secure deletion.",
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if all(
        item["round_trip_sha256_matches"] and item["source_sha256_matches_expected"]
        for item in results
    ) else 2


if __name__ == "__main__":
    raise SystemExit(main())
