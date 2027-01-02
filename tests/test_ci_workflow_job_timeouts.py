"""Regression guard for bounded GitHub Actions CI job runtimes."""

from pathlib import Path

import pytest
from workflow_job_timeouts import workflow_job_timeouts

CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"

def _ci_job_timeouts(workflow: str) -> dict[str, int]:
    """Parse CI YAML and return every job timeout, failing closed on invalid structure."""
    return workflow_job_timeouts(workflow, "CI")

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
    workflow = "jobs:\n  quality:\n    runs-on: ubuntu-latest\n"
    with pytest.raises(AssertionError, match="quality"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_checks_each_job_independently() -> None:
    workflow = (
        "jobs:\n"
        "  quality:\n"
        "    timeout-minutes: 20\n"
        "  browser:\n"
        "    timeout-minutes: 15\n"
    )
    assert _ci_job_timeouts(workflow) == {"quality": 20, "browser": 15}

def test_ci_timeout_guard_rejects_step_level_timeout_only() -> None:
    workflow = (
        "jobs:\n"
        "  quality:\n"
        "    steps:\n"
        "      - name: bounded step\n"
        "        timeout-minutes: 5\n"
    )
    with pytest.raises(AssertionError, match="quality"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_rejects_non_integer_timeout() -> None:
    workflow = "jobs:\n  quality:\n    timeout-minutes: unlimited\n"
    with pytest.raises(AssertionError, match="quality"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_accepts_quoted_job_names_and_comments() -> None:
    workflow = (
        "jobs:\n"
        '  "lint:checks":\n'
        "    timeout-minutes: 12 # bounded job\n"
    )
    assert _ci_job_timeouts(workflow) == {"lint:checks": 12}

def test_ci_timeout_guard_rejects_malformed_yaml() -> None:
    with pytest.raises(AssertionError, match="valid YAML"):
        _ci_job_timeouts("jobs: [unclosed")

def test_ci_timeout_guard_rejects_duplicate_job_keys() -> None:
    workflow = (
        "jobs:\n"
        "  quality:\n"
        "    timeout-minutes: 20\n"
        "  quality:\n"
        "    timeout-minutes: 25\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_supports_yaml_merge_keys_and_explicit_overrides() -> None:
    workflow = (
        "defaults: &job_defaults\n"
        "  timeout-minutes: 20\n"
        "  runs-on: ubuntu-latest\n"
        "jobs:\n"
        "  quality:\n"
        "    <<: *job_defaults\n"
        "  browser:\n"
        "    <<: *job_defaults\n"
        "    timeout-minutes: 15\n"
    )
    assert _ci_job_timeouts(workflow) == {"quality": 20, "browser": 15}

def test_ci_timeout_guard_rejects_duplicate_explicit_keys_with_merge_keys() -> None:
    workflow = (
        "defaults: &job_defaults\n"
        "  timeout-minutes: 20\n"
        "jobs:\n"
        "  quality:\n"
        "    <<: *job_defaults\n"
        "    timeout-minutes: 15\n"
        "    timeout-minutes: 10\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_rejects_non_string_and_empty_job_identifiers() -> None:
    for job_key in ("7", "''"):
        workflow = (
            "jobs:\n"
            f"  {job_key}:\n"
            "    timeout-minutes: 10\n"
        )
        with pytest.raises(AssertionError, match="non-empty strings"):
            _ci_job_timeouts(workflow)

def test_ci_timeout_guard_rejects_unhashable_mapping_keys() -> None:
    workflow = (
        "jobs:\n"
        "  quality:\n"
        "    timeout-minutes: 10\n"
        "  ? [nested, key]\n"
        "  : invalid\n"
    )
    with pytest.raises(AssertionError, match="unhashable mapping keys"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_rejects_nested_unhashable_mapping_keys() -> None:
    workflow = (
        "jobs:\n"
        "  quality:\n"
        "    timeout-minutes: 10\n"
        "    env:\n"
        "      ? [nested, key]\n"
        "      : invalid\n"
    )
    with pytest.raises(AssertionError, match="unhashable mapping keys"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_rejects_non_string_job_identifiers() -> None:
    workflow = "jobs:\n  7:\n    timeout-minutes: 10\n"
    with pytest.raises(AssertionError, match="identifiers"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_rejects_empty_job_identifiers() -> None:
    workflow = 'jobs:\n  "":\n    timeout-minutes: 10\n'
    with pytest.raises(AssertionError, match="identifiers"):
        _ci_job_timeouts(workflow)

def test_ci_timeout_guard_rejects_nested_duplicate_mapping_keys() -> None:
    workflow = (
        "jobs:\n"
        "  quality:\n"
        "    timeout-minutes: 20\n"
        "    steps:\n"
        "      - name: malformed environment\n"
        "        env:\n"
        "          MODE: safe\n"
        "          MODE: unsafe\n"
    )
    with pytest.raises(AssertionError, match="duplicate mapping keys"):
        _ci_job_timeouts(workflow)
