"""Measure server RSS while concurrent clients slowly stream binary uploads.

Run from the repository root:
  python benchmarks/probe_asgi_slow_upload_residency.py --size-mib 4 --concurrency 4 --chunk-kib 64 --delay-ms 25
The real FastAPI route, Starlette Request.stream(), and Uvicorn process are used;
DocumentStore.create_binary is replaced with an integrity-checking sink.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _server(port: int, db_path: str) -> int:
    import uvicorn

    from humanity_os.app import create_app

    app = create_app(db_path, allow_unauthenticated_local=True)

    def capture(filename: str, data: bytes, declared_media_type: str, **kwargs: object) -> dict[str, object]:
        return {"accepted_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    app.state.document_store.create_binary = capture
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="error", access_log=False)
    return 0


def _rss_kib(pid: int) -> int:
    for line in Path(f"/proc/{pid}/status").read_text(encoding="ascii").splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    raise RuntimeError("VmRSS missing")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _measure(pid: int, url: str, size: int, concurrency: int, chunk_size: int, delay: float) -> dict[str, object]:
    import httpx

    baseline = _rss_kib(pid)
    samples: list[int] = []
    stop = asyncio.Event()

    async def sample() -> None:
        while not stop.is_set():
            try:
                samples.append(_rss_kib(pid))
            except FileNotFoundError:
                return
            await asyncio.sleep(0.01)

    async def send(client: httpx.AsyncClient, index: int) -> dict[str, object]:
        byte = bytes([65 + index % 26])
        digest = hashlib.sha256(byte * size).hexdigest()

        async def body():
            remaining = size
            while remaining:
                count = min(chunk_size, remaining)
                yield byte * count
                remaining -= count
                if delay:
                    await asyncio.sleep(delay)

        response = await client.post(
            "/v1/documents/file",
            params={"filename": f"slow-probe-{index}.pdf"},
            headers={"content-type": "application/pdf"},
            content=body(),
        )
        response.raise_for_status()
        result = response.json()
        if result.get("accepted_bytes") != size or result.get("sha256") != digest:
            raise RuntimeError(f"integrity mismatch for client {index}: {result}")
        return {"status": response.status_code, "bytes": size}

    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    sampler = asyncio.create_task(sample())
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(base_url=url, timeout=180, limits=limits) as client:
            results = await asyncio.gather(*(send(client, i) for i in range(concurrency)))
        elapsed = time.monotonic() - started
    finally:
        stop.set()
        await sampler
    peak = max(samples, default=baseline)
    return {
        "baseline_rss_kib": baseline, "peak_rss_kib": peak,
        "peak_delta_kib": max(0, peak - baseline), "sample_count": len(samples),
        "elapsed_seconds": round(elapsed, 3), "completed": len(results), "results": results,
    }


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--server":
        server_parser = argparse.ArgumentParser()
        server_parser.add_argument("--server", action="store_true")
        server_parser.add_argument("--port", type=int, required=True)
        server_parser.add_argument("--db-path", required=True)
        server_args = server_parser.parse_args()
        return _server(server_args.port, server_args.db_path)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mib", type=int, default=4)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--chunk-kib", type=int, default=64)
    parser.add_argument("--delay-ms", type=int, default=25)
    args = parser.parse_args()
    if min(args.size_mib, args.concurrency, args.chunk_kib) < 1 or args.delay_ms < 0:
        parser.error("sizes/concurrency/chunk must be positive and delay non-negative")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="humanity-slow-upload-") as tmp:
        db_path = str(Path(tmp) / "probe.sqlite3")
        child = subprocess.Popen(
            [sys.executable, __file__, "--server", "--port", str(port), "--db-path", db_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise RuntimeError("Uvicorn child exited before becoming ready")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                raise TimeoutError("Uvicorn server did not become ready")

            result = asyncio.run(_measure(
                child.pid, f"http://127.0.0.1:{port}", args.size_mib * 1024 * 1024,
                args.concurrency, args.chunk_kib * 1024, args.delay_ms / 1000,
            ))
            print(json.dumps({
                "server_pid": child.pid, **result,
                "size_mib_per_upload": args.size_mib, "concurrency": args.concurrency,
                "chunk_kib": args.chunk_kib, "delay_ms": args.delay_ms,
                "interpretation": "synthetic single-process Uvicorn observation; not a deployment capacity estimate",
            }, sort_keys=True))
            return 0
        finally:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
