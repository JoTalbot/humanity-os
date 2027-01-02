"""Regression tests for CI pull-request concurrency isolation."""

from pathlib import Path

import yaml

CI_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


def test_ci_runs_for_each_pull_request_use_an_isolated_concurrency_group() -> None:
    workflow = yaml.load(CI_WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    assert isinstance(workflow, dict), "CI workflow must be a YAML mapping"
    concurrency = workflow.get("concurrency")
    assert isinstance(concurrency, dict), "CI workflow must declare concurrency"
    assert concurrency.get("group") == (
        "${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}"
    ), "each pull request must have its own concurrency group"


def test_ci_supersedes_obsolete_runs_for_the_same_pull_request_or_branch() -> None:
    workflow = yaml.load(CI_WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    assert isinstance(workflow, dict), "CI workflow must be a YAML mapping"
    concurrency = workflow.get("concurrency")
    assert isinstance(concurrency, dict), "CI workflow must declare concurrency"
    assert concurrency.get("cancel-in-progress") == "true", (
        "obsolete CI runs for the same PR or branch should be cancelled"
    )


def test_ci_pull_request_concurrency_is_not_shared_with_release_runs() -> None:
    ci = yaml.load(CI_WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    release_path = CI_WORKFLOW.with_name("release.yml")
    release = yaml.load(release_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    assert isinstance(ci, dict) and isinstance(release, dict)
    ci_group = ci.get("concurrency", {}).get("group")
    release_group = release.get("concurrency", {}).get("group")
    assert ci_group != release_group, "CI and Release must not cancel each other's runs"


def test_release_serializes_runs_without_dropping_pending_candidates() -> None:
    release_path = CI_WORKFLOW.with_name("release.yml")
    release = yaml.load(release_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    assert isinstance(release, dict), "Release workflow must be a YAML mapping"
    concurrency = release.get("concurrency")
    assert isinstance(concurrency, dict), "Release workflow must declare concurrency"
    assert concurrency.get("queue") == "max", (
        "release candidates for the same version must queue instead of replacing pending runs"
    )
    assert concurrency.get("cancel-in-progress") != "true", (
        "an active release publication must not be cancelled by a newer trigger"
    )


def test_release_tag_and_manual_dispatch_share_a_version_scoped_group() -> None:
    release_path = CI_WORKFLOW.with_name("release.yml")
    release = yaml.load(release_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    assert isinstance(release, dict), "Release workflow must be a YAML mapping"
    concurrency = release.get("concurrency")
    assert isinstance(concurrency, dict), "Release workflow must declare concurrency"
    group = concurrency.get("group")
    assert isinstance(group, str), "Release concurrency group must be explicit"
    assert "${{ github.workflow }}-" in group
    assert "inputs.version" in group, "manual dispatches must group by requested release version"
    assert "github.ref_name" in group, "tag pushes must group by tag version"


def test_release_concurrency_group_normalizes_manual_and_tag_versions_identically() -> None:
    release_path = CI_WORKFLOW.with_name("release.yml")
    release = yaml.load(release_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    assert isinstance(release, dict), "Release workflow must be a YAML mapping"
    concurrency = release.get("concurrency")
    assert isinstance(concurrency, dict), "Release workflow must declare concurrency"
    assert concurrency.get("group") == (
        "${{ github.workflow }}-${{ inputs.version && format('v{0}', inputs.version) || github.ref_name }}"
    ), "manual dispatch and tag triggers for one version must share the same release group"
