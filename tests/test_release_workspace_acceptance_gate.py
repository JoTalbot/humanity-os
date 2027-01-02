"""Exercise the fail-closed 0.3 collaborative-workspace release gate."""

import subprocess

import pytest

from ops.release.require_workspace_acceptance import require_workspace_acceptance


def test_non_03_release_skips_workspace_issue_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)

    def unexpected_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        pytest.fail("non-0.3 releases must not query the workspace acceptance issue")

    require_workspace_acceptance("v0.2.1", run=unexpected_run)


def test_completed_issue_allows_03_release(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")
    calls: list[tuple[list[str], dict[str, object]]] = []

    def completed_run(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout="closed\tcompleted\n", stderr="")

    require_workspace_acceptance("v0.3.0", run=completed_run)

    assert len(calls) == 1
    command, options = calls[0]
    assert command == [
        "gh",
        "api",
        "repos/JoTalbot/humanity-os/issues/3096",
        "--jq",
        "[.state, .state_reason] | @tsv",
    ]
    assert options == {
        "check": True,
        "capture_output": True,
        "text": True,
        "timeout": 30,
    }


@pytest.mark.parametrize(
    "repository",
    [
        "",
        "JoTalbot",
        "JoTalbot/humanity-os/extra",
        "../humanity-os",
        "JoTalbot/../humanity-os",
        "JoTalbot/humanity-os;echo unsafe",
    ],
)
def test_invalid_repository_identity_blocks_03_release(
    monkeypatch: pytest.MonkeyPatch, repository: str
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", repository)

    def unexpected_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        pytest.fail("invalid repository identity must be rejected before invoking gh")

    with pytest.raises(SystemExit, match="GITHUB_REPOSITORY is missing or invalid"):
        require_workspace_acceptance("v0.3.0", run=unexpected_run)


@pytest.mark.parametrize(
    "response",
    [
        "",
        "open\t",
        "open\tcompleted\n",
        "closed\tnot_planned\n",
        "closed\t",
        "closed\tcompleted\nclosed\tcompleted\n",
        "closed completed\n",
        "closed\tcompleted\textra\n",
    ],
)
def test_issue_state_must_be_exactly_closed_completed(
    monkeypatch: pytest.MonkeyPatch, response: str
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def issue_response(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 0, stdout=response, stderr="")

    with pytest.raises(SystemExit, match="requires Issue #3096 to be closed as completed"):
        require_workspace_acceptance("v0.3.1", run=issue_response)


@pytest.mark.parametrize(
    "failure",
    [
        OSError("gh is unavailable"),
        subprocess.CalledProcessError(1, ["gh", "api"]),
        subprocess.TimeoutExpired(["gh", "api"], timeout=30),
    ],
)
def test_issue_lookup_failures_block_03_release(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def failed_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise failure

    with pytest.raises(SystemExit, match="unable to verify Issue #3096 acceptance"):
        require_workspace_acceptance("v0.3.2", run=failed_run)
