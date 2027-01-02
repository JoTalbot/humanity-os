"""Regression guard for bounded CI job execution time."""

from pathlib import Path

import yaml

CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"
MAX_CI_JOB_TIMEOUT_MINUTES = 30


def test_every_ci_job_has_a_finite_bounded_timeout() -> None:
    workflow = yaml.load(
        CI_WORKFLOW.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(workflow, dict), "CI workflow must be a YAML mapping"

    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict) and jobs, "CI workflow must declare jobs"

    for name, job in jobs.items():
        assert isinstance(job, dict), f"CI job {name!r} must be a mapping"
        timeout = job.get("timeout-minutes")
        assert isinstance(timeout, str) and timeout.isdecimal(), (
            f"CI job {name!r} must declare timeout-minutes as a positive integer"
        )
        assert 1 <= int(timeout) <= MAX_CI_JOB_TIMEOUT_MINUTES, (
            f"CI job {name!r} timeout must be between 1 and "
            f"{MAX_CI_JOB_TIMEOUT_MINUTES} minutes"
        )
