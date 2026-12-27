"""Research prototype for bounded OCR manifest and sample-file ingestion."""
from __future__ import annotations

import json
from pathlib import Path

MAX_MANIFEST_BYTES = 1_000_000
MAX_SAMPLE_FILE_BYTES = 100_000
MAX_TOTAL_SAMPLE_BYTES = 2_000_000
MAX_SAMPLES = 100


def _read_bounded_utf8(path: Path, limit: int, label: str) -> tuple[str, int]:
    """Read at most limit + 1 bytes so growth after metadata checks cannot bypass the cap."""
    try:
        with path.open("rb") as stream:
            payload = stream.read(limit + 1)
    except OSError as exc:
        raise ValueError(f"{label} could not be read") from exc
    if len(payload) > limit:
        raise ValueError(f"{label} exceeds {limit} bytes")
    try:
        return payload.decode("utf-8"), len(payload)
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} must be UTF-8") from exc


def load_bounded_manifest(manifest_path: str | Path) -> list[dict[str, str]]:
    """Load a bounded JSON manifest and bounded text files beneath its directory."""
    manifest = Path(manifest_path).expanduser().resolve()
    root = manifest.parent
    raw_manifest, _ = _read_bounded_utf8(
        manifest, MAX_MANIFEST_BYTES, "OCR manifest"
    )
    try:
        document = json.loads(raw_manifest)
    except json.JSONDecodeError as exc:
        raise ValueError("OCR manifest must contain valid JSON") from exc
    entries = document.get("samples") if isinstance(document, dict) else None
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_SAMPLES:
        raise ValueError(f"OCR manifest must contain 1..{MAX_SAMPLES} samples")

    samples = []
    total_bytes = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Each OCR sample must be an object")
        language = entry.get("language")
        if not isinstance(language, str) or not language.strip() or len(language) > 35:
            raise ValueError("Each OCR sample must declare a valid language tag")
        sample = {"language": language}
        for field in ("reference_file", "recognized_file"):
            relative = entry.get(field)
            if not isinstance(relative, str) or not relative:
                raise ValueError(f"Each OCR sample must declare {field}")
            candidate = (root / relative).resolve()
            if not candidate.is_relative_to(root) or not candidate.is_file():
                raise ValueError(f"OCR sample file must remain inside the manifest directory: {field}")
            content, byte_count = _read_bounded_utf8(
                candidate, MAX_SAMPLE_FILE_BYTES, f"OCR {field}"
            )
            total_bytes += byte_count
            if total_bytes > MAX_TOTAL_SAMPLE_BYTES:
                raise ValueError(
                    f"OCR sample files exceed {MAX_TOTAL_SAMPLE_BYTES} aggregate bytes"
                )
            sample[field.removesuffix("_file")] = content
        samples.append(sample)
    return samples
