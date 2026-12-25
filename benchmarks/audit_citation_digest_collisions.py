"""Audit cross-family exact-content digest collisions in citation lineage metadata."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

MAX_INPUT_BYTES = 2 * 1024 * 1024
MAX_ARTIFACTS = 20_000
MAX_RESOLUTIONS = 20_000
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


class DigestAuditError(ValueError):
    """Raised for malformed or unsafe input."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DigestAuditError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_registry(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_INPUT_BYTES:
        raise DigestAuditError(f"input exceeds {MAX_INPUT_BYTES} bytes")
    try:
        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_unique_object,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise DigestAuditError(f"invalid registry JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise DigestAuditError("registry root must be an object")
    return value


def audit_digest_collisions(registry: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(registry, dict):
        return {"valid": False, "errors": ["registry must be an object"]}
    artifacts = registry.get("artifacts")
    resolutions = registry.get("digest_collision_resolutions")
    if not isinstance(artifacts, list) or len(artifacts) > MAX_ARTIFACTS:
        return {"valid": False, "errors": [f"artifacts must be a list of at most {MAX_ARTIFACTS}"]}
    if not isinstance(resolutions, list) or len(resolutions) > MAX_RESOLUTIONS:
        return {"valid": False, "errors": [f"digest_collision_resolutions must be a list of at most {MAX_RESOLUTIONS}"]}

    seen_artifacts: set[str] = set()
    families_by_digest: dict[str, set[str]] = defaultdict(set)
    for index, item in enumerate(artifacts):
        prefix = f"artifacts[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        artifact_id = item.get("artifact_id")
        family_id = item.get("source_family_id")
        digest = item.get("content_sha256")
        if not isinstance(artifact_id, str) or not ID_RE.fullmatch(artifact_id):
            errors.append(f"{prefix}.artifact_id is invalid")
            continue
        if artifact_id in seen_artifacts:
            errors.append(f"{prefix}.artifact_id is duplicated")
            continue
        seen_artifacts.add(artifact_id)
        if not isinstance(family_id, str) or not ID_RE.fullmatch(family_id):
            errors.append(f"{prefix}.source_family_id is invalid")
            continue
        if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            errors.append(f"{prefix}.content_sha256 must be lowercase SHA-256 hex")
            continue
        families_by_digest[digest].add(family_id)

    collisions = {
        digest: tuple(sorted(families))
        for digest, families in families_by_digest.items()
        if len(families) > 1
    }
    resolutions_by_digest: dict[str, tuple[tuple[str, ...], str]] = {}
    for index, item in enumerate(resolutions):
        prefix = f"digest_collision_resolutions[{index}]"
        if not isinstance(item, dict) or set(item) != {
            "content_sha256", "source_family_ids", "decision", "evidence_ref"
        }:
            errors.append(f"{prefix} has an invalid shape")
            continue
        digest = item["content_sha256"]
        families = item["source_family_ids"]
        decision = item["decision"]
        evidence_ref = item["evidence_ref"]
        if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            errors.append(f"{prefix}.content_sha256 is invalid")
            continue
        if (
            not isinstance(families, list)
            or not families
            or any(not isinstance(value, str) or not ID_RE.fullmatch(value) for value in families)
            or len(families) != len(set(families))
        ):
            errors.append(f"{prefix}.source_family_ids must be unique valid IDs")
            continue
        if decision != "distinct_origins":
            errors.append(f"{prefix}.decision must be distinct_origins")
            continue
        if not isinstance(evidence_ref, str) or not ID_RE.fullmatch(evidence_ref):
            errors.append(f"{prefix}.evidence_ref is invalid")
            continue
        if digest in resolutions_by_digest:
            errors.append(f"{prefix} duplicates a digest resolution")
            continue
        resolutions_by_digest[digest] = (tuple(sorted(families)), evidence_ref)

    for digest, families in sorted(collisions.items()):
        resolution = resolutions_by_digest.get(digest)
        if resolution is None:
            errors.append(f"unadjudicated cross-family digest collision: {digest}")
        elif resolution[0] != families:
            errors.append(f"digest collision resolution family set mismatch: {digest}")

    for digest in sorted(set(resolutions_by_digest) - set(collisions)):
        errors.append(f"unused digest collision resolution: {digest}")

    return {
        "valid": not errors,
        "artifact_count": len(seen_artifacts),
        "collision_count": len(collisions),
        "adjudicated_collision_count": sum(
            1 for digest, families in collisions.items()
            if digest in resolutions_by_digest and resolutions_by_digest[digest][0] == families
        ),
        "errors": errors,
    }
