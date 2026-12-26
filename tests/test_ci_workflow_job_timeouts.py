"""Regression guard for bounded GitHub Actions CI job runtimes."""

from pathlib import Path

import pytest
import yaml

CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate explicit mapping keys."""


def _construct_unique_mapping(
    loader: _UniqueKeyLoader,
    node: yaml.nodes.MappingNode,
    deep: bool = False,
) -> dict[object, object]:
    explicit_keys: set[object] = set()
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=deep)
        if key in explicit_keys:
            raise yaml.constructor.ConstructorError(
                None,
                None,
                f"duplicate mapping key {key!r}",
                key_node.start_mark,
            )
        explicit_keys.add(key)

    # Preserve SafeLoader's standard YAML merge-key / anchor semantics. Duplicate
    # explicit keys are rejected above; inherited keys may be intentionally
    # overridden by explicit values as specified by YAML merge semantics.
    loader.flatten_mapping(node)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def _ci_job_timeouts(workflow: str) -> dict[str, int]:
    """Parse CI YAML and return every job timeout, failing closed on invalid structure."""
    try:
        document = yaml.load(workflow, Loader=_UniqueKeyLoader)
    except yaml.constructor.ConstructorError as error:
        if "duplicate mapping key" in str(error):
            raise AssertionError("CI workflow must not contain duplicate mapping keys") from error
        raise AssertionError("CI workflow must be valid YAML") from error
    except yaml.YAMLError as error:
        raise AssertionError("CI workflow must be valid YAML") from error

    assert isinstance(document, dict), "CI workflow must be a YAML mapping"
    jobs = document.get("jobs")
    assert isinstance(jobs, dict) and jobs, "CI workflow must define at least one job"

    timeouts: dict[str, int] = {}
    for job_name, job in jobs.items():
        assert isinstance(job, dict), f"CI job {job_name!r} must be a mapping"
        timeout = job.get("timeout-minutes")
        assert isinstance(timeout, int) and not isinstance(timeout, bool), (
            f"CI job {job_name!r} must define an integer job-level timeout"
        )
        timeouts[str(job_name)] = timeout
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
