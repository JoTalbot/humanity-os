"""Bubblewrap child entry point for bounded PDF/DOCX extraction and opt-in OCR."""
from __future__ import annotations

import json
import os
import resource
import sys


def _apply_limits() -> None:
    mib = 1024 * 1024
    limits = (
        (resource.RLIMIT_CPU, (12, 13)),
        (resource.RLIMIT_AS, (768 * mib, 768 * mib)),
        (resource.RLIMIT_FSIZE, (8 * mib, 8 * mib)),
        (resource.RLIMIT_NOFILE, (32, 32)),
        (resource.RLIMIT_NPROC, (16, 16)),
        (resource.RLIMIT_CORE, (0, 0)),
    )
    for resource_id, requested in limits:
        current_soft, current_hard = resource.getrlimit(resource_id)
        requested_soft, requested_hard = requested
        bounded_hard = (
            requested_hard if current_hard == resource.RLIM_INFINITY
            else min(requested_hard, current_hard)
        )
        bounded_soft = (
            requested_soft if current_soft == resource.RLIM_INFINITY
            else min(requested_soft, current_soft)
        )
        resource.setrlimit(resource_id, (min(bounded_soft, bounded_hard), bounded_hard))


def main() -> int:
    _apply_limits()
    sys.path.insert(0, os.path.dirname(__file__))
    request_bytes = sys.stdin.buffer.read(2049)
    if len(request_bytes) > 2048:
        return 2
    try:
        request = json.loads(request_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 2
    if (
        not isinstance(request, dict)
        or set(request) != {"protocol_version", "filename", "ocr_enabled"}
    ):
        return 2
    if type(request["protocol_version"]) is not int or request["protocol_version"] != 2:
        return 2
    filename = request["filename"]
    ocr_enabled = request["ocr_enabled"]
    if not isinstance(filename, str) or len(filename) > 255 or type(ocr_enabled) is not bool:
        return 2
    if ocr_enabled and not filename.lower().endswith(".pdf"):
        return 2

    source_path = "/input/source"
    try:
        if not os.path.isfile(source_path) or os.path.getsize(source_path) > 10 * 1024 * 1024:
            return 2
        with open(source_path, "rb") as stream:
            source = stream.read(10 * 1024 * 1024 + 1)
        if not source or len(source) > 10 * 1024 * 1024:
            return 2

        if ocr_enabled:
            from document_ocr import parse_pdf_with_ocr

            parsed = parse_pdf_with_ocr(filename, source)
        else:
            from document_parsers import parse_document

            parsed = parse_document(filename, source)
        response = {
            "protocol_version": 2,
            "filename": parsed.filename,
            "media_type": parsed.media_type,
            "text": parsed.text,
            "source_sha256": parsed.source_sha256,
            "parser": parsed.parser,
            "parser_version": parsed.parser_version,
            "page_count": parsed.page_count,
            "source_locators": parsed.source_locators or [],
        }
        encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > 8 * 1024 * 1024:
            return 3
        sys.stdout.buffer.write(encoded)
        sys.stdout.buffer.flush()
        return 0
    except ValueError:
        return 5
    except Exception:  # noqa: BLE001 - keep parser internals behind the worker protocol
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
