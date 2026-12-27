"""Regression tests for least-privilege Release workflow token permissions."""

from pathlib import Path

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
RELEASE_WORKFLOW = REPOSITORY_ROOT / ".github" / "workflows" / "release.yml"


def _release_workflow() -> dict:
    workflow = yaml.load(RELEASE_WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert isinstance(workflow, dict), "Release workflow must be a YAML mapping"
    return workflow


def test_release_workflow_defaults_to_read_only_contents_permission() -> None:
    workflow = _release_workflow()

    assert workflow.get("permissions") == {"contents": "read"}, (
        "workflow-level token permissions must remain least-privilege"
    )


def test_release_validation_job_has_only_attestation_permissions_beyond_read() -> None:
    workflow = _release_workflow()
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "Release workflow must define jobs"

    validate = jobs.get("validate")
    assert isinstance(validate, dict), "Release workflow must define validate job"
    assert validate.get("permissions") == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
    }, "validate may write only the identity token and build attestations"


def test_release_publish_job_has_narrow_publication_permissions() -> None:
    workflow = _release_workflow()
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "Release workflow must define jobs"

    publish = jobs.get("publish")
    assert isinstance(publish, dict), "Release workflow must define publish job"
    assert publish.get("permissions") == {
        "actions": "read",
        "attestations": "read",
        "contents": "write",
    }, "publish may read its artifact/provenance and write GitHub Releases only"
