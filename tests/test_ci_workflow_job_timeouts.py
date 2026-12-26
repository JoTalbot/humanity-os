"""Regression guards for bounded GitHub Actions workflow job runtimes."""

from pathlib import Path

import pytest
from workflow_job_timeouts import workflow_job_timeouts

WORKFLOWS = {
    "CI": (Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml", 1, 30),
    "Release": (
        Path(__file__).parents[1] / ".github" / "workflows" / "release.yml",
        1,
        45,
    ),
    "Branch audit": (
        Path(__file__).parents[1] / ".github" / "workflows" / "prune-branches.yml",
        1,
        10,
    ),
}


def _ci_job_timeouts(workflow: str) -> dict[str, int]:
    """Keep the existing CI-focused helper API for its regression fixtures."""
    return workflow_job_timeouts(workflow, "CI")


@pytest.mark.parametrize(("name", "workflow_path", "minimum", "maximum"), [
    (name, path, minimum, maximum)
    for name, (path, minimum, maximum) in WORKFLOWS.items()
])
def test_every_protected_workflow_job_has_a_finite_bounded_runtime(
    name: str, workflow_path: Path, minimum: int, maximum: int
) -> None:
    timeouts = workflow_job_timeouts(
        workflow_path.read_text(encoding="utf-8"), name
    )
    assert timeouts
    for job_name, timeout in timeouts.items():
        assert minimum <= timeout <= maximum, (
            f"{name} job {job_name!r} timeout must be between "
            f"{minimum} and {maximum} minutes; got {timeout}"
        )


def test_ci_timeout_guard_fails_closed_on_missing_job_timeout() -> None:
    workflow = "jobs:\\n  quality:\\n    runs-on: ubuntu-latest\\n"
    with pytest.raises(AssertionError, match="quality"):
        _ci_job_timeouts(workflow)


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
    with pytest.raises(AssertionError, match="quality"):
        _ci_job_timeouts(workflow)


def test_ci_timeout_guard_rejects_non_integer_timeout() -> None:
    workflow = "jobs:\\n  quality:\\n    timeout-minutes: unlimited\\n"
    with pytest.raises(AssertionError, match="quality"):
        _ci_job_timeouts(workflow)


def test_ci_timeout_guard_rejects_boolean_timeout() -> None:
    workflow = "jobs:\\n  quality:\\n    timeout-minutes: true\\n"
    with pytest.raises(AssertionError, match="quality"):
        _ci_job_timeouts(workflow)


def test_ci_timeout_guard_accepts_quoted_job_names_and_comments() -> None:
    workflow = (
        "jobs:\\n"
        '  "lint:checks":\\n'
        "    timeout-minutes: 12 # bounded job\\n"
    )
    assert _ci_job_timeouts(workflow) == {"lint:checks": 12}


def test_ci_timeout_guard_rejects_malformed_yaml() -> None:
    with pytest.raises(AssertionError, match="valid YAML"):
        _ci_job_timeouts("jobs: [unclosed")


def test_ci_timeout_guard_rejects_duplicate_job_keys() -> None:
    workflow = (
        "jobs:\\n"
        "  quality:\\n"
        "    timeout-minutes: 20\\n"
        "  quality:\\n"
        "    timeout-minutes: 25\\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _ci_job_timeouts(workflow)


def test_ci_timeout_guard_rejects_unhashable_mapping_keys() -> None:
    workflow = "jobs:\\n  ? [unhashable]\\n  : value\\n"
    with pytest.raises(AssertionError, match="valid YAML"):
        _ci_job_timeouts(workflow)


def test_ci_timeout_guard_supports_yaml_merge_keys_and_explicit_overrides() -> None:
    workflow = (
        "defaults: &job_defaults\\n"
        "  timeout-minutes: 20\\n"
        "  runs-on: ubuntu-latest\\n"
        "jobs:\\n"
        "  quality:\\n"
        "    <<: *job_defaults\\n"
        "  browser:\\n"
        "    <<: *job_defaults\\n"
        "    timeout-minutes: 15\\n"
    )
    assert _ci_job_timeouts(workflow) == {"quality": 20, "browser": 15}


def test_ci_timeout_guard_rejects_duplicate_explicit_keys_with_merge_keys() -> None:
    workflow = (
        "defaults: &job_defaults\\n"
        "  timeout-minutes: 20\\n"
        "jobs:\\n"
        "  quality:\\n"
        "    <<: *job_defaults\\n"
        "    timeout-minutes: 15\\n"
        "    timeout-minutes: 10\\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _ci_job_timeouts(workflow)
