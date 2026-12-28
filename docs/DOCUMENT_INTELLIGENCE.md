# HUMANITY ONE Document Intelligence 0.1

## Purpose

Document Intelligence makes private source material searchable while preserving exact provenance. The ingestion path accepts UTF-8 plain text and Markdown, plus bounded PDF/DOCX binary uploads through the authenticated API. Original binary bytes, parser provenance, and structured source locators are retained locally and included in workspace export schema 1.5.0.

## Supported contract today

- `POST /v1/documents`: JSON body with `filename` and `content`.
- `POST /v1/documents/file?filename=...`: raw PDF/DOCX request body; `Content-Type` must match the detected format. Add `&ocr=true` to explicitly enable OCR for scanned PDF pages.
- `GET /v1/documents`: bounded metadata listing.
- `GET /v1/documents/{document_id}`: metadata and ordered chunks.
- `GET /v1/documents/{document_id}/source`: verified original PDF inline or DOCX attachment, with no-store and nosniff headers.
- `DELETE /v1/documents/{document_id}`: owner-authenticated document deletion; if memory references exist, the request must explicitly set `detach_memory_sources=true`.
- `POST /v1/documents/search`: bounded lexical search with source references.
- `POST /v1/documents/context`: bounded local context packet with source offsets.

The API requires the existing authentication boundary. Requests are limited to 1,000,000 Unicode characters. Accepted suffixes are `.txt`, `.md`, and `.markdown`. Newline endings are normalized to LF. Identical normalized content is rejected rather than silently creating duplicate documents.

Chunks target 1,200 characters with 150-character overlap and prefer newline boundaries. Every chunk stores a stable ID within its document, ordinal, exact half-open character offsets, and SHA-256 content hash. Search returns the document ID, chunk ID, offsets, filename, hashes, and bounded source excerpt. Search is lexical, not semantic, and does not establish relevance or truth.

## PDF/DOCX parser foundation

The optional `documents` dependency extra provides `pypdf` and `python-docx`. The parser module currently implements:

- A 10 MiB source-file cap and 1,000,000-character extracted-text cap.
- PDF signature validation, strict parsing, rejection of encrypted files, and a 1–100 page limit. Extracted text is labeled with its PDF page number.
- DOCX ZIP preflight: at most 256 entries, 25 MiB total expanded size, 10 MiB per entry, compression ratio at most 100:1, no encrypted entries, unsafe paths, duplicate paths, embedded objects, ActiveX, macros, external relationships, or altChunk content.
- Text-only extraction from DOCX paragraphs and tables. It does not execute macros, embedded objects, external links, or document scripts.
- SHA-256 of the original source bytes in the parser result, alongside parser identity/version and extracted text.
- Binary parsing uses protocol version 1 and is delegated to a separate worker through Linux bubblewrap. The worker receives a read-only source file and read-only application/runtime mounts, has a private network and PID namespace, no Linux capabilities, a minimal environment, and hidden host home directories and no writable access to the application workspace.

Install parser dependencies with `python -m pip install -e '.[documents]'`. Development installs include the parser dependencies through `.[dev]`. On Linux, install bubblewrap (for Debian/Ubuntu: `sudo apt-get install bubblewrap`). The binary endpoint returns HTTP 503 and does not fall back to in-process parsing when Linux bubblewrap or the required namespaces are unavailable.

**Provenance boundary:** original PDF/DOCX bytes, SHA-256, detected media type, parser identity/version, and PDF page count are stored in `document_sources` and carried by workspace export schema 1.5.0. PDF page ranges and DOCX paragraph/table-row ranges are stored as offsets into normalized extracted text, with PDF page numbers and DOCX paragraph/table/row indices. DOCX page numbers are not stable source locators; offsets must not be presented as Word page or rendered-layout coordinates.

## Parser limitations

- The parser worker applies OS limits of 12 CPU seconds, 768 MiB address space, 8 MiB output-file size, 32 open descriptors, 16 processes, and a 15-second parent-enforced wall-clock timeout. Bubblewrap provides a private network/PID namespace, read-only root/runtime/application mounts, hidden home/runtime directories, no capabilities, and a private temporary filesystem. Timeout or resource exhaustion terminates the worker; malformed or oversized output is rejected before persistence.
- This is local process isolation, not a complete container/VM security boundary or protection against kernel vulnerabilities and every host-level information disclosure. Keep the service loopback-only. On unsupported platforms or hosts where bubblewrap cannot establish the required namespaces, binary parsing fails closed with HTTP 503; there is no unsandboxed fallback.
- OCR is opt-in per upload (`POST /v1/documents/file?filename=scan.pdf&ocr=true`) and applies only to PDF. Native text is retained; pages with fewer than 20 extracted characters are rendered and OCR-processed. DOCX and ordinary uploads are unchanged.
- DOCX page numbers are not stable source locators; the parser currently preserves paragraph/table text only. Paragraph/table coordinates are used instead of inventing page numbers.
- PDF layout, tables, columns, footnotes, reading order, and complex glyph encodings may not be faithfully represented by text extraction.
- OCR uses PDFium rendering and Tesseract with English and Ukrainian language data inside the existing isolated worker. It is limited to 10 scanned pages per document, 8 megapixels per rendered page, 4 seconds per Tesseract page, 4 MiB of TSV output, 12 CPU seconds and 15 seconds wall-clock for the worker. OCR output records page number, PDFium renderer, Tesseract engine, language set, and mean word confidence (0–100); this confidence is a heuristic, not a calibrated probability or guarantee of correctness. The original PDF bytes and source SHA-256 remain unchanged. OCR does not alter or replace the original.
- No archives, legacy DOC, DOCM, XLSX, PPTX, images, HTML rendering, or executable attachments are supported.

## Data and privacy

Original text, metadata, and chunks are stored in the local SQLite workspace. Portable workspace export schema 1.5.0 includes document/chunk rows and original PDF/DOCX binary provenance; imports from 1.0.0–1.4.0 remain supported. Imports from schemas 1.0.0–1.2.0 remain supported and are upgraded with empty document tables where those records did not exist. The export integrity digest covers document content; it is not a signature or authenticity proof.

No document content is sent to a model provider. The model gateway remains disabled by default. The parser and OCR worker have no network namespace connectivity. OCR runs only when explicitly requested and entirely inside the no-network worker. No embeddings, external fetch, indexing service, or network integration is used.

## Source deletion and limitations

Document deletion removes the extracted text, chunks, and retained original binary from the active SQLite workspace in one transaction. If pending or approved memory references the document, deletion is refused unless the owner explicitly confirms `detach_memory_sources=true`; memory content remains, its document/chunk references are cleared, and an append-only `source_detached` event records the document and affected chunk IDs. The event is included in portable exports. This does not erase copies in earlier exports, backups, snapshots, or filesystem storage.

The UI opens original PDFs using the browser's PDF viewer and downloads DOCX originals; the indexed text/locator viewer remains the common fallback and is not a page-image renderer. There is no retention scheduler, malware scanning, encryption-at-rest guarantee, multi-user authorization, or independent security certification. Operators must protect the database, portable exports, and backups as sensitive personal data.
