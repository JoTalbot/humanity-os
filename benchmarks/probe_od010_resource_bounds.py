"""Measure resource boundaries of the OD-010 research parsers.

Run from a repository checkout:
    python benchmarks/probe_od010_resource_bounds.py

This is a standalone research probe, not a production capacity test.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON_RUNNER = ROOT / "probe_od010_json_conformance.py"
JS_RUNNER = ROOT / "probe_od010_json_conformance.mjs"
DEPTHS = (64, 256, 1024, 2048, 4096)
PAYLOAD_BYTES = (64 * 1024, 256 * 1024, 1024 * 1024, 4 * 1024 * 1024)


def accepted_vector(raw_json: str, case_id: str) -> dict[str, object]:
    raw = raw_json.encode("utf-8")
    return {
        "id": case_id,
        "canonical_utf8": raw_json,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def make_vectors(raw_json: str, case_id: str) -> str:
    return json.dumps(
        {
            "protocol": "humanity-json-c14n/0.1-research",
            "accepted": [accepted_vector(raw_json, case_id)],
            "rejected": [],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def run_case(runtime: str, runner: Path, raw_json: str, case_id: str) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="od010-resource-") as temporary:
        target = Path(temporary)
        runner_copy = target / runner.name
        shutil.copy2(runner, runner_copy)
        (target / "od010_json_conformance_vectors.json").write_text(
            make_vectors(raw_json, case_id), encoding="utf-8"
        )
        command = (
            [sys.executable, str(runner_copy)]
            if runtime == "python"
            else ["node", str(runner_copy)]
        )
        started = time.perf_counter()
        try:
            result = subprocess.run(
                command,
                cwd=target,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            return {
                "runtime": runtime,
                "case": case_id,
                "accepted": result.returncode == 0,
                "elapsed_ms": round(elapsed_ms, 2),
                "failure_tail": (
                    (result.stderr or result.stdout)[-240:]
                    if result.returncode != 0
                    else None
                ),
            }
        except subprocess.TimeoutExpired:
            return {
                "runtime": runtime,
                "case": case_id,
                "accepted": False,
                "elapsed_ms": 30000,
                "failure_tail": "timeout after 30 seconds",
            }


def main() -> int:
    if shutil.which("node") is None:
        raise SystemExit("Node.js is required; no result claimed")
    if not PYTHON_RUNNER.is_file() or not JS_RUNNER.is_file():
        raise SystemExit("Run from a checkout containing both OD-010 runners")

    results = []
    for depth in DEPTHS:
        raw = "[" * depth + "0" + "]" * depth
        case_id = f"nested-array-depth-{depth}"
        results.extend(
            (
                run_case("python", PYTHON_RUNNER, raw, case_id),
                run_case("javascript", JS_RUNNER, raw, case_id),
            )
        )

    for size in PAYLOAD_BYTES:
        raw = json.dumps(
            {"payload": "x" * size},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        case_id = f"string-payload-{size}-bytes"
        results.extend(
            (
                run_case("python", PYTHON_RUNNER, raw, case_id),
                run_case("javascript", JS_RUNNER, raw, case_id),
            )
        )

    for result in results:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    accepted = sum(bool(result["accepted"]) for result in results)
    print(
        f"SUMMARY accepted={accepted} rejected_or_failed={len(results)-accepted} "
        f"total={len(results)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
