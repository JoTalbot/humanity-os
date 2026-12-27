"""Research prototype for bounded OCR manifest and sample-file ingestion."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path, PurePosixPath

MAX_MANIFEST_BYTES = 1_000_000
MAX_SAMPLE_FILE_BYTES = 100_000
MAX_TOTAL_SAMPLE_BYTES = 2_000_000
MAX_SAMPLES = 100


def _read_bounded_utf8(path: Path, limit: int, label: str) -> tuple[str, int]:
    """Read at most limit + 1 bytes, independent of file metadata."""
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


def _read_beneath_root(
    root_fd: int, relative: str, limit: int, label: str
) -> tuple[str, int]:
    """Open each path component relative to a pinned directory, refusing symlinks."""
    if (
        not isinstance(relative, str)
        or not relative
        or "\x00" in relative
        or "\\" in relative
    ):
        raise ValueError(f"{label} must be a safe relative path")
    path = PurePosixPath(relative)
    parts = path.parts
    if path.is_absolute() or not parts or any(part in (".", "..") for part in parts):
        raise ValueError(f"{label} must remain inside the manifest directory")
    if (
        os.open not in os.supports_dir_fd
        or not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
    ):
        raise ValueError("secure directory-relative opens are unsupported")

    current_fd = os.dup(root_fd)
    file_fd = None
    try:
        for component in parts[:-1]:
            next_fd = os.open(
                component,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=current_fd,
            )
            os.close(current_fd)
            current_fd = next_fd
        file_fd = os.open(
            parts[-1],
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=current_fd,
        )
        if not stat.S_ISREG(os.fstat(file_fd).st_mode):
            raise ValueError(f"{label} must be a regular file")
        with os.fdopen(file_fd, "rb") as stream:
            file_fd = None
            payload = stream.read(limit + 1)
    except OSError as exc:
        raise ValueError(f"{label} could not be safely opened") from exc
    finally:
        os.close(current_fd)
        if file_fd is not None:
            os.close(file_fd)

    if len(payload) > limit:
        raise ValueError(f"{label} exceeds {limit} bytes")
    try:
        return payload.decode("utf-8"), len(payload)
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} must be UTF-8") from exc


def load_bounded_manifest(manifest_path: str | Path) -> list[dict[str, str]]:
    """Load bounded inputs beneath a pinned manifest directory; POSIX openat semantics."""
    manifest = Path(manifest_path).expanduser().resolve()
    root = manifest.parent
    raw_manifest, _ = _read_bounded_utf8(
        manifest, MAX_MANIFEST_BYTES, "OCR manifest"
    )
    try:
        document = json.loads(raw_manifest)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("OCR manifest must contain valid, bounded JSON") from exc
    entries = document.get("samples") if isinstance(document, dict) else None
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_SAMPLES:
        raise ValueError(f"OCR manifest must contain 1..{MAX_SAMPLES} samples")

    if os.open not in os.supports_dir_fd or not hasattr(os, "O_DIRECTORY"):
        raise ValueError("secure directory-relative opens are unsupported")
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as exc:
        raise ValueError("OCR manifest directory could not be opened") from exc

    samples = []
    total_bytes = 0
    try:
        for entry in entries:
            if not isinstance(entry, dict):
                raise TypeError("Each OCR sample must be an object")
            language = entry.get("language")
            if (
                not isinstance(language, str)
                or not language.strip()
                or len(language) > 35
            ):
                raise ValueError("Each OCR sample must declare a valid language tag")
            sample = {"language": language}
            for field in ("reference_file", "recognized_file"):
                relative = entry.get(field)
                if not isinstance(relative, str) or not relative:
                    raise ValueError(f"Each OCR sample must declare {field}")
                remaining = MAX_TOTAL_SAMPLE_BYTES - total_bytes
                effective_limit = min(MAX_SAMPLE_FILE_BYTES, remaining)
                if effective_limit < 0:
                    raise ValueError(
                        f"OCR sample files exceed {MAX_TOTAL_SAMPLE_BYTES} aggregate bytes"
                    )
                try:
                    content, byte_count = _read_beneath_root(
                        root_fd, relative, effective_limit, f"OCR {field}"
                    )
                except ValueError as exc:
                    if effective_limit < MAX_SAMPLE_FILE_BYTES and "exceeds" in str(exc):
                        raise ValueError(
                            f"OCR sample files exceed {MAX_TOTAL_SAMPLE_BYTES} aggregate bytes"
                        ) from exc
                    raise
                total_bytes += byte_count
                sample[field.removesuffix("_file")] = content
            samples.append(sample)
    finally:
        os.close(root_fd)
    return samples
