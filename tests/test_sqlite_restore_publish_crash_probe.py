"""Crash-boundary regressions for the SQLite restore publication probe."""
from research_prototypes.sqlite_restore_publish_crash_probe import (
    CRASH_POINTS,
    run_case,
)


def test_restore_publication_crash_boundaries_preserve_a_valid_generation():
    for crash_point in CRASH_POINTS:
        result = run_case(crash_point)
        assert result["passed"], result


def test_restore_publication_completes_with_the_new_generation():
    result = run_case(None)
    assert result["passed"], result
    assert result["marker"] == "new-generation"
