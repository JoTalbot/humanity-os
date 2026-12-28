"""Execute the isolated Memory cursor-scope probe as part of pytest CI."""
from __future__ import annotations

import runpy
from pathlib import Path


def test_memory_cursor_filter_binding_probe_reproduces_both_mismatches() -> None:
    probe = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "probe_memory_cursor_filter_binding.py"
    )
    namespace = runpy.run_path(str(probe), run_name="memory_cursor_filter_binding_probe")
    assert namespace["main"]() == 0
