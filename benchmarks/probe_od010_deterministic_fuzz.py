"""Deterministic differential corpus runner for the OD-010 research parsers.

Run from a repository checkout: python benchmarks/probe_od010_deterministic_fuzz.py
Requires Python and Node.js. Research-only; not a production security test.
"""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON_RUNNER = ROOT / "probe_od010_json_conformance.py"
JS_RUNNER = ROOT / "probe_od010_json_conformance.mjs"
SEED = 20261224
ACCEPTED_COUNT = 500
REJECTED_COUNT = 500


def generated_value(rng: random.Random, depth: int = 0):
    kinds = ("null", "bool", "int", "string") if depth >= 3 else (
        "null", "bool", "int", "string", "array", "object"
    )
    kind = rng.choice(kinds)
    if kind == "null":
        return None
    if kind == "bool":
        return bool(rng.randrange(2))
    if kind == "int":
        return rng.choice((0, 1, 2, 2**31 - 1, 2**53 - 1, rng.randrange(2**53)))
    if kind == "string":
        return rng.choice((
            "", "ASCII", "Привет 🌍", "line\nfeed", "tab\t",
            'quote " slash \\\\', "é", "漢字", "🙂",
        ))
    if kind == "array":
        return [generated_value(rng, depth + 1) for _ in range(rng.randrange(5))]
    keys = rng.sample(("a", "b", "z", "id", "value", "x0", "x_2"), rng.randrange(5))
    return {key: generated_value(rng, depth + 1) for key in keys}


def canonical(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True,
        separators=(",", ":"),
    )


def build_vectors() -> dict[str, list[dict[str, str]]]:
    rng = random.Random(SEED)
    accepted = []
    for index in range(ACCEPTED_COUNT):
        raw = canonical(generated_value(rng)).encode("utf-8")
        accepted.append({
            "id": f"generated-accepted-{index:03d}",
            "canonical_utf8": raw.decode("utf-8"),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })

    malformed_escape = r'{"x":"\x"}'
    lone_surrogate = r'{"x":"\ud800"}'
    try:
        json.loads(malformed_escape)
    except json.JSONDecodeError:
        pass
    else:
        raise AssertionError("malformed-escape fixture is not malformed JSON")
    decoded_surrogate = json.loads(lone_surrogate)
    if ord(decoded_surrogate["x"]) != 0xD800:
        raise AssertionError("lone-surrogate fixture does not decode to U+D800")

    invalid_bases = (
        '{"x":-1}', '{"x":-0}', '{"x":1.0}', '{"x":1e0}',
        '{"x":9007199254740992}', '{"ключ":1}', '{}{}',
        malformed_escape, lone_surrogate, '{"x":NaN}',
        '{"x":01}', '{"x":+1}', '{"x":true,}', '[1,]',
    )
    rejected = []
    for index in range(300):
        raw = invalid_bases[index % len(invalid_bases)]
        if index % 3 == 0:
            # Wrap the invalid document as a value so one third of mutations
            # exercise the same failure mode below an otherwise valid object.
            raw = '{"outer":' + raw + '}'
        rejected.append({
            "id": f"generated-rejected-{index:03d}",
            "raw_json": raw,
            "reason": "deterministic invalid-profile mutation",
        })
    invalid_bytes = ("ff", "c0af", "eda080", "7b2278223aff7d", "f5808080")
    for index in range(100):
        rejected.append({
            "id": f"generated-invalid-utf8-{index:03d}",
            "raw_utf8_hex": rng.choice(invalid_bytes),
            "reason": "invalid UTF-8",
        })
    for index in range(100):
        key = f"key{index}"
        raw = (
            f'{{"{key}":1,"{key}":2}}'
            if index % 2 == 0
            else f'{{"outer":{{"{key}":1,"{key}":2}}}}'
        )
        rejected.append({
            "id": f"generated-duplicate-{index:03d}",
            "raw_json": raw,
            "reason": "duplicate key",
        })
    return {"accepted": accepted, "rejected": rejected}


def main() -> int:
    if shutil.which("node") is None:
        raise SystemExit("Node.js is required; no result claimed")
    if not PYTHON_RUNNER.is_file() or not JS_RUNNER.is_file():
        raise SystemExit("Run from a checkout containing both OD-010 runners")
    vectors = build_vectors()
    with tempfile.TemporaryDirectory(prefix="od010-fuzz-") as temporary:
        target = Path(temporary)
        shutil.copy2(PYTHON_RUNNER, target / PYTHON_RUNNER.name)
        shutil.copy2(JS_RUNNER, target / JS_RUNNER.name)
        (target / "od010_json_conformance_vectors.json").write_text(
            json.dumps(vectors, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        python_result = subprocess.run(
            [sys.executable, str(target / PYTHON_RUNNER.name)], cwd=target,
            check=True, capture_output=True, text=True,
        )
        node_result = subprocess.run(
            ["node", str(target / JS_RUNNER.name)], cwd=target,
            check=True, capture_output=True, text=True,
        )
    expected = (
        f"PASS accepted={ACCEPTED_COUNT} rejected={REJECTED_COUNT} "
        f"total={ACCEPTED_COUNT + REJECTED_COUNT}"
    )
    for runtime, output in (("Python", python_result.stdout), ("JavaScript", node_result.stdout)):
        if expected not in output:
            raise AssertionError(
                f"{runtime} runner did not report expected counts: {output[-500:]}"
            )
        print(f"{runtime}: {expected}")
    print(
        f"PASS deterministic differential corpus seed={SEED}; both independent "
        f"parsers accepted/rejected the same {ACCEPTED_COUNT + REJECTED_COUNT} cases"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
