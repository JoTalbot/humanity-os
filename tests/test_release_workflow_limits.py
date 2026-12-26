"""Regression tests for bounded GitHub Release workflow job runtimes."""

from pathlib import Path
import re


RELEASE_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"


def _job_block(workflow: str, job_name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(job_name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\\Z)",
        workflow,
    )
    assert match is not None, f"release workflow is missing the {job_name!r} job"
    return match.group(1)


def _timeout_minutes(job: str) -> int:
    match = re.search(r"(?m)^    timeout-minutes: ([0-9]+)$", job)
    assert match is not None, "release job must declare a finite job-level timeout"
    return int(match.group(1))


def test_release_validation_job_has_bounded_timeout() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    timeout = _timeout_minutes(_job_block(workflow, "validate"))

    assert timeout == 45
    assert 1 <= timeout <= 60


def test_release_publication_job_has_short_bounded_timeout() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    timeout = _timeout_minutes(_job_block(workflow, "publish"))

    assert timeout == 10
    assert 1 <= timeout <= 15
