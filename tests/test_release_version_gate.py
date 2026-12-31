"""Regression tests for monotonic release-version validation."""

import pytest

from ops.release.validate_version import parse_version, validate_release_version


def test_release_version_must_be_newer_than_all_existing_tags() -> None:
    validate_release_version("0.3.0", "v0.3.0", ["v0.1.0", "v0.2.0"])


@pytest.mark.parametrize("candidate", ["0.1.9", "0.2.0"])
def test_release_version_rejects_versions_behind_a_newer_tag(candidate: str) -> None:
    with pytest.raises(ValueError, match="must be newer"):
        validate_release_version(candidate, f"v{candidate}", ["v0.1.0", "v0.2.1"])


def test_release_version_requires_exact_project_tag_match() -> None:
    with pytest.raises(ValueError, match="does not match project version"):
        validate_release_version("0.3.0", "v0.3.1", ["v0.2.0"])


@pytest.mark.parametrize("value", ["0.3", "v0.3.0-rc.1", "01.2.3", ""])
def test_release_version_rejects_non_stable_or_noncanonical_values(value: str) -> None:
    with pytest.raises(ValueError, match="unsupported release version"):
        parse_version(value)


def test_existing_candidate_tag_is_ignored_for_tag_push_validation() -> None:
    validate_release_version("0.3.0", "v0.3.0", ["v0.2.0", "v0.3.0"])


def test_non_version_tags_do_not_affect_release_order() -> None:
    validate_release_version("0.3.0", "v0.3.0", ["v0.2.0", "vnext", "release-candidate"])
