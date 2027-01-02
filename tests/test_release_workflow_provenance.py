"""Regression tests for signed Release artifact provenance."""

import hashlib
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

RELEASE_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"


def _workflow() -> dict[str, object]:
    workflow = yaml.load(
        RELEASE_WORKFLOW.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(workflow, dict), "release workflow must be a YAML mapping"
    return workflow


def _jobs() -> dict[str, object]:
    jobs = _workflow().get("jobs")
    assert isinstance(jobs, dict), "release workflow must declare jobs"
    return jobs


def _steps(job_name: str) -> list[dict[str, object]]:
    job = _jobs().get(job_name)
    assert isinstance(job, dict), f"release workflow must declare {job_name!r}"
    steps = job.get("steps")
    assert isinstance(steps, list), f"{job_name!r} job must declare steps"
    assert all(isinstance(step, dict) for step in steps)
    return steps


def _project_version() -> str:
    import tomllib

    pyproject = Path(__file__).parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def _step_index(steps: list[dict[str, object]], name: str) -> int:
    return next(
        (index for index, step in enumerate(steps) if step.get("name") == name),
        -1,
    )


def test_release_validation_generates_provenance_for_both_distributions() -> None:
    steps = _steps("validate")
    index = _step_index(steps, "Generate signed provenance for release distributions")
    assert index >= 0, "release validation must generate signed provenance"
    step = steps[index]
    assert step.get("uses", "").startswith("actions/attest@")
    assert len(step["uses"].split("@", 1)[1]) == 40, (
        "attestation action must be pinned to a full commit SHA"
    )
    assert step.get("with", {}).get("subject-path") == "dist/*.whl\ndist/*.tar.gz\n"


def test_release_validation_uploads_the_attested_artifacts_from_this_run() -> None:
    steps = _steps("validate")
    attest_index = _step_index(
        steps, "Generate signed provenance for release distributions"
    )
    upload_index = _step_index(steps, "Upload validated release distributions")
    assert 0 <= attest_index < upload_index, (
        "provenance must be generated before the validated artifact is uploaded"
    )
    upload = steps[upload_index]
    assert upload.get("with", {}).get("name") == (
        "release-${{ github.run_id }}-${{ github.run_attempt }}"
    )
    assert upload.get("with", {}).get("path") == "dist/"
    assert upload.get("with", {}).get("if-no-files-found") == "error"


def test_publish_verifies_each_distribution_against_the_expected_workflow() -> None:
    steps = _steps("publish")
    verify_index = _step_index(steps, "Verify release artifact provenance")
    publish_index = _step_index(steps, "Publish GitHub release")
    assert 0 <= verify_index < publish_index, (
        "artifact provenance must be verified before publication"
    )
    verify = steps[verify_index]
    run = verify.get("run")
    assert isinstance(run, str)
    assert "for artifact in dist/*.whl dist/*.tar.gz; do" in run
    assert 'gh attestation verify "$artifact"' in run
    assert '--repo "$GITHUB_REPOSITORY"' in run
    assert '--predicate-type "https://slsa.dev/provenance/v1"' in run
    assert (
        '--signer-workflow "$GITHUB_REPOSITORY/.github/workflows/release.yml"'
        in run
    )


def test_publish_downloads_the_exact_artifact_from_the_current_run_attempt() -> None:
    steps = _steps("publish")
    download_index = _step_index(steps, "Download validated release distributions")
    assert download_index >= 0, "publish job must download validated distributions"
    download = steps[download_index]
    assert download.get("uses", "").startswith("actions/download-artifact@")
    assert len(download["uses"].split("@", 1)[1]) == 40, (
        "artifact download action must be pinned to a full commit SHA"
    )
    assert download.get("with", {}).get("name") == (
        "release-${{ github.run_id }}-${{ github.run_attempt }}"
    )
    assert download.get("with", {}).get("path") == "dist"


def test_release_jobs_use_least_privilege_for_attestation_and_publication() -> None:
    jobs = _jobs()
    validate = jobs.get("validate")
    publish = jobs.get("publish")
    assert isinstance(validate, dict)
    assert isinstance(publish, dict)
    assert validate.get("permissions") == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
        "issues": "read",
    }
    assert publish.get("permissions") == {
        "actions": "read",
        "attestations": "read",
        "contents": "write",
        "issues": "read",
    }


