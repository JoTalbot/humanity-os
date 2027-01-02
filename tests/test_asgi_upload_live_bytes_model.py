from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "benchmarks" / "model_asgi_upload_live_bytes.py"
SPEC = importlib.util.spec_from_file_location("asgi_upload_live_bytes", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_ten_mib_model_accounts_for_join_and_base64_live_copies():
    result = MODULE.estimate_live_representations(10 * 1024 * 1024, 64 * 1024)
    assert result["chunk_count_if_chunks_at_most_assumed_max"] == 160
    assert result["base64_characters"] == 13_981_016
    assert result["join_phase_payload_bytes"] == 20 * 1024 * 1024
    assert result["base64_phase_payload_bytes"] == 48_933_552
    assert result["modeled_peak_payload_bytes"] == 48_933_552


@pytest.mark.parametrize("source_bytes,chunk_bytes", [(0, 1), (-1, 1), (1, 0), (1, -1), (True, 1), (1, False)])
def test_model_rejects_invalid_or_boolean_inputs(source_bytes, chunk_bytes):
    with pytest.raises(ValueError):
        MODULE.estimate_live_representations(source_bytes, chunk_bytes)


def test_partial_final_chunk_is_counted_conditionally():
    result = MODULE.estimate_live_representations(65_537, 65_536)
    assert result["chunk_count_if_chunks_at_most_assumed_max"] == 2
