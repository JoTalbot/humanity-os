"""Measure the real ASGI upload route's body-buffering peak over loopback HTTP.

The parser/persistence method is replaced with a small sink. The FastAPI route,
Starlette Request.stream(), Uvicorn server process, and HTTP transport remain real.
Run from the repository root:
  python benchmarks/probe_asgi_upload_body_buffering.py --size-mib 10 --concurrency 4
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import math
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from statistics import median
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _server(args: argparse.Namespace) -> int:
    from humanity_os.app import create_app
    import uvicorn

    app = create_app(args.db_path, allow_unauthenticated_local=True)
    retained_text: list[str] = []

    def capture(
        filename: str,
        data: bytes,
        declared_media_type: str,
        *,
        ocr_enabled: bool = False,
        workspace_id: str | None = None,
        actor_id: str | None = None,
    ) -> dict[str, object]:
        digest = hashlib.sha256(data).hexdigest()
        encoded = base64.b64encode(data).decode("ascii")
        retained_text.append(encoded)
        return {
            "filename": filename,
            "accepted_bytes": len(data),
            "sha256": digest,
            "encoded_chars": len(encoded),
        }

    app.state.document_store.create_binary = capture
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        log_level="error",
        access_log=False,
    )
    return 0


class ChunkedBody:
    def __init__(self, payload: bytes, chunk_size: int) -> None:
        self.payload = payload
        self.chunk_size = chunk_size

    async def __aiter__(self):
        for offset in range(0, len(self.payload), self.chunk_size):
            yield self.payload[offset : offset + self.chunk_size]
            await asyncio.sleep(0)


def _memory_kib(pid: int, field: str) -> int:
    status = Path(f"/proc/{pid}/status").read_text(encoding="ascii")
    for line in status.splitlines():
        if line.startswith(field + ":"):
            return int(line.split()[1])
    raise RuntimeError(f"{field} missing from /proc/{pid}/status")


async def _send_uploads(
    base_url: str,
    size_bytes: int,
    concurrency: int,
    chunk_bytes: int,
) -> list[dict[str, object]]:
    import httpx

    async def send(client: httpx.AsyncClient, index: int) -> dict[str, object]:
        payload = bytes([65 + index]) * size_bytes
        response = await client.post(
            "/v1/documents/file",
            params={"filename": f"probe-{index}.pdf"},
            headers={"content-type": "application/pdf"},
            content=ChunkedBody(payload, chunk_bytes),
        )
        response.raise_for_status()
        result = response.json()
        expected = hashlib.sha256(payload).hexdigest()
        if result.get("accepted_bytes") != size_bytes or result.get("sha256") != expected:
            raise RuntimeError("server-side byte count or SHA-256 mismatch")
        if result.get("encoded_chars") != ((size_bytes + 2) // 3) * 4:
            raise RuntimeError("server-side base64 length mismatch")
        return result

    async with httpx.AsyncClient(base_url=base_url, timeout=120) as client:
        return await asyncio.gather(
            *(send(client, index) for index in range(concurrency))
        )


def _run_once(args: argparse.Namespace) -> dict[str, object]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="humanity-asgi-upload-") as directory:
        db_path = str(Path(directory) / "probe.sqlite3")
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--server",
            "--db-path",
            db_path,
            "--port",
            str(port),
        ]
        server = subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        base_url = f"http://127.0.0.1:{port}"
        try:
            ready = False
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError("Uvicorn probe server exited during startup")
                try:
                    with urlopen(base_url + "/health", timeout=1) as response:
                        ready = response.status == 200
                except Exception:
                    time.sleep(0.1)
                if ready:
                    break
            if not ready:
                raise RuntimeError("Uvicorn probe server did not become ready")
            baseline_kib = _memory_kib(server.pid, "VmHWM")
            results = asyncio.run(
                _send_uploads(
                    base_url,
                    args.size_mib * 1024 * 1024,
                    args.concurrency,
                    args.chunk_kib * 1024,
                )
            )
            peak_kib = _memory_kib(server.pid, "VmHWM")
            current_kib = _memory_kib(server.pid, "VmRSS")
            return {
                "baseline_hwm_mib": round(baseline_kib / 1024, 2),
                "peak_hwm_mib": round(peak_kib / 1024, 2),
                "hwm_delta_mib": round(max(0, peak_kib - baseline_kib) / 1024, 2),
                "current_rss_mib": round(current_kib / 1024, 2),
                "accepted_uploads": len(results),
                "retained_base64_chars": sum(
                    int(item["encoded_chars"]) for item in results
                ),
                "integrity": "PASS",
            }
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mib", type=int, default=10)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--chunk-kib", type=int, default=64)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--server", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--db-path", default="")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.server:
        if not args.db_path or not 1 <= args.port <= 65535:
            parser.error("server mode requires --db-path and a valid --port")
        return _server(args)
    if not 1 <= args.size_mib <= 10:
        parser.error("--size-mib must be between 1 and 10")
    if not 1 <= args.concurrency <= 8:
        parser.error("--concurrency must be between 1 and 8")
    if not 16 <= args.chunk_kib <= 1024:
        parser.error("--chunk-kib must be between 16 and 1024")
    if not 1 <= args.repetitions <= 10:
        parser.error("--repetitions must be between 1 and 10")

    samples = [_run_once(args) for _ in range(args.repetitions)]
    deltas = sorted(float(item["hwm_delta_mib"]) for item in samples)
    p95 = deltas[max(0, math.ceil(0.95 * len(deltas)) - 1)]
    print(json.dumps({
        "size_mib_each": args.size_mib,
        "concurrency": args.concurrency,
        "chunk_kib": args.chunk_kib,
        "repetitions": args.repetitions,
        "server_hwm_delta_mib_median": round(median(deltas), 2),
        "server_hwm_delta_mib_p95": round(p95, 2),
        "samples": samples,
        "integrity": "PASS" if all(x["integrity"] == "PASS" for x in samples) else "FAIL",
        "scope": "Uvicorn + FastAPI ASGI route; parser and persistence replaced by sink",
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