def test_release_source_checkout_does_not_persist_repository_credentials() -> None:
    steps = _steps("validate")
    checkouts = [
        step for step in steps
        if str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert len(checkouts) == 1, "release validation must have one source checkout"
    checkout = checkouts[0]
    assert len(checkout["uses"].split("@", 1)[1]) == 40, (
        "source checkout action must be pinned to a full commit SHA"
    )
    assert checkout.get("with", {}).get("persist-credentials") == "false", (
        "release validation must not persist the repository token in the checkout"
    )


def test_release_workflow_triggers_only_for_version_tags_or_manual_dispatch() -> None:
    workflow = _workflow()
    triggers = workflow.get("on")
    assert isinstance(triggers, dict)
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"].get("tags") == ["v*"]
    dispatch = triggers["workflow_dispatch"]
    assert isinstance(dispatch, dict)
    version = dispatch.get("inputs", {}).get("version")
    assert isinstance(version, dict)
    assert version.get("required") == "true"
    assert version.get("default") == _project_version(), (
        "the manual dispatch input must default to the project version, so "
        "that a dispatch cannot be started against a stale version"
    )
    assert version.get("type") == "string"


def test_release_runs_for_the_same_version_are_queued_not_cancelled() -> None:
    concurrency = _workflow().get("concurrency")
    assert isinstance(concurrency, dict)
    assert concurrency.get("group") == (
        "${{ github.workflow }}-${{ inputs.version && format('v{0}', inputs.version) || github.ref_name }}"
    ), "tag and manual-dispatch runs must share the normalized v-prefixed release identity"
    assert concurrency.get("queue") == "max"
    assert concurrency.get("cancel-in-progress") in (None, "false"), (
        "a newer release trigger must not cancel an active publication"
    )


def test_release_publication_is_blocked_until_validation_succeeds() -> None:
    publish = _jobs().get("publish")
    assert isinstance(publish, dict)
    assert publish.get("needs") == "validate", (
        "release publication must depend on successful validation"
    )


def test_release_checksum_manifest_is_created_and_verified_before_publication() -> None:
    validate_steps = _steps("validate")
    build_index = _step_index(validate_steps, "Build and verify distributions")
    upload_index = _step_index(validate_steps, "Upload validated release distributions")
    assert 0 <= build_index < upload_index, (
        "distribution checksums must be generated before artifact upload"
    )
    build_run = validate_steps[build_index].get("run")
    assert isinstance(build_run, str)
    assert "(cd dist && sha256sum * > SHA256SUMS)" in build_run

    publish_steps = _steps("publish")
    publish_index = _step_index(publish_steps, "Publish GitHub release")
    assert publish_index >= 0
    publish_run = publish_steps[publish_index].get("run")
    assert isinstance(publish_run, str)
    checksum_index = publish_run.find("set(checksums) != release_files")
    release_index = publish_run.find('gh release create "$RELEASE_TAG"')
    assert 0 <= checksum_index < release_index, (
        "release assets must not be published before their checksum manifest verifies"
    )


def test_publish_names_the_repository_and_the_pushed_tag_explicitly() -> None:
    """The publish job runs without a checkout, so ``gh`` cannot resolve the repo.

    Without ``--repo`` the command fails with "failed to run git: fatal: not a
    git repository", and without ``--verify-tag`` ``gh`` would create its own
    tag from the default branch instead of publishing the tag that was pushed
    and reviewed.
    """
    steps = _steps("publish")
    publish_index = _step_index(steps, "Publish GitHub release")
    assert publish_index >= 0, "publish job must create the GitHub release"
    run = steps[publish_index].get("run")
    assert isinstance(run, str)
    assert 'gh release create "$RELEASE_TAG"' in run
    assert '--repo "$GITHUB_REPOSITORY"' in run, (
        "the publish job runs without a checkout, so gh must be told which "
        "repository to publish the release to"
    )
    assert "--verify-tag" in run, (
        "the release must be bound to the tag that was pushed, not to a tag "
        "gh creates from the default branch"
    )

def test_manual_release_input_is_not_interpolated_into_shell_scripts() -> None:
    """Keep user-controlled dispatch input out of inline shell source."""
    jobs = _jobs()
    expected_tag_expression = (
        "${{ inputs.version && format('v{0}', inputs.version) || github.ref_name }}"
    )

    for job_name in ("validate", "publish"):
        job = jobs.get(job_name)
        assert isinstance(job, dict)
        environment = job.get("env")
        assert isinstance(environment, dict)
        assert environment.get("RELEASE_TAG") == expected_tag_expression

        for step in _steps(job_name):
            run = step.get("run")
            if isinstance(run, str):
                assert "${{ inputs.version }}" not in run, (
                    f"{job_name} shell source must not interpolate the dispatch input"
                )
                assert "${{ github.ref_name }}" not in run, (
                    f"{job_name} shell source must use the validated RELEASE_TAG"
                )



def test_publish_releases_only_the_exact_verified_asset_inventory() -> None:
    """Do not upload arbitrary files that happen to be present in the artifact."""
    steps = _steps("publish")
    publish_index = _step_index(steps, "Publish GitHub release")
    assert publish_index >= 0
    run = steps[publish_index].get("run")
    assert isinstance(run, str)
    assert "len(wheels) != 1 or len(sdists) != 1" in run
    assert "len(entries) != 3 or actual != expected" in run
    assert "path.is_symlink() or not path.is_file()" in run
    assert "assets=(dist/*.whl dist/*.tar.gz dist/SHA256SUMS)" in run
    assert 'gh release create "$RELEASE_TAG" "${assets[@]}"' in run
    assert 'gh release create "$RELEASE_TAG" dist/*' not in run


def test_publish_checksum_manifest_covers_exact_assets_and_verifies_digests() -> None:
    """Reject manifests that omit, substitute, duplicate, or mis-hash release files."""
    steps = _steps("publish")
    publish_index = _step_index(steps, "Publish GitHub release")
    assert publish_index >= 0
    run = steps[publish_index].get("run")
    assert isinstance(run, str)
    assert "import hashlib" in run
    assert 'line.partition("  ")' in run
    assert 'len(digest) != 64' in run
    assert 'Path(filename).name != filename' in run
    assert '"/" in filename' in run
    assert "filename in checksums" in run
    assert "set(checksums) != release_files" in run
    assert "hashlib.sha256(artifact.read_bytes()).hexdigest()" in run
    assert "checksums[artifact.name] != actual_digest" in run
    assert "sha256sum --check SHA256SUMS" not in run



def test_publish_rejects_invalid_checksum_manifests_at_runtime() -> None:
    """Execute the embedded publish gate against valid and hostile manifests."""
    steps = _steps("publish")
    publish_index = _step_index(steps, "Publish GitHub release")
    assert publish_index >= 0
    run = steps[publish_index].get("run")
    assert isinstance(run, str)
    marker = "python - <<'PY'\n"
    assert marker in run
    script = run.split(marker, 1)[1].split("\nPY", 1)[0]

    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        directory = root / "dist"
        directory.mkdir()
        wheel = directory / "humanity_os-0.2.0-py3-none-any.whl"
        sdist = directory / "humanity_os-0.2.0.tar.gz"
        wheel.write_bytes(b"wheel payload")
        sdist.write_bytes(b"source payload")
        wheel_hash = hashlib.sha256(wheel.read_bytes()).hexdigest()
        sdist_hash = hashlib.sha256(sdist.read_bytes()).hexdigest()
        valid = f"{wheel_hash}  {wheel.name}\n{sdist_hash}  {sdist.name}\n"
        manifest = directory / "SHA256SUMS"

        def execute() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-c", script],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )

        manifest.write_text(valid, encoding="utf-8")
        assert execute().returncode == 0

        invalid_manifests = (
            f"{wheel_hash}  {wheel.name}\n",
            f"{wheel_hash}  {wheel.name}\n{sdist_hash}  substituted.tar.gz\n",
            valid + f"{wheel_hash}  {wheel.name}\n",
            f"{wheel_hash}  ../{wheel.name}\n{sdist_hash}  {sdist.name}\n",
            f"{'0' * 64}  {wheel.name}\n{sdist_hash}  {sdist.name}\n",
        )
        for invalid in invalid_manifests:
            manifest.write_text(invalid, encoding="utf-8")
            assert execute().returncode != 0, invalid



def test_release_publish_job_never_checks_out_repository_source() -> None:
    """Publication must consume only the validated run artifact, not source code."""
    steps = _steps("publish")
    checkouts = [
        step for step in steps
        if str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert not checkouts, (
        "the publish job must not check out repository source; it should publish "
        "only the artifact produced by the validation job"
    )
    downloads = [
        step for step in steps
        if str(step.get("uses", "")).startswith("actions/download-artifact@")
    ]
    assert len(downloads) == 1, (
        "the publish job must consume exactly one artifact from the current run"
    )
    assert downloads[0].get("with", {}).get("name") == (
        "release-${{ github.run_id }}-${{ github.run_attempt }}"
    )


def test_all_github_actions_in_ci_and_release_workflows_are_sha_pinned() -> None:
    """Prevent mutable action tags from silently changing CI or release behavior."""
    workflows = Path(__file__).parents[1] / ".github" / "workflows"
    for workflow_path in (workflows / "ci.yml", workflows / "release.yml"):
        workflow = yaml.load(
            workflow_path.read_text(encoding="utf-8"),
            Loader=yaml.BaseLoader,
        )
        assert isinstance(workflow, dict), f"{workflow_path.name} must be a YAML mapping"
        jobs = workflow.get("jobs")
        assert isinstance(jobs, dict), f"{workflow_path.name} must declare jobs"

        for job_name, job in jobs.items():
            assert isinstance(job, dict), f"{workflow_path.name}:{job_name} must be a mapping"
            steps = job.get("steps", [])
            assert isinstance(steps, list), (
                f"{workflow_path.name}:{job_name} steps must be a list"
            )
            for index, step in enumerate(steps):
                assert isinstance(step, dict), (
                    f"{workflow_path.name}:{job_name} step {index + 1} must be a mapping"
                )
                action = step.get("uses")
                if action is None:
                    continue
                reference = str(action).rsplit("@", 1)
                assert len(reference) == 2 and len(reference[1]) == 40, (
                    f"{workflow_path.name}:{job_name} step {index + 1} "
                    f"must pin its action to a full commit SHA: {action}"
                )
                assert all(character in "0123456789abcdef" for character in reference[1]), (
                    f"{workflow_path.name}:{job_name} step {index + 1} "
                    f"has a non-hex action SHA: {action}"
                )
