"""Protect the release workflow's validation and publication boundary."""

from pathlib import Path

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
    assert not publish.get("if"), (
        "publication must use GitHub's default success() dependency gate; an explicit "
        "condition such as always() could publish after validation fails or is skipped"
    )
    assert publish.get("continue-on-error") != "true", (
        "publication failures must remain visible to the release workflow"
    )
    assert not validate.get("if"), (
        "release validation must not be conditionally skipped"
    )
    assert validate.get("continue-on-error") != "true", (
        "release validation failures must fail the workflow"
    )

    validate_permissions = validate.get("permissions", {})
    assert validate_permissions.get("contents") == "read"
    assert validate_permissions.get("id-token") == "write"
    assert validate_permissions.get("attestations") == "write"

    publish_permissions = publish.get("permissions", {})
    assert publish_permissions == {
        "actions": "read",
        "attestations": "read",
        "contents": "write",
        "issues": "read",
    }, "publication needs artifact/attestation read, issue read, and release write only"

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
    recheck = names.index(
        "Recheck collaborative workspace acceptance immediately before publication"
    )
    create = names.index("Publish GitHub release")
    assert download < provenance < recheck < create, (
        "the current Issue #3096 state must be rechecked after provenance and before release creation"
    )

    provenance_script = steps[provenance].get("run", "")
    assert "gh attestation verify" in provenance_script
    assert "--signer-workflow" in provenance_script

    recheck_step = steps[recheck]
    assert recheck_step.get("env", {}).get("GH_TOKEN") == "${{ github.token }}"
    recheck_script = recheck_step.get("run", "")
    assert 'gh api "repos/${GITHUB_REPOSITORY}/issues/3096"' in recheck_script
    assert "closed\\tcompleted" in recheck_script
    assert "Release blocked" in recheck_script

    publication_script = steps[create].get("run", "")
    assert "SHA256SUMS" in publication_script
    assert "hashlib.sha256" in publication_script
    assert "gh release create" in publication_script
    assert '--target "$GITHUB_SHA"' in publication_script
    assert workflow["jobs"]["publish"].get("env", {}).get("RELEASE_EVENT") == "${{ github.event_name }}"
    assert 'if [ "$RELEASE_EVENT" = "push" ]; then' in publication_script
    assert '--repo "$GITHUB_REPOSITORY" --verify-tag' in publication_script
    assert publication_script.count('gh release create "$RELEASE_TAG"') == 2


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
    assert 'elif [ "$RELEASE_EVENT" = "push" ]; then' in validation_script
    assert 'test "$RELEASE_REF" = "refs/tags/$RELEASE_TAG"' in validation_script
    assert 'git rev-parse --verify "refs/tags/$RELEASE_TAG^{commit}"' in validation_script
    assert 'if [ "$tagged_commit" != "$GITHUB_SHA" ]; then' in validation_script
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in validation_script
    assert 'unsupported event type' in validation_script
    assert 'RELEASE_TAG"] != f"v{version}"' in validation_script


def test_03_workspace_acceptance_gate_is_wired_into_validation_before_build_and_publish() -> None:
    workflow = load_release_workflow()
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "release workflow must declare jobs"

    validate = jobs.get("validate")
    publish = jobs.get("publish")
    assert isinstance(validate, dict), "release workflow must declare validation job"
    assert isinstance(publish, dict), "release workflow must declare publication job"
    assert validate.get("permissions", {}).get("issues") == "read", (
        "the validation job needs read-only Issue #3096 access"
    )

    steps = validate.get("steps")
    assert isinstance(steps, list), "validation job must declare steps"
    acceptance_steps = [
        (index, step)
        for index, step in enumerate(steps)
        if isinstance(step, dict)
        and step.get("name") == "Require collaborative workspace acceptance before a 0.3 release"
    ]
    assert len(acceptance_steps) == 1, (
        "the validation job must contain exactly one collaborative workspace acceptance gate"
    )
    acceptance_index, acceptance_step = acceptance_steps[0]
    assert acceptance_step.get("run") == (
        'python ops/release/require_workspace_acceptance.py "$RELEASE_TAG"'
    ), "the release workflow must execute the tested fail-closed Issue #3096 gate"

    names = [
        step.get("name", "")
        for step in steps
        if isinstance(step, dict)
    ]
    for downstream_step in (
        "Install and audit browser-audit dependencies",
        "Install build and validation dependencies",
        "Build and verify distributions",
        "Generate signed provenance for release distributions",
        "Upload validated release distributions",
    ):
        assert downstream_step in names, f"missing release step: {downstream_step}"
        assert acceptance_index < names.index(downstream_step), (
            f"Issue #3096 acceptance must run before {downstream_step}"
        )

    publish_steps = publish.get("steps")
    assert isinstance(publish_steps, list), "publication job must declare steps"
    rechecks = [
        step
        for step in publish_steps
        if step.get("name")
        == "Recheck collaborative workspace acceptance immediately before publication"
    ]
    assert len(rechecks) == 1, (
        "publication must independently recheck Issue #3096 after validation has completed"
    )
    assert rechecks[0].get("env", {}).get("GH_TOKEN") == "${{ github.token }}"
    assert "gh api" in rechecks[0].get("run", "")
    assert not any(
        isinstance(step, dict)
        and "require_workspace_acceptance.py" in str(step.get("run", ""))
        for step in publish_steps
    ), "the publish job must not execute repository source without checking it out"

