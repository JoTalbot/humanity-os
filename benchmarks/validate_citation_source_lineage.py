"""Validate curator-maintained source-family lineage for citation evaluation.

This is a structural research tool, not an automated source-independence oracle.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

MAX_INPUT_BYTES = 2 * 1024 * 1024
MAX_LINE_BYTES = 32 * 1024
MAX_RECORDS = 10_000
MAX_ARTIFACTS = 20_000
MAX_BINDINGS = 40_000
OPAQUE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
RELATIONS = {"canonical", "mirror", "copy", "derivative"}


class LineageError(ValueError):
    """Raised when an input document cannot be parsed safely."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise LineageError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise LineageError(f"non-finite JSON number is not allowed: {value}")


def parse_json_bytes(raw: bytes) -> Any:
    if len(raw) > MAX_INPUT_BYTES:
        raise LineageError(f"input exceeds {MAX_INPUT_BYTES} bytes")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise LineageError("input is not valid UTF-8") from exc
    try:
        return json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, RecursionError) as exc:
        raise LineageError(f"invalid JSON: {exc}") from exc


def parse_jsonl_bytes(raw: bytes) -> list[dict[str, Any]]:
    if len(raw) > MAX_INPUT_BYTES:
        raise LineageError(f"dataset exceeds {MAX_INPUT_BYTES} bytes")
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        if len(line) > MAX_LINE_BYTES:
            raise LineageError(f"line {line_number} exceeds {MAX_LINE_BYTES} bytes")
        value = parse_json_bytes(line)
        if not isinstance(value, dict):
            raise LineageError(f"line {line_number} must contain a JSON object")
        records.append(value)
        if len(records) > MAX_RECORDS:
            raise LineageError(f"dataset exceeds {MAX_RECORDS} records")
    return records


def _opaque(value: Any) -> bool:
    return isinstance(value, str) and OPAQUE_ID_RE.fullmatch(value) is not None


