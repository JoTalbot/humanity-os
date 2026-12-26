"""Regression tests for bounded GitHub Release workflow job runtimes."""

import pathlib


RELEASE_WORKFLOW = pathlib.Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"


def _job_timeout(workflow: str, job_name: str) -> int:
    lines = workflow.splitlines()
    header = f"  {job_name}:"
    in_job = False

    for line in lines:
        if line == header:
            in_job = True
            continue
        if in_job and line.startswith("  ") and not line.startswith("    ") and line.endswith(":"):
            break
        if in_job and line.startswith("    timeout-minutes: "):
            value = line.partition(":")[2].strip()
            assert value.isdecimal(), f"release {job_name!r} timeout must be an integer"
            return int(value)

    raise AssertionError(f"release workflow is missing a finite timeout for {job_name!r}")


def test_release_validation_has_a_finite_runtime_bound() -> None:
    timeout = _job_timeout(RELEASE_WORKFLOW.read_text(encoding="utf-8"), "validate")
    assert 1 <= timeout <= 45


def test_release_publication_has_a_short_runtime_bound() -> None:
    timeout = _job_timeout(RELEASE_WORKFLOW.read_text(encoding="utf-8"), "publish")
    assert 1 <= timeout <= 10
