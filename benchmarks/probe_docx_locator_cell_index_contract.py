"""Research probe for strict DOCX table-row locator cell indices.

This is a standalone candidate contract; it does not modify production parsing.
"""
from __future__ import annotations

import hashlib
import json

MAX_CELLS = 256
MAX_TEXT_CHARS = 1_000_000


def validate_cell_metadata(cells: object) -> None:
    """Validate the ordered cell metadata emitted for one DOCX table row."""
    if not isinstance(cells, list) or len(cells) > MAX_CELLS:
        raise ValueError("DOCX locator cells must be a bounded list")
    for expected_index, cell in enumerate(cells):
        if (
            not isinstance(cell, dict)
            or set(cell) != {"cell", "text"}
            or type(cell.get("cell")) is not int
            or cell["cell"] != expected_index
            or not isinstance(cell.get("text"), str)
            or len(cell["text"]) > MAX_TEXT_CHARS
        ):
            raise ValueError("DOCX locator cell metadata is invalid")


def _worker_payload(cells: list[dict]) -> tuple[bytes, bytes]:
    source = b"research-only-docx-source"
    value = {
        "protocol_version": 2,
        "filename": "source.docx",
        "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text": "A | B",
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "parser": "python-docx",
        "parser_version": "0.2.0",
        "page_count": None,
        "source_locators": [{
            "kind": "docx_table_row",
            "table": 0,
            "row": 0,
            "cells": cells,
            "start_offset": 0,
            "end_offset": 5,
        }],
    }
    return json.dumps(value).encode("utf-8"), source


def current_worker_accepts(cells: list[dict]) -> bool:
    """Exercise the current parent-side worker response validator."""
    from humanity_os.isolated_document_parser import _validate_worker_result

    payload, source = _worker_payload(cells)
    try:
        _validate_worker_result(payload, "source.docx", source)
    except (RuntimeError, TypeError, ValueError):
        return False
    return True


def run_probe() -> dict[str, object]:
    cases = {
        "valid_integer_indices": [
            {"cell": 0, "text": "A"}, {"cell": 1, "text": "B"},
        ],
        "boolean_index": [
            {"cell": 0, "text": "A"}, {"cell": True, "text": "B"},
        ],
        "float_index": [
            {"cell": 0, "text": "A"}, {"cell": 1.0, "text": "B"},
        ],
        "string_index": [
            {"cell": 0, "text": "A"}, {"cell": "1", "text": "B"},
        ],
        "unknown_cell_field": [
            {"cell": 0, "text": "A"}, {"cell": 1, "text": "B", "extra": "ignored"},
        ],
    }
    outcomes = {}
    for name, cells in cases.items():
        try:
            validate_cell_metadata(cells)
            candidate = True
        except ValueError:
            candidate = False
        outcomes[name] = {
            "current_worker_accepts": current_worker_accepts(cells),
            "strict_candidate_accepts": candidate,
        }
    return {
        "scope": "synthetic DOCX worker-response metadata only",
        "cases": outcomes,
        "interpretation": (
            "Python equality treats True == 1 and 1.0 == 1; the current parent "
            "validator compares cell.get('cell') to enumerate index without an "
            "exact-int type check. The candidate rejects both and also requires "
            "the exact worker cell shape {cell, text}."
        ),
    }


if __name__ == "__main__":
    print(json.dumps(run_probe(), indent=2, sort_keys=True))