def validate_lineage(
    manifest: dict[str, Any], records: list[dict[str, Any]]
) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(manifest, dict) or set(manifest) != {
        "schema_version", "artifacts", "citation_bindings"
    }:
        return {"valid": False, "errors": ["manifest has an invalid top-level shape"]}
    if manifest["schema_version"] != "citation-lineage/v1":
        errors.append("schema_version must be citation-lineage/v1")

    artifacts_raw = manifest["artifacts"]
    bindings_raw = manifest["citation_bindings"]
    if not isinstance(artifacts_raw, list) or len(artifacts_raw) > MAX_ARTIFACTS:
        errors.append(f"artifacts must be a list of at most {MAX_ARTIFACTS} entries")
        artifacts_raw = []
    if not isinstance(bindings_raw, list) or len(bindings_raw) > MAX_BINDINGS:
        errors.append(f"citation_bindings must be a list of at most {MAX_BINDINGS} entries")
        bindings_raw = []

    artifacts: dict[str, dict[str, Any]] = {}
    family_roots: dict[str, list[str]] = defaultdict(list)
    for index, item in enumerate(artifacts_raw):
        prefix = f"artifacts[{index}]"
        expected = {
            "artifact_id", "source_family_id", "content_sha256",
            "relation", "parent_artifact_ids", "evidence_ref",
        }
        if not isinstance(item, dict) or set(item) != expected:
            errors.append(f"{prefix} has an invalid shape")
            continue
        artifact_id = item["artifact_id"]
        family_id = item["source_family_id"]
        if not _opaque(artifact_id):
            errors.append(f"{prefix}.artifact_id must be a bounded opaque identifier")
            continue
        if artifact_id in artifacts:
            errors.append(f"{prefix}.artifact_id is duplicated")
            continue
        artifacts[artifact_id] = item
        if not _opaque(family_id):
            errors.append(f"{prefix}.source_family_id must be a bounded opaque identifier")
        digest = item["content_sha256"]
        if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            errors.append(f"{prefix}.content_sha256 must be lowercase SHA-256 hex")
        relation = item["relation"]
        if not isinstance(relation, str) or relation not in RELATIONS:
            errors.append(f"{prefix}.relation is invalid")
        parents = item["parent_artifact_ids"]
        if not isinstance(parents, list) or any(not _opaque(parent) for parent in parents):
            errors.append(f"{prefix}.parent_artifact_ids must be a list of opaque IDs")
            parents = []
        if len(parents) != len(set(parents)):
            errors.append(f"{prefix}.parent_artifact_ids contains duplicates")
        if relation == "canonical" and parents:
            errors.append(f"{prefix}: canonical artifact cannot have parents")
        if isinstance(relation, str) and relation in RELATIONS - {"canonical"} and not parents:
            errors.append(f"{prefix}: derived artifact requires at least one parent")
        if relation == "canonical" and _opaque(family_id):
            family_roots[family_id].append(artifact_id)
        if not _opaque(item["evidence_ref"]):
            errors.append(f"{prefix}.evidence_ref must be a bounded opaque reference")

    for family_id, roots in family_roots.items():
        if len(roots) != 1:
            errors.append(f"source family {family_id} must have exactly one canonical root")

    # Validate edges only after collecting all artifact IDs.
    parents_by_id: dict[str, list[str]] = {}
    for artifact_id, item in artifacts.items():
        parents = item["parent_artifact_ids"]
        if not isinstance(parents, list):
            continue
        valid_parents: list[str] = []
        for parent_id in parents:
            if parent_id not in artifacts:
                errors.append(f"artifact {artifact_id} references unknown parent {parent_id}")
                continue
            parent = artifacts[parent_id]
            if parent.get("source_family_id") != item.get("source_family_id"):
                errors.append(f"artifact {artifact_id} crosses source-family boundary to {parent_id}")
            valid_parents.append(parent_id)
        parents_by_id[artifact_id] = valid_parents

    # Every derivation chain must terminate at the one canonical root for its family.
    resolved: dict[str, str | None] = {}
    visiting: set[str] = set()

    def resolve(artifact_id: str, depth: int = 0) -> str | None:
        if depth > 256:
            errors.append(f"lineage depth exceeds 256 at artifact {artifact_id}")
            return None
        if artifact_id in resolved:
            return resolved[artifact_id]
        if artifact_id in visiting:
            errors.append(f"lineage cycle detected at artifact {artifact_id}")
            return None
        item = artifacts[artifact_id]
        if item.get("relation") == "canonical":
            resolved[artifact_id] = artifact_id
            return artifact_id
        visiting.add(artifact_id)
        roots = {resolve(parent, depth + 1) for parent in parents_by_id.get(artifact_id, [])}
        visiting.remove(artifact_id)
        roots.discard(None)
        if len(roots) != 1:
            errors.append(f"artifact {artifact_id} must resolve to exactly one canonical root")
            resolved[artifact_id] = None
            return None
        root_id = next(iter(roots))
        root = artifacts[root_id]
        if root.get("source_family_id") != item.get("source_family_id"):
            errors.append(f"artifact {artifact_id} resolves outside its source family")
            resolved[artifact_id] = None
            return None
        resolved[artifact_id] = root_id
        return root_id

    for artifact_id in artifacts:
        resolve(artifact_id)

    bindings: dict[tuple[str, str], str] = {}
    for index, binding in enumerate(bindings_raw):
        prefix = f"citation_bindings[{index}]"
        if not isinstance(binding, dict) or set(binding) != {
            "case_id", "citation_id", "artifact_id"
        }:
            errors.append(f"{prefix} has an invalid shape")
            continue
        case_id, citation_id, artifact_id = (
            binding["case_id"], binding["citation_id"], binding["artifact_id"]
        )
        if not all(_opaque(value) for value in (case_id, citation_id, artifact_id)):
            errors.append(f"{prefix} identifiers must be bounded opaque IDs")
            continue
        key = (case_id, citation_id)
        if key in bindings:
            errors.append(f"{prefix} duplicates binding for {case_id}/{citation_id}")
        else:
            bindings[key] = artifact_id
        if artifact_id not in artifacts:
            errors.append(f"{prefix} references unknown artifact {artifact_id}")

    used_bindings: set[tuple[str, str]] = set()
    seen_case_ids: set[str] = set()
    for record_index, record in enumerate(records):
        case_id = record.get("case_id") if isinstance(record, dict) else None
        evidence = record.get("evidence") if isinstance(record, dict) else None
        if not _opaque(case_id) or not isinstance(evidence, list):
            errors.append(f"dataset record {record_index} has no valid case_id/evidence list")
            continue
        if case_id in seen_case_ids:
            errors.append(f"dataset contains duplicate case_id {case_id}")
        seen_case_ids.add(case_id)
        seen_citations: set[str] = set()
        for evidence_index, item in enumerate(evidence):
            if not isinstance(item, dict):
                errors.append(f"dataset {case_id} evidence[{evidence_index}] is invalid")
                continue
            citation_id = item.get("citation_id")
            family_id = item.get("source_family_id")
            if _opaque(citation_id):
                if citation_id in seen_citations:
                    errors.append(f"dataset {case_id} contains duplicate citation_id {citation_id}")
                seen_citations.add(citation_id)
            key = (case_id, citation_id) if _opaque(citation_id) else None
            if key is None or key not in bindings:
                errors.append(f"dataset {case_id} citation {citation_id!r} has no lineage binding")
                continue
            used_bindings.add(key)
            artifact_id = bindings[key]
            artifact = artifacts.get(artifact_id)
            if artifact and artifact.get("source_family_id") != family_id:
                errors.append(
                    f"dataset {case_id} citation {citation_id} source_family_id "
                    "does not match its bound artifact"
                )

    unused = set(bindings) - used_bindings
    for case_id, citation_id in sorted(unused):
        errors.append(f"unused citation binding: {case_id}/{citation_id}")

    return {
        "valid": not errors,
        "artifact_count": len(artifacts),
        "source_family_count": len(family_roots),
        "binding_count": len(bindings),
        "dataset_record_count": len(records),
        "errors": errors,
    }


def _read_bounded(path: Path) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise LineageError(f"{path} exceeds {MAX_INPUT_BYTES} bytes")
    return raw

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="curator-maintained lineage JSON")
    parser.add_argument("dataset", type=Path, help="citation-eval JSONL dataset")
    args = parser.parse_args()
    try:
        manifest = parse_json_bytes(_read_bounded(args.manifest))
        records = parse_jsonl_bytes(_read_bounded(args.dataset))
    except (OSError, LineageError) as exc:
        print(json.dumps({"valid": False, "errors": [str(exc)]}, indent=2))
        return 1
    if not isinstance(manifest, dict):
        result = {"valid": False, "errors": ["manifest root must be an object"]}
    else:
        result = validate_lineage(manifest, records)
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
