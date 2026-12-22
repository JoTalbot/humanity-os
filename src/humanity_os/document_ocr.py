"""Opt-in, resource-bounded OCR for scanned PDF pages.

This module is called only inside the bubblewrap document worker. It never writes
the original PDF and records page-level confidence as provenance metadata.
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
import subprocess
import tempfile
from pathlib import Path

from pypdf import PdfReader

try:
    from document_parsers import (
        MAX_EXTRACTED_CHARS,
        MAX_PDF_PAGES,
        PARSER_VERSION,
        ParsedDocument,
        _normalize_text,
    )
except ModuleNotFoundError:
    from humanity_os.document_parsers import (
        MAX_EXTRACTED_CHARS,
        MAX_PDF_PAGES,
        PARSER_VERSION,
        ParsedDocument,
        _normalize_text,
    )


MAX_OCR_PAGES = 10
MAX_TSV_OUTPUT_BYTES = 4 * 1024 * 1024
MAX_OCR_PIXELS_PER_PAGE = 8_000_000
OCR_DPI_SCALE = 1.5
OCR_TIMEOUT_SECONDS = 4
OCR_LANGUAGES = "eng+ukr"
TESSERACT_DATA = "/usr/share/tesseract-ocr/5/tessdata"


def _recognize_page(image: bytes) -> tuple[str, float]:
    """Run Tesseract TSV mode and return recognized words plus mean word confidence."""
    executable = "/usr/bin/tesseract"
    if not Path(executable).is_file() or not Path(TESSERACT_DATA).is_dir():
        raise RuntimeError("OCR is unavailable: install Tesseract with English and Ukrainian data")
    try:
        with tempfile.TemporaryFile(mode="w+b") as output:
            subprocess.run(
                [
                    executable, "stdin", "stdout", "--tessdata-dir", TESSERACT_DATA,
                    "-l", OCR_LANGUAGES, "--psm", "3", "tsv",
                ],
                input=image,
                stdout=output,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=OCR_TIMEOUT_SECONDS,
                env={"HOME": "/tmp", "OMP_THREAD_LIMIT": "1"},
            )
            output.seek(0)
            tsv = output.read(MAX_TSV_OUTPUT_BYTES + 1)
        if len(tsv) > MAX_TSV_OUTPUT_BYTES:
            raise RuntimeError("OCR engine output exceeded the 4 MiB limit")
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("The isolated OCR engine failed or exceeded its time limit") from exc

    try:
        rows = csv.DictReader(io.StringIO(tsv.decode("utf-8")), delimiter="\t")
        words: list[str] = []
        confidences: list[float] = []
        for row in rows:
            word = (row.get("text") or "").strip()
            try:
                confidence = float(row.get("conf", "-1"))
            except ValueError:
                continue
            if word and confidence >= 0:
                words.append(word)
                confidences.append(confidence)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise RuntimeError("OCR engine returned malformed output") from exc
    if not words:
        return "", 0.0
    return " ".join(words), round(sum(confidences) / len(confidences), 2)


def _bitmap_to_pgm(bitmap) -> bytes:
    """Encode a bounded PDFium grayscale bitmap as binary PGM for Tesseract."""
    width = bitmap.width
    height = bitmap.height
    stride = bitmap.stride
    if (
        width <= 0 or height <= 0 or width * height > MAX_OCR_PIXELS_PER_PAGE
        or stride < width or bitmap.n_channels != 1 or bitmap.mode != "L"
    ):
        raise ValueError("Rendered OCR bitmap must be a bounded grayscale image")

    buffer = bytes(bitmap.buffer)
    if len(buffer) < stride * height:
        raise ValueError("Rendered OCR bitmap buffer is truncated")
    pixels = b"".join(
        buffer[row * stride:row * stride + width] for row in range(height)
    )
    return f"P5\\n{width} {height}\\n255\\n".encode("ascii") + pixels


def parse_pdf_with_ocr(filename: str, data: bytes) -> ParsedDocument:
    """Extract native PDF text and OCR only pages with no usable text."""
    if not data.startswith(b"%PDF-"):
        raise ValueError("File signature does not match PDF")
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise RuntimeError("OCR requires the optional PDFium dependency") from exc

    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValueError("Encrypted PDF files are not supported")
        page_count = len(reader.pages)
        if page_count < 1 or page_count > MAX_PDF_PAGES:
            raise ValueError("PDF must contain between 1 and 100 pages")
        rendered = pdfium.PdfDocument(data)
        if len(rendered) != page_count:
            raise ValueError("PDF page count changed during OCR preflight")

        parts: list[str] = []
        locators: list[dict] = []
        offset = 0
        ocr_pages = 0
        for index, page in enumerate(reader.pages):
            page_text = (page.extract_text() or "").replace("\x00", "").strip()
            ocr_confidence: float | None = None
            if len(page_text) < 20:
                ocr_pages += 1
                if ocr_pages > MAX_OCR_PAGES:
                    raise ValueError("OCR is limited to 10 scanned pages per document")
                image_page = rendered[index]
                page_width, page_height = image_page.get_size()
                if (
                    not math.isfinite(page_width) or not math.isfinite(page_height)
                    or page_width <= 0 or page_height <= 0
                ):
                    raise ValueError("PDF page dimensions are invalid")
                estimated_pixels = (
                    int(page_width * OCR_DPI_SCALE) * int(page_height * OCR_DPI_SCALE)
                )
                if estimated_pixels > MAX_OCR_PIXELS_PER_PAGE:
                    raise ValueError("Rendered OCR page exceeds the 8-megapixel limit")
                bitmap = image_page.render(scale=OCR_DPI_SCALE, grayscale=True)
                image = _bitmap_to_pgm(bitmap)
                page_text, ocr_confidence = _recognize_page(image)
            page_text = "\n".join(
                line.rstrip() for line in page_text.replace("\r", "\n").split("\n")
            ).strip()
            if not page_text:
                continue
            segment = f"[Page {index + 1}]\n{page_text}"
            start = offset + (2 if parts else 0)
            end = start + len(segment)
            locator = {
                "kind": "pdf_page_ocr" if ocr_confidence is not None else "pdf_page",
                "page": index + 1,
                "start_offset": start,
                "end_offset": end,
            }
            if ocr_confidence is not None:
                locator.update({
                    "ocr_engine": "tesseract",
                    "ocr_renderer": "pdfium",
                    "ocr_languages": OCR_LANGUAGES,
                    "ocr_confidence": ocr_confidence,
                })
            locators.append(locator)
            parts.append(segment)
            offset = end
            if offset > MAX_EXTRACTED_CHARS:
                raise ValueError("Extracted text exceeds the 1,000,000 character limit")
        rendered.close()
        text = _normalize_text("\n\n".join(parts))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDF could not be processed safely by the OCR pipeline") from exc

    return ParsedDocument(
        filename=Path(filename).name,
        media_type="application/pdf",
        text=text,
        source_sha256=hashlib.sha256(data).hexdigest(),
        parser="pypdf+tesseract" if ocr_pages else "pypdf",
        parser_version=PARSER_VERSION,
        page_count=page_count,
        source_locators=locators,
    )
