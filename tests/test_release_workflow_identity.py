"""Regression tests for the Release workflow's source-identity gate."""

from importlib import import_module

pathlib = import_module("pathlib")
re = import_module("re")

REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
RELEASE_WORKFLOW = REPOSITORY_ROOT / ".github" / "workflows" / "release.yml"


def _release_identity_step() -> str:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    match = re.search(
        r"      - name: Validate release identity, license and main ancestry\n"
        r"(?P<step>.*?)(?=\n      - name: )",
        workflow,
        re.DOTALL,
    )
    assert match is not None, "release identity validation step is missing"
    return match.group("step")


def test_manual_release_dispatch_is_restricted_to_current_main() -> None:
    step = _release_identity_step()

    assert 'if [ "$RELEASE_EVENT" = "workflow_dispatch" ]; then' in step
    assert 'test "$RELEASE_REF" = "refs/heads/main"' in step
    assert 'test "$GITHUB_SHA" = "$(git rev-parse origin/main)"' in step


def test_tag_release_requires_ancestry_from_main() -> None:
    step = _release_identity_step()

    assert re.search(
        r'elif \[ "\$RELEASE_EVENT" = "push" \]; then.*?'
        r'test "\$RELEASE_REF" = "refs/tags/\$RELEASE_TAG".*?'
        r'tagged_commit=.*?git rev-parse --verify "refs/tags/\$RELEASE_TAG\\^\\{commit\\}".*?'
        r'git merge-base --is-ancestor "\$GITHUB_SHA" origin/main',
        step,
        re.DOTALL,
    )
    assert 'else\n            echo "Release blocked: unsupported event type."' in step


def test_release_identity_validation_precedes_dependency_install_and_upload() -> None:
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")

    identity_position = workflow.index(
        "- name: Validate release identity, license and main ancestry"
    )
    dependency_position = workflow.index("- name: Install and audit browser-audit dependencies")
    upload_position = workflow.index("- name: Upload validated release distributions")

    assert identity_position < dependency_position < upload_position


def test_release_triggers_require_version_tag_or_explicit_version_dispatch() -> None:
    yaml = import_module("yaml")
    workflow = yaml.load(
        RELEASE_WORKFLOW.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(workflow, dict)
    triggers = workflow.get("on")
    assert isinstance(triggers, dict)
    assert triggers.get("push") == {"tags": ["v*"]}

    dispatch = triggers.get("workflow_dispatch")
    assert isinstance(dispatch, dict)
    version = dispatch.get("inputs", {}).get("version")
    assert isinstance(version, dict)
    assert version.get("required") == "true"
    assert version.get("type") == "string"
