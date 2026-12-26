"""Probe source-file identity versus extracted-text deduplication.

This research probe exercises DocumentStore.create_binary with the in-process
parser deliberately substituted for the isolated worker. It is not a sandbox
or security-boundary test.
"""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import tempfile
from pathlib import Path

from docx import Document

from humanity_os import document_parsers, documents
from humanity_os.documents import DocumentStore

MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
BODY = "The same extracted evidence text is retained."


def make_docx(title: str) -> bytes:
    source = Document()
    source.add_paragraph(BODY)
    source.core_properties.title = title
    output = io.BytesIO()
    source.save(output)
    return output.getvalue()


def parse_in_process(
    filename: str, data: bytes, *, ocr_enabled: bool = False
):
    """Match the existing persistence-contract test's parser substitution."""
    del ocr_enabled
    return document_parsers.parse_document(filename, data)


def main() -> None:
    first = make_docx("Original source title")
    second = make_docx("Revised source title")
    parsed_first = document_parsers.parse_document("first.docx", first)
    parsed_second = document_parsers.parse_document("second.docx", second)

    assert parsed_first.text == parsed_second.text
    assert parsed_first.source_sha256 != parsed_second.source_sha256

    # Match the existing persistence-contract test fixture. This isolates
    # DocumentStore semantics; it intentionally does not test bubblewrap.
    documents.parse_document_isolated = parse_in_process

    with tempfile.TemporaryDirectory(prefix="humanity-os-source-identity-") as tmp:
        database = Path(tmp) / "identity.sqlite3"
        store = DocumentStore(database)
        created = store.create_binary("first.docx", first, MEDIA_TYPE)
        duplicate_rejected = False
        duplicate_message = None
        try:
            store.create_binary("second.docx", second, MEDIA_TYPE)
        except ValueError as exc:
            duplicate_rejected = True
            duplicate_message = str(exc)

        with sqlite3.connect(database) as connection:
            document_count = connection.execute(
                "SELECT COUNT(*) FROM documents"
            ).fetchone()[0]
            source_count = connection.execute(
                "SELECT COUNT(*) FROM document_sources"
            ).fetchone()[0]
            retained_source_hashes = [
                row[0] for row in connection.execute(
                    "SELECT source_sha256 FROM document_sources"
                )
            ]

        assert duplicate_rejected
        assert document_count == 1
        assert source_count == 1
        assert retained_source_hashes == [parsed_first.source_sha256]

        print(json.dumps({
            "probe": "binary source identity versus extracted-text identity",
            "source_bytes": {"first": len(first), "second": len(second)},
            "source_sha256": {
                "first": parsed_first.source_sha256,
                "second": parsed_second.source_sha256,
                "equal": parsed_first.source_sha256 == parsed_second.source_sha256,
            },
            "extracted_text_sha256": hashlib.sha256(
                parsed_first.text.encode("utf-8")
            ).hexdigest(),
            "extracted_text_equal": parsed_first.text == parsed_second.text,
            "second_source_rejected_as_duplicate": duplicate_rejected,
            "duplicate_message": duplicate_message,
            "persisted_documents": document_count,
            "persisted_source_records": source_count,
            "retained_source_sha256": retained_source_hashes[0],
            "document_id": created["id"],
            "interpretation": (
                "Distinct binary source bytes that normalize to identical "
                "extracted text share documents.content_hash identity; the "
                "second source provenance record is not retained."
            ),
            "limits": [
                "Synthetic DOCX metadata-only variation.",
                "In-process parser substitution; no bubblewrap validation.",
                "No production corpus, user impact, or operational frequency measured.",
            ],
        }, indent=2))


if __name__ == "__main__":
    main()
