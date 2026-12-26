"""Compare summed worker RSS with proportional-set-size attribution.

Linux-only synthetic probe. It maps the same file into independent workers,
then adds private allocations so RSS double-counting is observable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import mmap
import multiprocessing as mp
import os
import statistics
import tempfile
from pathlib import Path

MIB = 1024 * 1024
FIELDS = ("Rss", "Pss", "Private_Clean", "Private_Dirty", "Shared_Clean", "Shared_Dirty")


def _rollup(pid: int) -> dict[str, int]:
    values: dict[str, int] = {}
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text(encoding="ascii").splitlines():
        key, sep, rest = line.partition(":")
        if sep and key in FIELDS:
            values[key] = int(rest.strip().split()[0])
    missing = set(FIELDS) - values.keys()
    if missing:
        raise RuntimeError(f"smaps_rollup fields unavailable for PID {pid}: {sorted(missing)}")
    return values


def _worker(path: str, private_mib: int, ready, release) -> None:
    pid = os.getpid()
    baseline = _rollup(pid)
    with open(path, "rb") as source:
        mapped = mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ)
    digest = hashlib.sha256(mapped).hexdigest()
    private = bytearray(private_mib * MIB)
    page = mmap.PAGESIZE
    for offset in range(0, len(private), page):
        private[offset] = 1
    ready.put({"pid": pid, "baseline_kib": baseline, "digest": digest})
    if not release.wait(timeout=90):
        raise TimeoutError("parent did not release workers")
    mapped.close()
    del private


def _sample(args: argparse.Namespace) -> dict[str, object]:
    ctx = mp.get_context("spawn")
    ready = ctx.Queue()
    release = ctx.Event()
    with tempfile.NamedTemporaryFile(prefix="rss-pss-", delete=False) as source:
        path = source.name
        block = b"humanity-os-shared-page-" * 4096
        remaining = args.shared_mib * MIB
        while remaining:
            chunk = block[: min(len(block), remaining)]
            source.write(chunk)
            remaining -= len(chunk)
        source.flush()
        os.fsync(source.fileno())
    expected_digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    workers = [
        ctx.Process(target=_worker, args=(path, args.private_mib, ready, release))
        for _ in range(args.worker_processes)
    ]
    try:
        for worker in workers:
            worker.start()
        snapshots = [ready.get(timeout=90) for _ in workers]
        if any(row["digest"] != expected_digest for row in snapshots):
            raise AssertionError("shared mapping SHA-256 mismatch")
        after = [_rollup(row["pid"]) for row in snapshots]
        baseline_rss = sum(row["baseline_kib"]["Rss"] for row in snapshots)
        baseline_pss = sum(row["baseline_kib"]["Pss"] for row in snapshots)
        rss = sum(row["Rss"] for row in after)
        pss = sum(row["Pss"] for row in after)
        shared = sum(row["Shared_Clean"] + row["Shared_Dirty"] for row in after)
        private = sum(row["Private_Clean"] + row["Private_Dirty"] for row in after)
        release.set()
        for worker in workers:
            worker.join(timeout=30)
        failures = [worker.exitcode for worker in workers if worker.exitcode != 0]
        if failures:
            raise RuntimeError(f"worker exit codes: {failures}")
        rss_delta = max(0, rss - baseline_rss)
        pss_delta = max(0, pss - baseline_pss)
        return {
            "worker_processes": args.worker_processes,
            "shared_file_mib": args.shared_mib,
            "private_mib_per_worker": args.private_mib,
            "sum_worker_rss_mib": round(rss / 1024, 2),
            "sum_worker_pss_mib": round(pss / 1024, 2),
            "sum_worker_rss_delta_mib": round(rss_delta / 1024, 2),
            "sum_worker_pss_delta_mib": round(pss_delta / 1024, 2),
            "rss_minus_pss_mib": round((rss - pss) / 1024, 2),
            "rss_to_pss_ratio": round(rss / pss, 3) if pss else None,
            "summed_shared_mapping_kib": shared,
            "summed_private_kib": private,
            "integrity": "verified",
        }
    finally:
        release.set()
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
            worker.join(timeout=5)
        ready.close()
        ready.join_thread()
        Path(path).unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shared-mib", type=int, default=16)
    parser.add_argument("--private-mib", type=int, default=4)
    parser.add_argument("--worker-processes", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if min(args.shared_mib, args.private_mib, args.worker_processes, args.repeats) < 1:
        parser.error("all values must be positive")
    if args.worker_processes > 8 or args.shared_mib * args.worker_processes > 256:
        parser.error("worker count is capped at 8 and aggregate shared mapping at 256 MiB")
    if not Path("/proc/self/smaps_rollup").exists():
        parser.error("Linux /proc/<pid>/smaps_rollup is required")
    samples = [_sample(args) for _ in range(args.repeats)]
    rss = [row["sum_worker_rss_delta_mib"] for row in samples]
    pss = [row["sum_worker_pss_delta_mib"] for row in samples]
    print(json.dumps({
        "benchmark": "synthetic-shared-mapping-rss-vs-pss",
        "python": os.sys.version.split()[0],
        "measurement": "sum per-worker smaps_rollup RSS and PSS while identical file-backed pages and private buffers are resident",
        "rss_semantics": "RSS counts each mapped shared page in every process; PSS apportions shared pages among mappings",
        "median_sum_worker_rss_delta_mib": statistics.median(rss),
        "median_sum_worker_pss_delta_mib": statistics.median(pss),
        "samples": samples,
        "limitations": [
            "synthetic mmap and private bytearray allocations, not ASGI, parser, SQLite, or production traffic",
            "PSS is proportional accounting from smaps_rollup, not a cgroup or whole-machine memory total",
            "baseline subtraction is approximate and process startup/import overhead varies",
            "parent process, unmapped page cache, kernel memory, and other service processes are excluded",
            "sampling is a point-in-time snapshot; it is not a synchronized process-tree peak",
        ],
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
