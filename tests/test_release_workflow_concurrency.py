"""Regression tests for version-scoped Release workflow concurrency."""

from pathlib import Path

import yaml

RELEASE_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"

EXPECTED_RELEASE_GROUP = (
    "${{ github.workflow }}-"
    "${{ inputs.version && format('v{0}', inputs.version) || github.ref_name }}"
)


def test_release_runs_for_the_same_version_share_a_concurrency_group() -> None:
    workflow = yaml.safe_load(RELEASE_WORKFLOW.read_text(encoding="utf-8"))

    assert isinstance(workflow, dict), "Release workflow must be a YAML mapping"
    concurrency = workflow.get("concurrency")
    assert isinstance(concurrency, dict), "Release workflow must declare concurrency"
    assert concurrency.get("group") == EXPECTED_RELEASE_GROUP, (
        "tag pushes and manual dispatches for one normalized release version "
        "must share a concurrency group"
    )


def test_release_concurrency_queues_candidates_without_cancelling_runs() -> None:
    workflow = yaml.safe_load(RELEASE_WORKFLOW.read_text(encoding="utf-8"))

    assert isinstance(workflow, dict), "Release workflow must be a YAML mapping"
    concurrency = workflow.get("concurrency")
    assert isinstance(concurrency, dict), "Release workflow must declare concurrency"
    assert concurrency.get("queue") == "max", (
        "Release candidates must queue instead of replacing pending publications"
    )
    assert concurrency.get("cancel-in-progress", False) is False, (
        "An active release publication must never be cancelled by a newer trigger"
    )
