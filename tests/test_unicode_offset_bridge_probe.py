"""Focused regressions for the research-only Unicode offset bridge."""
from __future__ import annotations

import runpy
from pathlib import Path

import pytest


def _probe():
    path = (
        Path(__file__).resolve().parents[1]
        / "benchmarks"
        / "prototype_unicode_offset_bridge.py"
    )
    return runpy.run_path(str(path))


def test_astral_character_shifts_javascript_offsets_by_one() -> None:
    probe = _probe()
    text = "A😀Б"
    convert = probe["python_range_to_utf16"]
    assert convert(text, 0, 1) == {"start_offset": 0, "end_offset": 1}
    assert convert(text, 1, 2) == {"start_offset": 1, "end_offset": 3}
    assert convert(text, 2, 3) == {"start_offset": 3, "end_offset": 4}


def test_round_trip_python_and_utf16_ranges_with_mixed_unicode() -> None:
    probe = _probe()
    text = "Київ e\u0301 👩‍👩‍👧‍👦 end"
    forward = probe["python_range_to_utf16"]
    reverse = probe["utf16_range_to_python"]
    for start in range(len(text) + 1):
        for end in range(start, len(text) + 1):
            encoded = forward(text, start, end)
            assert reverse(text, encoded["start_offset"], encoded["end_offset"]) == {
                "start_offset": start,
                "end_offset": end,
            }


def test_rejects_utf16_boundary_inside_surrogate_pair() -> None:
    probe = _probe()
    reverse = probe["utf16_offset_to_python"]
    with pytest.raises(ValueError, match="surrogate pair"):
        reverse("x😀y", 2)


def test_combining_marks_and_zwj_sequences_are_not_grapheme_offsets() -> None:
    probe = _probe()
    text = "e\u0301👩‍💻"
    convert = probe["python_range_to_utf16"]
    # Combining mark and each code point in the ZWJ sequence remain distinct.
    assert convert(text, 0, 2) == {"start_offset": 0, "end_offset": 2}
    assert convert(text, 2, len(text)) == {"start_offset": 2, "end_offset": 7}


def test_rejects_boolean_and_out_of_range_offsets() -> None:
    probe = _probe()
    forward = probe["python_offset_to_utf16"]
    reverse = probe["utf16_offset_to_python"]
    with pytest.raises(TypeError):
        forward("abc", True)
    with pytest.raises(ValueError):
        forward("abc", 4)
    with pytest.raises(ValueError, match="unpaired surrogate"):
        forward("\ud800", 0)
    with pytest.raises(TypeError):
        reverse("abc", False)
    with pytest.raises(ValueError):
        reverse("abc", 4)
    with pytest.raises(ValueError):
        probe["python_range_to_utf16"]("abc", 2, 1)
