"""Synthetic aggregate parent + parser-worker memory envelope probe.

Linux/stdlib only. This is not an application integration benchmark.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

MIB = 1024 * 1024


def proc_memory(pid: int) -> dict[str, int]:
    values: dict[str, int] = {}
    with open(f"/proc/{pid}/smaps_rollup", encoding="ascii") as stream:
        for line in stream:
            key, *rest = line.split()
            if key in {
                "Rss:", "Pss:", "Private_Clean:", "Private_Dirty:",
                "Shared_Clean:", "Shared_Dirty:",
            }:
                values[key[:-1].lower()] = int(rest[0]) * 1024
    return values


def wait_ready(
    proc: subprocess.Popen[str], expected_bytes: int, expected_sha256: str
) -> None:
    line = proc.stdout.readline() if proc.stdout else ""
    try:
        ready = json.loads(line)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"worker returned invalid readiness record: {line!r}") from exc
    if ready != {"ready": True, "bytes": expected_bytes, "sha256": expected_sha256}:
        raise RuntimeError(f"worker source integrity mismatch: {ready!r}")


def worker_main(path: str) -> int:
    source = Path(path).read_bytes()
    if not source:
        return 2
    print(json.dumps({
        "ready": True,
        "bytes": len(source),
        "sha256": hashlib.sha256(source).hexdigest(),
    }), flush=True)
    # Keep the full source bytes live until the parent finishes its sample.
    sys.stdin.readline()
    return 0


def run_case(strategy: str, size_mib: int, concurrency: int, chunk_kib: int) -> dict:
    size = size_mib * MIB
    chunk_size = chunk_kib * 1024
    expected = hashlib.sha256(b"x" * size).hexdigest()
    with tempfile.TemporaryDirectory(prefix="humanity-os-tree-rss-") as directory:
        source_paths = []
        chunk_collections = []
        source_values = []
        for index in range(concurrency):
            source_path = Path(directory) / f"source-{index}"
            source_paths.append(source_path)
            if strategy == "buffered-list-join":
                chunks = [
                    b"x" * min(chunk_size, size - offset)
                    for offset in range(0, size, chunk_size)
                ]
                source = b"".join(chunks)
                chunk_collections.append(chunks)
                source_values.append(source)
                source_path.write_bytes(source)
            elif strategy == "file-backed":
                with source_path.open("wb") as target:
                    remaining = size
                    while remaining:
                        block = b"x" * min(chunk_size, remaining)
                        target.write(block)
                        remaining -= len(block)
            else:
                raise ValueError(strategy)

        workers = []
        try:
            for source_path in source_paths:
                proc = subprocess.Popen(
                    [sys.executable, "-S", __file__, "--worker", str(source_path)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                )
                workers.append(proc)
                wait_ready(proc, size, expected)

            # Model the existing Base64/TEXT persistence contract in the parent.
            if strategy == "file-backed":
                source_values = [path.read_bytes() for path in source_paths]
            encoded_values = [
                base64.b64encode(source).decode("ascii") for source in source_values
            ]
            if any(
                len(source) != size or hashlib.sha256(source).hexdigest() != expected
                for source in source_values
            ):
                raise AssertionError("parent source integrity mismatch")
            expected_base64_chars = ((size + 2) // 3) * 4
            if any(len(encoded) != expected_base64_chars for encoded in encoded_values):
                raise AssertionError("base64 length mismatch")

            pids = [os.getpid(), *(proc.pid for proc in workers)]
            samples = [proc_memory(pid) for pid in pids]
            aggregate = {
                key: sum(sample.get(key, 0) for sample in samples)
                for key in (
                    "rss", "pss", "private_clean", "private_dirty",
                    "shared_clean", "shared_dirty",
                )
            }
            return {
                "strategy": strategy,
                "size_bytes_per_request": size,
                "concurrency": concurrency,
                "chunk_kib": chunk_kib,
                "temporary_source_bytes": sum(path.stat().st_size for path in source_paths),
                "processes": len(pids),
                "aggregate_bytes": aggregate,
                "per_process_bytes": samples,
                "source_sha256": expected,
                "base64_chars_total": sum(map(len, encoded_values)),
                "integrity": "passed",
                "sampling": (
                    "one synchronized point after each parser worker read and holds "
                    "its request source; parent holds every request's persistence bytes/base64"
                ),
            }
        finally:
            for proc in workers:
                if proc.stdin:
                    proc.stdin.close()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--size-mib", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--chunk-kib", type=int, default=64)
    parser.add_argument("--worker")
    args = parser.parse_args()
    if args.worker:
        return worker_main(args.worker)
    if not 1 <= args.size_mib <= 10 or not 1 <= args.concurrency <= 8:
        parser.error("size must be 1..10 MiB and concurrency 1..8")
    if not Path("/proc/self/smaps_rollup").exists():
        parser.error("Linux /proc/<pid>/smaps_rollup is required")

    results = []
    for strategy in ("buffered-list-join", "file-backed"):
        completed = subprocess.run(
            [
                sys.executable, "-S", __file__, "--case", strategy,
                "--size-mib", str(args.size_mib),
                "--concurrency", str(args.concurrency),
                "--chunk-kib", str(args.chunk_kib),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr or completed.stdout)
        results.append(json.loads(completed.stdout))
    print(json.dumps({"results": results}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    if "--case" in sys.argv:
        index = sys.argv.index("--case")
        strategy = sys.argv[index + 1]
        del sys.argv[index:index + 2]
        case_parser = argparse.ArgumentParser()
        case_parser.add_argument("--size-mib", type=int, default=8)
        case_parser.add_argument("--concurrency", type=int, default=2)
        case_parser.add_argument("--chunk-kib", type=int, default=64)
        args = case_parser.parse_args()
        print(json.dumps(run_case(
            strategy, args.size_mib, args.concurrency, args.chunk_kib
        )))
        raise SystemExit(0)
    raise SystemExit(main())
