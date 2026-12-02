"""Bounded local extraction for PDF and DOCX source files.

This module never executes document content or performs network access. Parsing is
still an attack surface; callers must keep the service loopback-only and should
run untrusted files in an OS-isolated worker before enabling remote deployments.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

MAX_SOURCE_BYTES = 10 * 1024 * 1024
MAX_EXTRACTED_CHARS = 1_000_000
MAX_PDF_PAGES = 100
MAX_DOCX_ENTRIES = 256
MAX_DOCX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
MAX_DOCX_ENTRY_BYTES = 10 * 1024 * 1024
MAX_DOCX_COMPRESSION_RATIO = 100
PARSER_VERSION = "0.1.0"


@dataclass(frozen=True)
class ParsedDocument:
    filename: str
    media_type: str
    text: str
    source_sha256: str
    parser: str
    parser_version: str
    page_count: int | None = None
    source_locators: list[dict] | None = None


def _safe_filename(filename: str) -> tuple[str, str]:
    safe = PurePosixPath(filename.replace("\\", "/")).name.strip()
    suffix = PurePosixPath(safe).suffix.lower()
    if not safe or suffix not in {".pdf", ".docx"}:
        raise ValueError("Only .pdf and .docx source files are supported")
    return safe, suffix


def _validate_source(filename: str, data: bytes) -> tuple[str, str]:
    safe, suffix = _safe_filename(filename)
    if not isinstance(data, bytes) or not data:
        raise ValueError("Source file must contain bytes")
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError("Source file exceeds the 10 MiB limit")
    return safe, suffix


def _normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n")).strip()
    if not text:
        raise ValueError("No extractable text found; scanned files require a separate OCR workflow")
    if len(text) > MAX_EXTRACTED_CHARS:
        raise ValueError("Extracted text exceeds the 1,000,000 character limit")
    if "\x00" in text:
        raise ValueError("Extracted text contains a NUL character")
    return text


def _parse_pdf(filename: str, data: bytes, source_hash: str) -> ParsedDocument:
    if not data.startswith(b"%PDF-"):
        raise ValueError("File signature does not match PDF")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("Install the optional 'documents' extra to parse PDF files") from exc

    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValueError("Encrypted PDF files are not supported")
        page_count = len(reader.pages)
        if page_count < 1 or page_count > MAX_PDF_PAGES:
            raise ValueError("PDF must contain between 1 and 100 pages")
        extracted: list[str] = []
        locators: list[dict] = []
        total = 0
        for index, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
            page_text = "\n".join(line.rstrip() for line in page_text.split("\n")).strip()
            if page_text:
                segment = f"[Page {index}]\n{page_text}"
                start = total + (2 if extracted else 0)
                end = start + len(segment)
                locators.append({
                    "kind": "pdf_page", "page": index,
                    "start_offset": start, "end_offset": end,
                })
                total = end
                if total > MAX_EXTRACTED_CHARS:
                    raise ValueError("Extracted text exceeds the 1,000,000 character limit")
                extracted.append(segment)
        text = _normalize_text("\n\n".join(extracted))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDF could not be parsed safely") from exc

    return ParsedDocument(
        filename=filename,
        media_type="application/pdf",
        text=text,
        source_sha256=source_hash,
        parser="pypdf",
        parser_version=PARSER_VERSION,
        page_count=page_count,
        source_locators=locators,
    )


def _preflight_docx(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_DOCX_ENTRIES:
                raise ValueError("DOCX package contains too many archive entries")
            total_uncompressed = 0
            names: set[str] = set()
            for entry in entries:
                name = entry.filename
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts or "\\" in name:
                    raise ValueError("DOCX package contains an unsafe archive path")
                if name in names:
                    raise ValueError("DOCX package contains duplicate archive paths")
                names.add(name)
                if entry.flag_bits & 0x1:
                    raise ValueError("Encrypted DOCX packages are not supported")
                if entry.file_size > MAX_DOCX_ENTRY_BYTES:
                    raise ValueError("DOCX package entry exceeds the 10 MiB limit")
                total_uncompressed += entry.file_size
                if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise ValueError("DOCX package expands beyond the 25 MiB limit")
                if entry.file_size and entry.compress_size == 0:
                    raise ValueError("DOCX package contains an invalid compressed entry")
                if (
                    entry.compress_size
                    and entry.file_size / entry.compress_size > MAX_DOCX_COMPRESSION_RATIO
                ):
                    raise ValueError("DOCX package compression ratio exceeds the safety limit")
                if entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                    raise ValueError("DOCX package uses an unsupported compression method")
                if name.startswith(("word/embeddings/", "word/activeX/")):
                    raise ValueError("DOCX embedded objects and ActiveX content are not supported")
                if name.lower().endswith("vbaproject.bin"):
                    raise ValueError("DOCX macro content is not supported")

            required = {"[Content_Types].xml", "word/document.xml"}
            if not required.issubset(names):
                raise ValueError("File is not a valid DOCX package")

            for name in names:
                if name.endswith(".rels"):
                    relationship_xml = archive.read(name)
                    relationship_xml = relationship_xml.lower()
                    if (
                        b'targetmode="external"' in relationship_xml
                        or b"targetmode='external'" in relationship_xml
                    ):
                        raise ValueError("DOCX external relationships are not supported")
                if name.endswith(".xml"):
                    xml = archive.read(name)
                    if b"<w:altChunk" in xml or b":altChunk" in xml:
                        raise ValueError("DOCX embedded HTML/altChunk content is not supported")
    except ValueError:
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ValueError("DOCX package is malformed or unreadable") from exc


def _parse_docx(filename: str, data: bytes, source_hash: str) -> ParsedDocument:
    _preflight_docx(data)
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError("Install the optional 'documents' extra to parse DOCX files") from exc

    try:
        document = Document(io.BytesIO(data))
        parts: list[str] = []
        locators: list[dict] = []
        offset = 0

        def append_part(value: str, locator: dict) -> None:
            nonlocal offset
            value = value.replace("\r\n", "\n").replace("\r", "\n")
            value = "\n".join(line.rstrip() for line in value.split("\n")).strip()
            if not value:
                return
            start = offset + (1 if parts else 0)
            end = start + len(value)
            locators.append({**locator, "start_offset": start, "end_offset": end})
            parts.append(value)
            offset = end

        for paragraph_index, paragraph in enumerate(document.paragraphs):
            append_part(paragraph.text, {"kind": "docx_paragraph", "paragraph": paragraph_index})
        for table_index, table in enumerate(document.tables):
            for row_index, row in enumerate(table.rows):
                cells = [cell.text.strip() for cell in row.cells]
                append_part(
                    " | ".join(cells),
                    {
                        "kind": "docx_table_row",
                        "table": table_index,
                        "row": row_index,
                        "cells": [{"cell": index, "text": value} for index, value in enumerate(cells)],
                    },
                )
        text = _normalize_text("\n".join(parts))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("DOCX document could not be parsed safely") from exc

    return ParsedDocument(
        filename=filename,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        text=text,
        source_sha256=source_hash,
        parser="python-docx",
        parser_version=PARSER_VERSION,
        source_locators=locators,
    )


def parse_document(filename: str, data: bytes) -> ParsedDocument:
    """Extract bounded text from a PDF or DOCX without executing document content."""
    safe_name, suffix = _validate_source(filename, data)
    source_hash = hashlib.sha256(data).hexdigest()
    if suffix == ".pdf":
        return _parse_pdf(safe_name, data, source_hash)
    return _parse_docx(safe_name, data, source_hash)
