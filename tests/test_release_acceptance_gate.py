"""Unit tests for the fail-closed 0.3 collaborative-workspace release gate."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

MODULE_PATH = (
    Path(__file__).parents[1]
    / "ops"
    / "release"
    / "require_workspace_acceptance.py"
)
SPEC = importlib.util.spec_from_file_location("workspace_release_gate", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)


def test_non_03_release_does_not_query_workspace_issue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)

    def unexpected_call(*args: object, **kwargs: object) -> object:
        pytest.fail("non-0.3 releases must not query Issue #3096")

    GATE.require_workspace_acceptance("v0.2.1", run=unexpected_call)


def test_03_release_accepts_only_closed_completed_issue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def completed(*args: object, **kwargs: object) -> SimpleNamespace:
        calls.append((args, kwargs))
        return SimpleNamespace(stdout="closed\\tcompleted\\n")

    GATE.require_workspace_acceptance("v0.3.0", run=completed)

    assert len(calls) == 1
    command, options = calls[0]
    assert command == (
        [
            "gh",
            "api",
            "repos/JoTalbot/humanity-os/issues/3096",
            "--jq",
            "[.state, .state_reason] | @tsv",
        ],
    )
    assert options == {
        "check": True,
        "capture_output": True,
        "text": True,
        "timeout": 30,
    }


@pytest.mark.parametrize(
    "stdout",
    [
        "open\\t",
        "closed\\tnot_planned\\n",
        "closed\\tcompleted\\nclosed\\tcompleted\\n",
        "",
        "closed",
        "closed\\tcompleted\\textra\\n",
    ],
)
def test_03_release_rejects_unconfirmed_issue_state(
    monkeypatch: pytest.MonkeyPatch,
    stdout: str,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def lookup(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(stdout=stdout)

    with pytest.raises(SystemExit, match="Release blocked"):
        GATE.require_workspace_acceptance("v0.3.1", run=lookup)


@pytest.mark.parametrize(
    "repository",
    ["", "JoTalbot", "JoTalbot/../humanity-os", "JoTalbot/humanity-os/extra"],
)
def test_03_release_rejects_invalid_repository_identity(
    monkeypatch: pytest.MonkeyPatch,
    repository: str,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", repository)

    def unexpected_call(*args: object, **kwargs: object) -> object:
        pytest.fail("invalid repository identity must fail before the API call")

    with pytest.raises(SystemExit, match="GITHUB_REPOSITORY"):
        GATE.require_workspace_acceptance("v0.3.2", run=unexpected_call)


@pytest.mark.parametrize(
    "error",
    [
        OSError("gh executable missing"),
        subprocess.CalledProcessError(1, ["gh", "api"]),
        subprocess.TimeoutExpired(["gh", "api"], 30),
    ],
)
def test_03_release_fails_closed_when_issue_lookup_fails(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "JoTalbot/humanity-os")

    def failed_lookup(*args: object, **kwargs: object) -> object:
        raise error

    with pytest.raises(SystemExit, match="unable to verify Issue #3096"):
        GATE.require_workspace_acceptance("v0.3.3", run=failed_lookup)
