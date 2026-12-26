"""Regression guard for bounded GitHub Actions CI job runtimes."""

from pathlib import Path

import re


CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


def _ci_job_timeouts(workflow: str) -> dict[str, int]:
    """Return every CI job timeout, failing closed on missing or malformed values."""
    jobs_header = re.search(r"(?m)^jobs:\\s*$", workflow)
    assert jobs_header is not None, "CI workflow must define jobs"
    jobs_section = workflow[jobs_header.end() :]
    headers = list(re.finditer(r"(?m)^  ([A-Za-z0-9_-]+):\\s*$", jobs_section))
    assert headers, "CI workflow must define at least one job"

    timeouts: dict[str, int] = {}
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(jobs_section)
        job_name = header.group(1)
        job_body = jobs_section[header.end() : end]
        timeout = re.search(r"(?m)^    timeout-minutes: ([0-9]+)\\s*$", job_body)
        assert timeout is not None, f"CI job {job_name!r} must have a job-level timeout"
        timeouts[job_name] = int(timeout.group(1))
    return timeouts


def test_every_ci_job_has_a_finite_bounded_runtime() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    timeouts = _ci_job_timeouts(workflow)

    assert timeouts
    for job_name, timeout in timeouts.items():
        assert 1 <= timeout <= 30, (
            f"CI job {job_name!r} timeout must be between 1 and 30 minutes; "
            f"got {timeout}"
        )


def test_ci_timeout_guard_fails_closed_on_missing_job_timeout() -> None:
    workflow = "jobs:\\n  quality:\\n    runs-on: ubuntu-latest\\n"
    try:
        _ci_job_timeouts(workflow)
    except AssertionError as error:
        assert "quality" in str(error)
    else:
        raise AssertionError("an unbounded CI job must be rejected")


def test_ci_timeout_guard_checks_each_job_independently() -> None:
    workflow = (
        "jobs:\\n"
        "  quality:\\n"
        "    timeout-minutes: 20\\n"
        "  browser:\\n"
        "    timeout-minutes: 15\\n"
    )
    assert _ci_job_timeouts(workflow) == {"quality": 20, "browser": 15}


def test_ci_timeout_guard_rejects_step_level_timeout_only() -> None:
    workflow = (
        "jobs:\\n"
        "  quality:\\n"
        "    steps:\\n"
        "      - name: bounded step\\n"
        "        timeout-minutes: 5\\n"
    )
    try:
        _ci_job_timeouts(workflow)
    except AssertionError as error:
        assert "quality" in str(error)
    else:
        raise AssertionError("a step-level timeout must not satisfy the job-level guard")


def test_ci_timeout_guard_rejects_non_integer_timeout() -> None:
    workflow = "jobs:\\n  quality:\\n    timeout-minutes: unlimited\\n"
    try:
        _ci_job_timeouts(workflow)
    except AssertionError as error:
        assert "quality" in str(error)
    else:
        raise AssertionError("a non-integer timeout must be rejected")
