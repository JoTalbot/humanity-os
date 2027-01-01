"""Regression tests for least-privilege GitHub Release publication."""

import re
from pathlib import Path

import pytest
import yaml

RELEASE_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"


def _workflow_permissions(workflow: str) -> dict[str, str]:
    try:
        document = yaml.safe_load(workflow)
    except yaml.YAMLError as error:
        raise AssertionError("release workflow must be valid YAML") from error

    assert isinstance(document, dict), "release workflow must be a YAML mapping"
    permissions = document.get("permissions")
    assert isinstance(permissions, dict), (
        "release workflow must declare explicit default permissions"
    )
    assert all(
        isinstance(name, str) and isinstance(access, str)
        for name, access in permissions.items()
    ), "release workflow permissions must map string scopes to string access levels"
    return permissions


def _job_block(workflow: str, job_name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(job_name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)",
        workflow,
    )
    assert match is not None, f"release workflow is missing the {job_name!r} job"
    return match.group(1)


def _job_permissions(job: str) -> dict[str, str]:
    try:
        document = yaml.safe_load("job:\n" + job)
    except yaml.YAMLError as error:
        raise AssertionError("release job must be valid YAML") from error

    assert isinstance(document, dict) and isinstance(document.get("job"), dict), (
        "release job must be a YAML mapping"
    )
    permissions = document["job"].get("permissions")
    assert isinstance(permissions, dict), "release job must declare explicit permissions"
    assert all(
        isinstance(name, str) and isinstance(access, str)
        for name, access in permissions.items()
    ), "release job permissions must map string scopes to string access levels"
    return permissions


def test_workflow_permissions_parser_rejects_invalid_yaml() -> None:
    with pytest.raises(AssertionError, match="release workflow must be valid YAML"):
        _workflow_permissions("permissions: [")


def test_workflow_permissions_parser_captures_additional_default_scopes() -> None:
    workflow = """permissions:
  contents: read

  # YAML comments and blank lines do not end the mapping.
  actions: write
jobs:
  validate:
"""

    assert _workflow_permissions(workflow) == {
        "contents": "read",
        "actions": "write",
    }


def test_job_permissions_parser_captures_scopes_after_comments_and_blank_lines() -> None:
    job = """    permissions:
      contents: read

      # A later scope remains part of the same YAML mapping.
      actions: write
"""
    assert _job_permissions(job) == {"contents": "read", "actions": "write"}


def test_release_workflow_defaults_to_read_only_contents_permission() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")

    assert _workflow_permissions(workflow) == {"contents": "read"}


def test_release_validation_job_has_only_build_and_attestation_permissions() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    validate = _job_block(workflow, "validate")

    assert _job_permissions(validate) == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
        "issues": "read",
    }


def test_03_release_requires_testable_completed_workspace_acceptance_gate() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    validate = _job_block(workflow, "validate")

    assert "Require collaborative workspace acceptance before a 0.3 release" in validate
    assert "GH_TOKEN: ${{ github.token }}" in validate
    assert (
        'run: python ops/release/require_workspace_acceptance.py "$RELEASE_TAG"'
        in validate
    )
    publish = _job_block(workflow, "publish")
    assert re.search(r"(?m)^    needs: validate$", publish)


def test_release_publication_job_is_artifact_only_and_least_privilege() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    publish = _job_block(workflow, "publish")

    assert re.search(r"(?m)^    needs: validate$", publish)
    assert _job_permissions(publish) == {
        "actions": "read",
        "attestations": "read",
        "contents": "write",
        "issues": "read",
    }
    assert "actions/checkout@" not in publish
    assert "actions/download-artifact@" in publish


def test_release_artifact_is_verified_before_publication() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    publish = _job_block(workflow, "publish")

    download = publish.index("actions/download-artifact@")
    checksum = publish.index("set(checksums) != release_files")
    release = publish.index("gh release create")

    assert download < checksum < release
    assert "GH_TOKEN: ${{ github.token }}" in publish


def test_release_publish_job_passes_github_token() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    publish = _job_block(workflow, "publish")

    assert "GH_TOKEN: ${{ github.token }}" in publish


def test_release_validation_binds_dispatch_to_exact_main_head() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    validate = _job_block(workflow, "validate")

    assert "RELEASE_EVENT: ${{ github.event_name }}" in validate
    assert "RELEASE_REF: ${{ github.ref }}" in validate
    assert 'if [ "$RELEASE_EVENT" = "workflow_dispatch" ]; then' in validate
    assert 'test "$RELEASE_REF" = "refs/heads/main"' in validate
    assert 'test "$GITHUB_SHA" = "$(git rev-parse origin/main)"' in validate


def test_tag_release_must_point_to_commit_already_on_main() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    validate = _job_block(workflow, "validate")

    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in validate
    assert 'if [ "$RELEASE_EVENT" = "workflow_dispatch" ]; then' in validate


def test_published_release_targets_the_validated_source_commit() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    publish = _job_block(workflow, "publish")

    release_command = (
        'gh release create "$RELEASE_TAG" "${assets[@]}" '
        '--generate-notes --target "$GITHUB_SHA"'
    )
    assert release_command in publish
    assert '--repo "$GITHUB_REPOSITORY" --verify-tag' in publish


def test_release_triggers_match_the_source_identity_validation_contract() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    document = yaml.load(workflow, Loader=yaml.BaseLoader)

    assert isinstance(document, dict)
    triggers = document.get("on")
    assert isinstance(triggers, dict)
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"] == {"tags": ["v*"]}
    assert "branches" not in triggers["push"]


def test_03_acceptance_gate_runs_before_release_build_and_audit() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    validate = _job_block(workflow, "validate")

    gate = validate.index("Require collaborative workspace acceptance before a 0.3 release")
    browser_audit = validate.index("Install and audit browser-audit dependencies")
    build_dependencies = validate.index("Install build and validation dependencies")
    quality = validate.index("Run release quality gates")
    package_build = validate.index("Build and verify distributions")

    assert gate < browser_audit < build_dependencies < quality < package_build
    # The extracted Python command is a standalone Actions run step. GitHub's
    # default bash invocation uses -e -o pipefail, so a non-zero gate exit blocks
    # the validate job before browser audit, dependency installation, or builds.
    assert (
        'run: python ops/release/require_workspace_acceptance.py "$RELEASE_TAG"'
        in validate[gate:browser_audit]
    )
