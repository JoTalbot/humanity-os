"""Regression tests for least-privilege GitHub Release publication."""

from pathlib import Path

import re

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
    }


def test_release_publication_job_is_artifact_only_and_least_privilege() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    publish = _job_block(workflow, "publish")

    assert re.search(r"(?m)^    needs: validate$", publish)
    assert _job_permissions(publish) == {
        "actions": "read",
        "attestations": "read",
        "contents": "write",
    }
    assert "actions/checkout@" not in publish
    assert "actions/download-artifact@" in publish


def test_release_artifact_is_verified_before_publication() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    publish = _job_block(workflow, "publish")

    download = publish.index("actions/download-artifact@")
    checksum = publish.index("sha256sum --check SHA256SUMS")
    release = publish.index("gh release create")

    assert download < checksum < release
    assert "GH_TOKEN: ${{ github.token }}" in publish


def test_release_publish_job_passes_github_token() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    publish = _job_block(workflow, "publish")

    assert "GH_TOKEN: ${{ github.token }}" in publish
