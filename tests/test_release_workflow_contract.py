"""Protect the release workflow's validation and publication boundary."""

from pathlib import Path
import re

import yaml

ROOT = Path(__file__).parents[1]
RELEASE_WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"


def load_release_workflow() -> dict:
    workflow = yaml.load(
        RELEASE_WORKFLOW.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(workflow, dict), "release workflow must be a YAML mapping"
    return workflow


def test_release_workflow_requires_tag_or_explicit_manual_version() -> None:
    workflow = load_release_workflow()
    triggers = workflow.get("on")
    assert isinstance(triggers, dict), "release workflow must declare triggers"

    push = triggers.get("push")
    assert isinstance(push, dict), "release workflow must support tag pushes"
    assert "v*" in push.get("tags", []), "release tags must use the v* convention"

    dispatch = triggers.get("workflow_dispatch")
    assert isinstance(dispatch, dict), "release workflow must support manual dispatch"
    version = dispatch.get("inputs", {}).get("version")
    assert isinstance(version, dict), "manual dispatch must require a version input"
    assert version.get("required") == "true"
    assert version.get("type") == "string"


def test_publish_job_isolated_behind_validation_and_has_minimal_permissions() -> None:
    workflow = load_release_workflow()
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "release workflow must declare jobs"

    validate = jobs.get("validate")
    publish = jobs.get("publish")
    assert isinstance(validate, dict), "release workflow must declare validation"
    assert isinstance(publish, dict), "release workflow must declare publication"
    assert publish.get("needs") == "validate", "publication must wait for validation"

    validate_permissions = validate.get("permissions", {})
    assert validate_permissions.get("contents") == "read"
    assert validate_permissions.get("id-token") == "write"
    assert validate_permissions.get("attestations") == "write"

    publish_permissions = publish.get("permissions", {})
    assert publish_permissions == {
        "actions": "read",
        "attestations": "read",
        "contents": "write",
    }, "publication must receive only artifact-read, attestation-read, and release-write access"

    publish_steps = publish.get("steps")
    assert isinstance(publish_steps, list), "publish job must declare steps"
    assert not any(
        isinstance(step, dict)
        and str(step.get("uses", "")).startswith("actions/checkout@")
        for step in publish_steps
    ), "publish job must not check out or execute repository source"


def test_publication_verifies_provenance_and_checksums_before_release_creation() -> None:
    workflow = load_release_workflow()
    publish = workflow["jobs"]["publish"]
    steps = publish["steps"]
    names = [step.get("name", "") for step in steps]

    download = names.index("Download validated release distributions")
    provenance = names.index("Verify release artifact provenance")
    create = names.index("Publish GitHub release")
    assert download < provenance < create, "release creation must follow artifact verification"

    provenance_script = steps[provenance].get("run", "")
    assert "gh attestation verify" in provenance_script
    assert "--signer-workflow" in provenance_script

    publication_script = steps[create].get("run", "")
    assert "SHA256SUMS" in publication_script
    assert "hashlib.sha256" in publication_script
    assert "gh release create" in publication_script
    assert "--verify-tag" in publication_script


def test_manual_release_is_restricted_to_current_main_and_tagged_source_is_ancestral() -> None:
    workflow = load_release_workflow()
    validate = workflow["jobs"]["validate"]
    validation_script = next(
        step["run"]
        for step in validate["steps"]
        if step.get("name") == "Validate release identity, license and main ancestry"
    )

    assert 'test "$RELEASE_REF" = "refs/heads/main"' in validation_script
    assert 'test "$GITHUB_SHA" = "$(git rev-parse origin/main)"' in validation_script
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in validation_script
    assert 'RELEASE_TAG"] != f"v{version}"' in validation_script