def test_workspace_acceptance_gate_receives_github_token_and_release_tag() -> None:
    workflow = load_release_workflow()
    validate = workflow["jobs"]["validate"]
    steps = validate["steps"]
    acceptance = [
        step
        for step in steps
        if step.get("name")
        == "Require collaborative workspace acceptance before a 0.3 release"
    ]
    assert len(acceptance) == 1
    assert acceptance[0].get("env", {}).get("GH_TOKEN") == "${{ github.token }}"
    assert validate.get("env", {}).get("RELEASE_TAG") == (
        "${{ inputs.version && format('v{0}', inputs.version) || github.ref_name }}"
    )

def test_release_validation_checks_out_the_triggering_commit_without_persisting_credentials() -> None:
    workflow = load_release_workflow()
    validate = workflow["jobs"]["validate"]
    steps = validate.get("steps")
    assert isinstance(steps, list) and steps, "validation job must declare checkout steps"

    checkout = steps[0]
    assert checkout.get("name") == "Check out tagged source", (
        "release validation must begin from the event's source revision"
    )
    assert checkout.get("uses", "").startswith("actions/checkout@"), (
        "release validation must use the pinned checkout action"
    )
    options = checkout.get("with", {})
    assert options.get("fetch-depth") == "0", (
        "tag validation needs full history to verify ancestry against main"
    )
    assert options.get("persist-credentials") == "false", (
        "release validation must not leave checkout credentials in the workspace"
    )
    assert "ref" not in options, (
        "release validation must use the triggering tag/main ref, not an override"
    )


def test_release_workflow_defaults_to_read_only_permissions() -> None:
    workflow = load_release_workflow()
    assert workflow.get("permissions") == {"contents": "read"}

    validate = workflow["jobs"]["validate"]
    assert validate.get("permissions") == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
        "issues": "read",
    }, "validation may read the acceptance issue and attest artifacts, but must not publish"


def test_every_release_workflow_action_is_pinned_to_a_full_commit_sha() -> None:
    workflow = load_release_workflow()
    for job_name, job in workflow["jobs"].items():
        for step in job.get("steps", []):
            action = step.get("uses")
            if action is None:
                continue
            reference = action.rsplit("@", 1)[-1]
            assert len(reference) == 40, (
                f"{job_name} action {action!r} must be pinned to a full commit SHA"
            )
            assert all(character in "0123456789abcdef" for character in reference), (
                f"{job_name} action {action!r} has a non-SHA reference"
            )


def test_workspace_acceptance_gate_cannot_be_skipped_or_allowed_to_fail() -> None:
    workflow = load_release_workflow()
    validate = workflow["jobs"]["validate"]
    assert validate.get("continue-on-error") != "true", (
        "the validation job must fail when workspace acceptance is not established"
    )

    steps = validate["steps"]
    acceptance = [
        step
        for step in steps
        if step.get("name")
        == "Require collaborative workspace acceptance before a 0.3 release"
    ]
    assert len(acceptance) == 1
    gate = acceptance[0]
    assert not gate.get("if"), (
        "the Issue #3096 acceptance gate must not be conditionally skipped"
    )
    assert gate.get("continue-on-error") != "true", (
        "a failed Issue #3096 acceptance check must fail the validation job"
    )

def test_existing_release_lookup_fails_closed_on_api_errors() -> None:
    workflow = load_release_workflow()
    validate = workflow["jobs"]["validate"]
    validation_script = next(
        step["run"]
        for step in validate["steps"]
        if step.get("name") == "Validate release identity, license and main ancestry"
    )

    lookup = 'gh api --include "repos/${GITHUB_REPOSITORY}/releases/tags/${RELEASE_TAG}"'
    assert lookup in validation_script
    assert "release_lookup_status=$?" in validation_script
    assert 'if [ "$release_lookup_status" -eq 0 ]; then' in validation_script
    assert "grep -Eq '^HTTP/[0-9.]+ 404([[:space:]]|$)'" in validation_script
    assert "unable to verify whether" in validation_script
    assert validation_script.index("unable to verify whether") < validation_script.index(
        'if [ "$RELEASE_EVENT" = "workflow_dispatch" ]; then'
    )
    assert "gh release view" not in validation_script, (
        "a generic gh release view failure must not be mistaken for a missing release"
    )
