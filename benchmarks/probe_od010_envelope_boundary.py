"""Demonstrate the boundary between OD-010 JSON profile parsing and envelope validation.

Run from a full checkout:
    python benchmarks/probe_od010_envelope_boundary.py

Research-only: this probe documents parser behavior; it does not validate a protocol.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON_RUNNER = ROOT / "probe_od010_json_conformance.py"
JS_RUNNER = ROOT / "probe_od010_json_conformance.mjs"

# These values are syntactically valid under the restricted JSON profile but
# are not valid OD-010 envelope objects. The current runners are canonical
# JSON profile parsers, not envelope-schema validators.
BOUNDARY_VALUES = (
    "null",
    "true",
    "0",
    '"scalar"',
    "[]",
    '{"unexpected":true}',
)


def vectors_document() -> dict[str, list[dict[str, str]]]:
    accepted = []
    for index, raw_text in enumerate(BOUNDARY_VALUES):
        raw = raw_text.encode("utf-8")
        accepted.append({
            "id": f"non-envelope-root-{index}",
            "canonical_utf8": raw_text,
            "sha256": hashlib.sha256(raw).hexdigest(),
        })
    return {"accepted": accepted, "rejected": []}


def run(runtime: str, runner: Path, target: Path) -> str:
    command = (
        ["python", str(runner)]
        if runtime == "python"
        else ["node", str(runner)]
    )
    result = subprocess.run(
        command, cwd=target, capture_output=True, text=True, timeout=30, check=False
    )
    if result.returncode:
        raise RuntimeError(
            f"{runtime} runner failed ({result.returncode}): "
            f"{(result.stderr or result.stdout)[-1000:]}"
        )
    return result.stdout


def main() -> int:
    if shutil.which("node") is None:
        raise SystemExit("Node.js is required; no result claimed")
    if not PYTHON_RUNNER.is_file() or not JS_RUNNER.is_file():
        raise SystemExit("Run from a checkout containing both OD-010 runners")

    with tempfile.TemporaryDirectory(prefix="od010-envelope-boundary-") as temporary:
        target = Path(temporary)
        shutil.copy2(PYTHON_RUNNER, target / PYTHON_RUNNER.name)
        shutil.copy2(JS_RUNNER, target / JS_RUNNER.name)
        (target / "od010_json_conformance_vectors.json").write_text(
            json.dumps(vectors_document(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        outputs = {
            "Python": run("python", target / PYTHON_RUNNER.name, target),
            "JavaScript": run("javascript", target / JS_RUNNER.name, target),
        }

    expected = f"PASS accepted={len(BOUNDARY_VALUES)} rejected=0 total={len(BOUNDARY_VALUES)}"
    for runtime, output in outputs.items():
        if expected not in output:
            raise AssertionError(f"{runtime} did not accept all profile-only roots: {output}")
        print(f"{runtime}: {expected}")
    print(
        "CONFIRMED: both research parsers accept non-object roots and unknown-key "
        "objects; envelope-schema validation is a separate, currently absent layer."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
