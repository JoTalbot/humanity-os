"""Behavioral tests for the 0.3 release-eligibility gate."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

_GATE_PATH = (
    Path(__file__).parents[1] / "ops" / "release" / "require_workspace_acceptance.py"
)
_GATE_SPEC = importlib.util.spec_from_file_location(
    "require_workspace_acceptance", _GATE_PATH
)
assert _GATE_SPEC is not None and _GATE_SPEC.loader is not None
_GATE_MODULE = importlib.util.module_from_spec(_GATE_SPEC)
_GATE_SPEC.loader.exec_module(_GATE_MODULE)
require_workspace_acceptance = _GATE_MODULE.require_workspace_acceptance


def _result(stdout: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["gh"], returncode=0, stdout=stdout, stderr=""
    )


def test_non_03_release_does_not_query_workspace_issue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def unexpected_call(
        *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        pytest.fail("non-0.3 release must not query Issue #3096")

    require_workspace_acceptance("v0.2.1", run=unexpected_call)


def test_03_release_accepts_only_completed_issue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")
    calls: list[list[str]] = []

    def completed_issue(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        assert kwargs == {
            "check": True,
            "capture_output": True,
            "text": True,
            "timeout": 30,
        }
        return _result("closed\tcompleted\n")

    require_workspace_acceptance("v0.3.0", run=completed_issue)
    assert calls == [
        [
            "gh",
            "api",
            "repos/JoTalbot/humanity-os/issues/3096",
            "--jq",
            "[.state, .state_reason] | @tsv",
        ]
    ]


def test_03_release_fails_closed_when_issue_lookup_times_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def timed_out_lookup(
        *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        assert kwargs.get("timeout") == 30
        raise subprocess.TimeoutExpired(["gh", "api"], timeout=kwargs["timeout"])

    with pytest.raises(SystemExit, match="unable to verify Issue #3096"):
        require_workspace_acceptance("v0.3.0", run=timed_out_lookup)


@pytest.mark.parametrize(
    "issue_response",
    [
        "open\t\n",
        "closed\tnot_planned\n",
        "closed\t\n",
        "closed\tcompleted\nextra\n",
        "",
    ],
)
def test_03_release_fails_closed_for_unaccepted_or_malformed_issue(
    monkeypatch: pytest.MonkeyPatch, issue_response: str
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def issue_lookup(
        *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        return _result(issue_response)

    with pytest.raises(SystemExit, match="Release blocked"):
        require_workspace_acceptance("v0.3.1", run=issue_lookup)


def test_03_release_fails_closed_when_github_api_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def api_failure(
        *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, ["gh", "api"])

    with pytest.raises(SystemExit, match="unable to verify Issue #3096"):
        require_workspace_acceptance("v0.3.0", run=api_failure)


@pytest.mark.parametrize(
    "repository",
    [
        None,
        "",
        "owner",
        "/repo",
        "owner/",
        "owner/repo/extra",
        " owner/repo",
        "owner/repo ",
        "owner name/repo",
        "../repo",
        "owner/..",
        "owner/./repo",
        "owner/repo?query",
        "owner/repo#fragment",
        "owner/repo\\path",
        "owner/répo",
    ],
)
def test_03_release_fails_closed_for_invalid_repository_identity(
    monkeypatch: pytest.MonkeyPatch, repository: str | None
) -> None:
    if repository is None:
        monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    else:
        monkeypatch.setenv("GITHUB_REPOSITORY", repository)

    def unexpected_lookup(
        *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        pytest.fail("invalid repository identity must not reach the GitHub API")

    with pytest.raises(SystemExit, match="GITHUB_REPOSITORY"):
        require_workspace_acceptance("v0.3.0", run=unexpected_lookup)


def test_03_release_fails_closed_when_gh_executable_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def missing_executable(
        *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("gh")

    with pytest.raises(SystemExit, match="unable to verify Issue #3096"):
        require_workspace_acceptance("v0.3.4", run=missing_executable)


def test_03_release_rejects_open_issue_even_with_completed_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def open_issue(
        *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        return _result("open\\tcompleted\\n")

    with pytest.raises(SystemExit, match="closed as completed"):
        require_workspace_acceptance("v0.3.5", run=open_issue)
