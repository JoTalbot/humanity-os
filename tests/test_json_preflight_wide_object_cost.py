"""Focused correctness tests for the wide-object research benchmark."""
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
PATH=ROOT/"benchmarks"/"probe_json_preflight_wide_object_cost.py"
SPEC=importlib.util.spec_from_file_location("json_preflight_wide_cost",PATH)
assert SPEC and SPEC.loader
PROBE=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)
@pytest.mark.parametrize(("mode","expected"),[("unique",True),("duplicate-first",False),("duplicate-last",False)])
def test_python_wide_object_acceptance(mode,expected):
    raw=PROBE.build_raw(64,mode)
    try: PROBE.parse_python(raw);accepted=True
    except ValueError: accepted=False
    assert accepted is expected
@pytest.mark.parametrize(("mode","expected"),[("unique",True),("duplicate-first",False),("duplicate-last",False)])
def test_node_wide_object_acceptance(mode,expected):
    if not shutil.which("node"): pytest.skip("Node.js unavailable")
    raw=PROBE.build_raw(64,mode)
    result=subprocess.run(["node",str(ROOT/"scripts"/"probe_json_preflight_wide_object_cost.mjs")],
        input=raw,capture_output=True,text=True,encoding="utf-8",check=True,timeout=10)
    assert json.loads(result.stdout)["accepted"] is expected
def test_generated_fixture_respects_one_mib_ceiling():
    raw=PROBE.build_raw(25000,"duplicate-last")
    assert len(raw.encode("utf-8"))<=PROBE.MAX_BYTES
def test_builder_rejects_invalid_size_and_mode():
    with pytest.raises(ValueError): PROBE.build_raw(40001,"unique")
    with pytest.raises(ValueError): PROBE.build_raw(10,"other")
