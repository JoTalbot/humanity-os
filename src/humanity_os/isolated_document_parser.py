"""Resource-limited, network-isolated PDF/DOCX parsing and opt-in OCR."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from humanity_os.document_parsers import (
    MAX_EXTRACTED_CHARS,
    MAX_PDF_PAGES,
    MAX_SOURCE_BYTES,
    PARSER_VERSION,
    ParsedDocument,
    _safe_filename,
)

MAX_WORKER_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_WORKER_LOCATORS = 20_000
WORKER_TIMEOUT_SECONDS = 15
TESSDATA_DIR = Path("/usr/share/tesseract-ocr/5/tessdata")


def _sandbox_command(source_path: Path, *, ocr_enabled: bool = False) -> list[str]:
    """Build a bubblewrap command; raise rather than falling back unsandboxed."""
    if platform.system() != "Linux":
        raise RuntimeError("Binary document parsing is disabled: Linux bubblewrap is required")
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise RuntimeError("Binary document parsing is disabled: install bubblewrap to enable isolation")
    if ocr_enabled and (
        shutil.which("tesseract") != "/usr/bin/tesseract" or not TESSDATA_DIR.is_dir()
    ):
            raise RuntimeError(
                "OCR is unavailable: install Tesseract with English and Ukrainian language data"
            )

    prefix = Path(sys.prefix).absolute()
    executable = Path(sys.executable).absolute()
    try:
        relative_executable = executable.relative_to(prefix)
    except ValueError as exc:
        raise RuntimeError("Binary document parsing is disabled: Python runtime cannot be isolated") from exc

    base_prefix = Path(sys.base_prefix).absolute()
    if base_prefix == Path("/"):
        raise RuntimeError("Binary document parsing is disabled: unsafe Python runtime layout")

    package_dir = Path(__file__).resolve().parent
    worker_path = "/app/document_parser_worker.py"
    command = [
        bwrap,
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--dir", "/runtime",
        "--ro-bind", str(prefix), "/runtime",
        *(
            ["--ro-bind", "/usr", "/usr"]
            if ocr_enabled and base_prefix != Path("/usr") else []
        ),
        "--ro-bind", str(base_prefix), str(base_prefix),
        *[
            argument
            for mount in (Path("/lib"), Path("/lib64"), Path("/usr/lib"))
            if mount.exists() and mount != base_prefix
            for argument in ("--ro-bind", str(mount), str(mount))
        ],
        "--dir", "/app",
        "--ro-bind", str(package_dir), "/app",
        "--dir", "/input",
        "--ro-bind", str(source_path), "/input/source",
        "--tmpfs", "/home",
        "--tmpfs", "/root",
        "--tmpfs", "/run",
        "--tmpfs", "/var/tmp",
        "--tmpfs", "/tmp",
        "--tmpfs", "/sys",
        "--proc", "/proc",
        "--dev", "/dev",
        "--chdir", "/tmp",
        "--cap-drop", "ALL",
        "--clearenv",
        "--setenv", "HOME", "/tmp",
        "--setenv", "TMPDIR", "/tmp",
        "--setenv", "PATH", "/runtime/bin:/usr/bin:/bin",
        "--setenv", "LANG", "C.UTF-8",
        *(
            ["--setenv", "TESSDATA_PREFIX", str(TESSDATA_DIR)]
            if ocr_enabled else []
        ),
        "/runtime/" + relative_executable.as_posix(),
        "-I",
        worker_path,
    ]
    return command


def _validate_worker_result(
    payload: bytes, filename: str, source: bytes
) -> ParsedDocument:
    if not payload or len(payload) > MAX_WORKER_OUTPUT_BYTES:
        raise RuntimeError("Parser worker returned an empty or oversized response")
    try:
        value = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Parser worker returned an invalid response") from exc

    expected_keys = {
        "protocol_version", "filename", "media_type", "text", "source_sha256", "parser",
        "parser_version", "page_count", "source_locators",
    }
    if not isinstance(value, dict) or set(value) != expected_keys:
        raise RuntimeError("Parser worker response does not match the protocol")
    if type(value["protocol_version"]) is not int or value["protocol_version"] != 2:
        raise RuntimeError("Parser worker protocol version is unsupported")

    safe_filename, suffix = _safe_filename(filename)
    media_type = (
        "application/pdf" if suffix == ".pdf"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    allowed_parsers = {"pypdf", "pypdf+tesseract"} if suffix == ".pdf" else {"python-docx"}
    if value["filename"] != safe_filename or value["media_type"] != media_type:
        raise RuntimeError("Parser worker returned mismatched source metadata")
    if (
        not isinstance(value["parser"], str)
        or value["parser"] not in allowed_parsers
        or value["parser_version"] != PARSER_VERSION
    ):
        raise RuntimeError("Parser worker returned an unexpected parser identity")
    if value["source_sha256"] != hashlib.sha256(source).hexdigest():
        raise RuntimeError("Parser worker source hash does not match the uploaded bytes")

    text = value["text"]
    if not isinstance(text, str) or not text or len(text) > MAX_EXTRACTED_CHARS or "\x00" in text:
        raise RuntimeError("Parser worker returned invalid or oversized extracted text")

    page_count = value["page_count"]
    if suffix == ".pdf":
        if type(page_count) is not int or not 1 <= page_count <= MAX_PDF_PAGES:
            raise RuntimeError("Parser worker returned an invalid PDF page count")
    elif page_count is not None:
        raise RuntimeError("Parser worker returned a page count for a DOCX source")

    locators = value["source_locators"]
    if not isinstance(locators, list) or not locators or len(locators) > MAX_WORKER_LOCATORS:
        raise RuntimeError("Parser worker returned invalid source locators")
    previous_end = 0
    for locator in locators:
        if not isinstance(locator, dict):
            raise TypeError("Parser worker returned an invalid source locator")
        start, end = locator.get("start_offset"), locator.get("end_offset")
        if type(start) is not int or type(end) is not int or not previous_end <= start < end <= len(text):
            raise RuntimeError("Parser worker returned an out-of-range source locator")
        previous_end = end
        kind = locator.get("kind")
        if suffix == ".pdf":
            page = locator.get("page")
            if type(page) is not int or not 1 <= page <= page_count:
                raise RuntimeError("Parser worker returned an invalid PDF locator")
            if kind == "pdf_page_ocr":
                if value["parser"] != "pypdf+tesseract":
                    raise RuntimeError("OCR locator does not match parser identity")
                confidence = locator.get("ocr_confidence")
                if (
                    locator.get("ocr_engine") != "tesseract"
                    or locator.get("ocr_renderer") != "pdfium"
                    or locator.get("ocr_languages") != "eng+ukr"
                    or isinstance(confidence, bool)
                    or not isinstance(confidence, (int, float))
                    or not 0 <= confidence <= 100
                ):
                    raise RuntimeError("Parser worker returned invalid OCR provenance")
            elif kind == "pdf_page":
                if set(locator) != {"kind", "page", "start_offset", "end_offset"}:
                    raise RuntimeError("Parser worker returned unexpected native PDF locator metadata")
            else:
                raise RuntimeError("Parser worker returned an unsupported PDF locator")
        elif kind == "docx_paragraph":
            if type(locator.get("paragraph")) is not int or locator["paragraph"] < 0:
                raise RuntimeError("Parser worker returned an invalid DOCX paragraph locator")
        elif kind == "docx_table_row":
            if (
                type(locator.get("table")) is not int or locator["table"] < 0
                or type(locator.get("row")) is not int or locator["row"] < 0
                or not isinstance(locator.get("cells"), list)
                or len(locator["cells"]) > 256
            ):
                raise RuntimeError("Parser worker returned an invalid DOCX table locator")
            for index, cell in enumerate(locator["cells"]):
                if (
                    not isinstance(cell, dict) or cell.get("cell") != index
                    or not isinstance(cell.get("text"), str)
                    or len(cell["text"]) > MAX_EXTRACTED_CHARS
                ):
                    raise RuntimeError("Parser worker returned invalid DOCX cell metadata")
        else:
            raise RuntimeError("Parser worker returned an unsupported DOCX locator")

    return ParsedDocument(
        filename=safe_filename,
        media_type=media_type,
        text=text,
        source_sha256=value["source_sha256"],
        parser=value["parser"],
        parser_version=PARSER_VERSION,
        page_count=page_count,
        source_locators=locators,
    )


def parse_document_isolated(
    filename: str, data: bytes, *, ocr_enabled: bool = False
) -> ParsedDocument:
    """Parse one bounded source in bubblewrap; OCR requires explicit opt-in."""
    safe_filename, suffix = _safe_filename(filename)
    if type(ocr_enabled) is not bool:
        raise TypeError("ocr_enabled must be a boolean")
    if ocr_enabled and suffix != ".pdf":
        raise ValueError("OCR is supported only for PDF files")
    if not isinstance(data, bytes) or not data or len(data) > MAX_SOURCE_BYTES:
        raise ValueError("Source file must contain 1 byte to 10 MiB")

    with tempfile.TemporaryDirectory(prefix="humanity-os-parser-") as directory:
        os.chmod(directory, 0o700)
        source_path = Path(directory) / "source"
        source_path.write_bytes(data)
        os.chmod(source_path, 0o600)
        command = _sandbox_command(source_path, ocr_enabled=ocr_enabled)
        request = json.dumps(
            {
                "protocol_version": 2,
                "filename": safe_filename,
                "ocr_enabled": ocr_enabled,
            },
            separators=(",", ":"),
        ).encode()

        with tempfile.TemporaryFile(mode="w+b") as output:
            try:
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    start_new_session=True,
                    env={"PATH": "/usr/bin:/bin"},
                )
            except OSError as exc:
                raise RuntimeError("Could not start the isolated document parser") from exc

            try:
                process.communicate(input=request, timeout=WORKER_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired as exc:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                raise RuntimeError("Document parser exceeded its 15-second time limit") from exc

            if process.returncode == 5:
                raise ValueError("Document could not be parsed safely")
            if process.returncode != 0:
                raise RuntimeError("Isolated document parser failed or exceeded an OS resource limit")
            output.seek(0)
            payload = output.read(MAX_WORKER_OUTPUT_BYTES + 1)
            if len(payload) > MAX_WORKER_OUTPUT_BYTES:
                raise RuntimeError("Parser worker output exceeded the 8 MiB limit")
            return _validate_worker_result(payload, safe_filename, data)
