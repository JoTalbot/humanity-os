"""Regression tests for signed Release artifact provenance."""

from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
RELEASE_WORKFLOW = REPOSITORY_ROOT / ".github" / "workflows" / "release.yml"


def _workflow() -> str:
    return RELEASE_WORKFLOW.read_text(encoding="utf-8")


def test_release_job_attests_both_distributions_after_validation() -> None:
    workflow = _workflow()
    validate = workflow.split("\n  publish:\n", maxsplit=1)[0]

    assert "id-token: write" in validate
    assert "attestations: write" in validate
    assert "uses: actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6 # v4.2.2" in validate
    assert "subject-path: |\n            dist/*.whl\n            dist/*.tar.gz" in validate

    sdist_smoke = validate.index(
        "- name: Install source distribution in a clean virtual environment"
    )
    attest = validate.index("- name: Generate signed provenance for release distributions")
    upload = validate.index("- name: Upload validated release distributions")
    assert sdist_smoke < attest < upload


def test_publisher_fails_closed_without_valid_release_workflow_attestations() -> None:
    workflow = _workflow()
    publish = workflow.split("\n  publish:\n", maxsplit=1)[1]

    assert "attestations: read" in publish
    assert "gh attestation verify \"$artifact\"" in publish
    assert '--repo "$GITHUB_REPOSITORY"' in publish
    assert '--signer-workflow "$GITHUB_REPOSITORY/.github/workflows/release.yml"' in publish

    verify = publish.index("- name: Verify release artifact provenance")
    release = publish.index("- name: Publish GitHub release")
    assert verify < release
    assert "for artifact in dist/*.whl dist/*.tar.gz; do" in publish


def test_release_publisher_downloads_the_artifact_from_the_same_run_attempt() -> None:
    workflow = _workflow()
    validate = workflow.split("\\n  publish:\\n", maxsplit=1)[0]
    publish = workflow.split("\\n  publish:\\n", maxsplit=1)[1]

    upload = validate.split(
        "- name: Upload validated release distributions", maxsplit=1
    )[1].split("\\n      - name:", maxsplit=1)[0]
    download = publish.split(
        "- name: Download validated release distributions", maxsplit=1
    )[1].split("\\n      - name:", maxsplit=1)[0]

    artifact_name = "release-${{ github.run_id }}-${{ github.run_attempt }}"
    assert f"name: {artifact_name}" in upload
    assert f"name: {artifact_name}" in download
    assert "if-no-files-found: error" in upload
    assert "retention-days: 7" in upload
