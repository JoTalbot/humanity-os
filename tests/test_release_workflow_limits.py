"""Regression tests for bounded GitHub Release workflow job runtimes."""

from pathlib import Path
import re


RELEASE_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"


def _job_timeout(workflow: str, job_name: str) -> int:
    match = re.search(
        rf"(?ms)^  {re.escape(job_name)}:\\n(.*?)(?=^  [A-Za-z0-9_-]+:\\n|\\Z)",
        workflow,
    )
    assert match is not None, f"release workflow is missing the {job_name!r} job"
    timeout = re.search(r"(?m)^    timeout-minutes: ([0-9]+)\\s*$", match.group(1))
    assert timeout is not None, f"release {job_name!r} job must have a job-level timeout"
    return int(timeout.group(1))


def test_release_validation_has_a_finite_runtime_bound() -> None:
    timeout = _job_timeout(RELEASE_WORKFLOW.read_text(encoding="utf-8"), "validate")
    assert 1 <= timeout <= 45


def test_release_publication_has_a_short_runtime_bound() -> None:
    timeout = _job_timeout(RELEASE_WORKFLOW.read_text(encoding="utf-8"), "publish")
    assert 1 <= timeout <= 10
