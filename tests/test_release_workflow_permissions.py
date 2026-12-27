"""Regression tests for least-privilege GitHub Release publication."""

from importlib import import_module

pathlib = import_module("pathlib")
re = import_module("re")


RELEASE_WORKFLOW = pathlib.Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"


def _workflow_permissions(workflow: str) -> dict[str, str]:
    match = re.search(
        r"(?ms)^permissions:\n((?:^  [a-z-]+: [a-z]+\n)+)",
        workflow,
    )
    assert match is not None, "release workflow must declare explicit default permissions"
    return {
        name: access
        for name, access in re.findall(r"^  ([a-z-]+): ([a-z]+)$", match.group(1), re.MULTILINE)
    }


def _job_block(workflow: str, job_name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(job_name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)",
        workflow,
    )
    assert match is not None, f"release workflow is missing the {job_name!r} job"
    return match.group(1)


def _job_permissions(job: str) -> dict[str, str]:
    match = re.search(
        r"(?ms)^    permissions:\n((?:^      [a-z-]+: [a-z]+\n)+)",
        job,
    )
    assert match is not None, "release job must declare explicit permissions"
    return {
        name: access
        for name, access in re.findall(r"^      ([a-z-]+): ([a-z]+)$", match.group(1), re.MULTILINE)
    }


def test_workflow_permissions_parser_captures_additional_default_scopes() -> None:
    workflow = "permissions:\\n  contents: read\\n  actions: write\\njobs:\\n  validate:\\n"

    assert _workflow_permissions(workflow) == {
        "contents": "read",
        "actions": "write",
    }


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
