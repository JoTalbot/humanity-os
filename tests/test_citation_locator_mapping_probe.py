"""Focused tests for the research-only citation locator mapping prototype."""
from __future__ import annotations

import hashlib
import runpy
from pathlib import Path


def _probe():
    path = Path(__file__).resolve().parents[1] / "benchmarks" / "prototype_citation_locator_mapping.py"
    return runpy.run_path(str(path))


def test_maps_all_intersections_and_clips_to_chunk() -> None:
    probe = _probe()
    digest = hashlib.sha256(b"source").hexdigest()
    locators = [
        {"kind": "pdf_page", "page": 1, "start_offset": 0, "end_offset": 10},
        {"kind": "pdf_page", "page": 2, "start_offset": 10, "end_offset": 20},
        {"kind": "pdf_page", "page": 3, "start_offset": 20, "end_offset": 30},
    ]
    result = probe["map_chunk_to_source_locators"](
        source_sha256=digest, source_text_length=30,
        chunk_start=8, chunk_end=22, locators=locators,
    )
    assert [item["locator"]["page"] for item in result["matches"]] == [1, 2, 3]
    assert [(item["intersection_start"], item["intersection_end"])
            for item in result["matches"]] == [(8, 10), (10, 20), (20, 22)]
    assert result["source_sha256"] == digest


def test_half_open_boundary_does_not_match_adjacent_locator() -> None:
    probe = _probe()
    digest = hashlib.sha256(b"x").hexdigest()
    result = probe["map_chunk_to_source_locators"](
        source_sha256=digest, source_text_length=20,
        chunk_start=10, chunk_end=15,
        locators=[
            {"kind": "paragraph", "index": 0, "start_offset": 0, "end_offset": 10},
            {"kind": "paragraph", "index": 1, "start_offset": 15, "end_offset": 20},
        ],
    )
    assert result["matches"] == []


def test_preserves_docx_table_metadata_and_overlapping_locators() -> None:
    probe = _probe()
    digest = hashlib.sha256(b"table").hexdigest()
    locator = {
        "kind": "docx_table_row", "table": 2, "row": 4, "cell_count": 3,
        "start_offset": 3, "end_offset": 12,
    }
    result = probe["map_chunk_to_source_locators"](
        source_sha256=digest, source_text_length=20,
        chunk_start=5, chunk_end=9, locators=[locator, {
            "kind": "docx_paragraph", "paragraph": 7,
            "start_offset": 4, "end_offset": 10,
        }],
    )
    assert [item["locator"]["kind"] for item in result["matches"]] == [
        "docx_table_row", "docx_paragraph"
    ]
    assert result["matches"][0]["locator"]["table"] == 2


def test_rejects_boolean_offsets_and_invalid_ranges() -> None:
    probe = _probe()
    digest = hashlib.sha256(b"x").hexdigest()
    mapper = probe["map_chunk_to_source_locators"]
    import pytest

    with pytest.raises(TypeError):
        mapper(source_sha256=digest, source_text_length=True,
               chunk_start=0, chunk_end=1, locators=[])
    with pytest.raises(ValueError):
        mapper(source_sha256=digest, source_text_length=10,
               chunk_start=0, chunk_end=11, locators=[])
    with pytest.raises(TypeError):
        mapper(source_sha256=digest, source_text_length=10,
               chunk_start=0, chunk_end=5,
               locators=[{"start_offset": False, "end_offset": 5}])
    with pytest.raises(ValueError):
        mapper(source_sha256=digest, source_text_length=10,
               chunk_start=0, chunk_end=5,
               locators=[{"start_offset": 4, "end_offset": 4}])


def test_result_digest_is_stable() -> None:
    probe = _probe()
    digest = hashlib.sha256(b"x").hexdigest()
    args = {
        "source_sha256": digest,
        "source_text_length": 10,
        "chunk_start": 1,
        "chunk_end": 9,
        "locators": [
            {"kind": "pdf_page", "page": 1, "start_offset": 0, "end_offset": 10}
        ],
    }
    result = probe["map_chunk_to_source_locators"](**args)
    assert probe["canonical_result_sha256"](result) == probe["canonical_result_sha256"](
        probe["map_chunk_to_source_locators"](**args)
    )
