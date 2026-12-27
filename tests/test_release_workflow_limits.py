"""Regression tests for bounded GitHub Release workflow job runtimes."""

import re
from pathlib import Path

import pytest
from workflow_job_timeouts import workflow_job_timeouts

RELEASE_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"


def _release_job_timeouts(workflow: str) -> dict[str, int]:
    """Parse Release YAML and return every job timeout, failing closed on invalid structure."""
    return workflow_job_timeouts(workflow, "Release")


def test_every_release_job_has_a_finite_bounded_runtime() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    timeouts = _release_job_timeouts(workflow)

    assert timeouts
    for job_name, timeout in timeouts.items():
        assert 1 <= timeout <= 45, (
            f"Release job {job_name!r} timeout must be between 1 and 45 minutes; "
            f"got {timeout}"
        )


def test_release_publication_keeps_its_short_runtime_bound() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    timeouts = _release_job_timeouts(workflow)
    assert timeouts["publish"] <= 10


def test_release_timeout_guard_rejects_missing_job_timeout() -> None:
    workflow = "jobs:\n  validate:\n    runs-on: ubuntu-latest\n"
    with pytest.raises(AssertionError, match="validate"):
        _release_job_timeouts(workflow)


def test_release_timeout_guard_rejects_non_integer_and_boolean_timeouts() -> None:
    for timeout in ("unlimited", "true"):
        workflow = f"jobs:\n  validate:\n    timeout-minutes: {timeout}\n"
        with pytest.raises(AssertionError, match="validate"):
            _release_job_timeouts(workflow)


def test_release_timeout_guard_rejects_malformed_yaml_and_duplicate_job_keys() -> None:
    with pytest.raises(AssertionError, match="valid YAML"):
        _release_job_timeouts("jobs: [unclosed")

    duplicate_jobs = (
        "jobs:\n"
        "  validate:\n"
        "    timeout-minutes: 45\n"
        "  validate:\n"
        "    timeout-minutes: 30\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _release_job_timeouts(duplicate_jobs)


def test_release_timeout_guard_checks_all_jobs_independently() -> None:
    workflow = (
        "jobs:\n"
        "  validate:\n"
        "    timeout-minutes: 45\n"
        "  publish:\n"
        "    timeout-minutes: 10\n"
    )
    assert _release_job_timeouts(workflow) == {"validate": 45, "publish": 10}


def _job_timeout(workflow: str, job_name: str) -> int:
    match = re.search(
        rf"(?ms)^  {re.escape(job_name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)",
        workflow,
    )
    assert match is not None, f"release workflow is missing the {job_name!r} job"
    timeout = re.search(r"(?m)^    timeout-minutes: ([0-9]+)\s*$", match.group(1))
    assert timeout is not None, f"release {job_name!r} job must have a job-level timeout"
    return int(timeout.group(1))


def test_release_validation_has_a_finite_runtime_bound() -> None:
    timeout = _job_timeout(RELEASE_WORKFLOW.read_text(encoding="utf-8"), "validate")
    assert 1 <= timeout <= 45


def test_release_publication_has_a_short_runtime_bound() -> None:
    timeout = _job_timeout(RELEASE_WORKFLOW.read_text(encoding="utf-8"), "publish")
    assert 1 <= timeout <= 10


def test_release_timeout_guard_rejects_non_string_and_empty_job_identifiers() -> None:
    for job_key in ("7", "''"):
        workflow = (
            "jobs:\n"
            f"  {job_key}:\n"
            "    timeout-minutes: 10\n"
        )
        with pytest.raises(AssertionError, match="non-empty strings"):
            _release_job_timeouts(workflow)


def test_release_timeout_guard_rejects_unhashable_mapping_keys() -> None:
    workflow = (
        "jobs:\n"
        "  validate:\n"
        "    timeout-minutes: 10\n"
        "  ? [nested, key]\n"
        "  : invalid\n"
    )
    with pytest.raises(AssertionError, match="unhashable mapping keys"):
        _release_job_timeouts(workflow)



def test_release_timeout_guard_rejects_nested_unhashable_mapping_keys() -> None:
    workflow = (
        "jobs:\\n"
        "  validate:\\n"
        "    timeout-minutes: 10\\n"
        "    env:\\n"
        "      ? [nested, key]\\n"
        "      : invalid\\n"
    )
    with pytest.raises(AssertionError, match="unhashable mapping keys"):
        _release_job_timeouts(workflow)
