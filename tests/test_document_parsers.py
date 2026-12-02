from __future__ import annotations

import io
import zipfile

import pytest
from docx import Document
from pypdf import PdfWriter

from humanity_os.document_parsers import (
    MAX_SOURCE_BYTES,
    ParsedDocument,
    parse_document,
)


def _docx_bytes() -> bytes:
    document = Document()
    document.add_heading("Project notes", level=1)
    document.add_paragraph("A source-preserving document parser.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Owner"
    table.rows[0].cells[1].text = "Local"
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def test_docx_extraction_preserves_text_and_source_digest():
    source = _docx_bytes()
    parsed = parse_document("../private/notes.docx", source)

    assert isinstance(parsed, ParsedDocument)
    assert parsed.filename == "notes.docx"
    assert parsed.media_type == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert "Project notes" in parsed.text
    assert "A source-preserving document parser." in parsed.text
    assert "Owner | Local" in parsed.text
    assert parsed.source_sha256
    assert parsed.parser == "python-docx"


def test_parser_rejects_unsupported_extensions_and_mismatched_signatures():
    with pytest.raises(ValueError, match="Only .pdf and .docx"):
        parse_document("notes.txt", b"plain text")
    with pytest.raises(ValueError, match="signature"):
        parse_document("fake.pdf", b"not a PDF")
    with pytest.raises(ValueError, match="malformed or unreadable"):
        parse_document("fake.docx", b"not a ZIP package")


def test_parser_enforces_source_size_limit():
    with pytest.raises(ValueError, match="10 MiB"):
        parse_document("oversized.pdf", b"x" * (MAX_SOURCE_BYTES + 1))


def test_parser_rejects_encrypted_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.encrypt("secret")
    output = io.BytesIO()
    writer.write(output)

    with pytest.raises(ValueError, match="Encrypted PDF"):
        parse_document("locked.pdf", output.getvalue())


def test_docx_rejects_external_relationships():
    source = _docx_bytes()
    original = zipfile.ZipFile(io.BytesIO(source))
    output = io.BytesIO()
    with original, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as rebuilt:
        for entry in original.infolist():
            payload = original.read(entry.filename)
            if entry.filename == "word/_rels/document.xml.rels":
                payload = payload.replace(
                    b"</Relationships>",
                    (
                        b'<Relationship Id="rId999" Type="http://schemas.openxmlformats.org/'
                        b'officeDocument/2006/relationships/hyperlink" '
                        b'Target="https://example.invalid/" TargetMode="External"/>'
                        b"</Relationships>"
                    ),
                )
            rebuilt.writestr(entry, payload)

    with pytest.raises(ValueError, match="external relationships"):
        parse_document("external.docx", output.getvalue())


def test_docx_rejects_embedded_object_entries():
    source = _docx_bytes()
    original = zipfile.ZipFile(io.BytesIO(source))
    output = io.BytesIO()
    with original, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as rebuilt:
        for entry in original.infolist():
            rebuilt.writestr(entry, original.read(entry.filename))
        rebuilt.writestr("word/embeddings/oleObject1.bin", b"not executed")

    with pytest.raises(ValueError, match="embedded objects"):
        parse_document("embedded.docx", output.getvalue())
