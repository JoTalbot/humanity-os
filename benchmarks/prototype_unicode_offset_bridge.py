"""Research-only conversion between Python and JavaScript string offsets.

Python offsets count Unicode code points. JavaScript String offsets count UTF-16
code units. This module makes that boundary explicit for source-citation ranges.
It is intentionally independent of production code.
"""
from __future__ import annotations


def _validate_text(text: str) -> None:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if any(0xD800 <= ord(character) <= 0xDFFF for character in text):
        raise ValueError("text must not contain unpaired surrogate code points")


def _validate_offset(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")


def python_offset_to_utf16(text: str, offset: int) -> int:
    """Convert a Python code-point boundary to a JavaScript UTF-16 boundary."""
    _validate_text(text)
    _validate_offset("offset", offset)
    if not 0 <= offset <= len(text):
        raise ValueError("Python offset is outside the string")
    return sum(2 if ord(character) > 0xFFFF else 1 for character in text[:offset])


def utf16_offset_to_python(text: str, offset: int) -> int:
    """Convert a UTF-16 boundary to Python; reject a split surrogate pair."""
    _validate_text(text)
    _validate_offset("offset", offset)
    total = sum(2 if ord(character) > 0xFFFF else 1 for character in text)
    if not 0 <= offset <= total:
        raise ValueError("UTF-16 offset is outside the string")

    units = 0
    for index, character in enumerate(text):
        if units == offset:
            return index
        units += 2 if ord(character) > 0xFFFF else 1
        if units == offset:
            return index + 1
        if units > offset:
            raise ValueError("UTF-16 offset splits a surrogate pair")
    return len(text)


def python_range_to_utf16(text: str, start: int, end: int) -> dict[str, int]:
    """Convert a half-open Python range to a half-open UTF-16 range."""
    _validate_text(text)
    _validate_offset("start", start)
    _validate_offset("end", end)
    if not 0 <= start <= end <= len(text):
        raise ValueError("Python range must be ordered and within the string")
    return {
        "start_offset": python_offset_to_utf16(text, start),
        "end_offset": python_offset_to_utf16(text, end),
    }


def utf16_range_to_python(text: str, start: int, end: int) -> dict[str, int]:
    """Convert a half-open UTF-16 range to Python code-point offsets."""
    _validate_text(text)
    _validate_offset("start", start)
    _validate_offset("end", end)
    if start > end:
        raise ValueError("UTF-16 range must be ordered")
    return {
        "start_offset": utf16_offset_to_python(text, start),
        "end_offset": utf16_offset_to_python(text, end),
    }
