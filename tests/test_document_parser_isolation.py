from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from humanity_os import isolated_document_parser as isolated
from humanity_os.document_parsers import PARSER_VERSION



def _scanned_pdf_fixture() -> bytes:
    import zlib

    ocr_font = {
        "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
        "B": ("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
        "C": (".####", "#....", "#....", "#....", "#....", "#....", ".####"),
        "E": ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
        "H": ("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
        "I": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"),
        "M": ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
        "N": ("#...#", "##..#", "##..#", "#.#.#", "#..##", "#..##", "#...#"),
        "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
        "R": ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
        "S": (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
        "T": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
        "U": ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
        "Y": ("#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."),
        "1": ("..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."),
        "2": (".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"),
        "3": ("####.", "....#", "....#", ".###.", "....#", "....#", "####."),
        "4": ("...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."),
        "5": ("#####", "#....", "#....", "####.", "....#", "....#", "####."),
        " ": (".....", ".....", ".....", ".....", ".....", ".....", "....."),
    }

    newline = bytes((10,))
    text = "HUMANITY OCR TEST 12345"
    scale, width, height = 16, 2400, 600
    pixels = bytearray(bytes((255,)) * (width * height))
    text_width = len(text) * 6 * scale - scale
    left = (width - text_width) // 2
    top = (height - 7 * scale) // 2
    for char_index, char in enumerate(text):
        for row, pattern in enumerate(ocr_font[char]):
            for column, pixel in enumerate(pattern):
                if pixel == "#":
                    x0 = left + (char_index * 6 + column) * scale
                    y0 = top + row * scale
                    for y in range(y0, y0 + scale):
                        start = y * width + x0
                        pixels[start:start + scale] = bytes((0,)) * scale

    image_data = zlib.compress(bytes(pixels))
    content_stream = b"q 1600 0 0 400 0 0 cm /Im0 Do Q"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1600 400] "
         b"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>"),
        (
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Interpolate true /Length {len(image_data)} >>"
        ).encode() + newline + b"stream" + newline + image_data + newline + b"endstream",
        (
            f"<< /Length {len(content_stream)} >>"
        ).encode() + newline + b"stream" + newline + content_stream + newline + b"endstream",
    ]
    output = bytearray(b"%PDF-1.4" + newline + bytes((37, 226, 227, 207, 211)) + newline)
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj".encode() + newline + obj + newline + b"endobj" + newline)
    xref_offset = len(output)
    output.extend(f"xref{newline.decode()}0 {len(offsets)}".encode() + newline)
    output.extend(b"0000000000 65535 f " + newline)
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n ".encode() + newline)
    output.extend(
        f"trailer{newline.decode()}<< /Size {len(offsets)} /Root 1 0 R >>".encode()
        + newline + f"startxref{newline.decode()}{xref_offset}".encode()
        + newline + b"%%EOF" + newline
    )
    return bytes(output)

def _valid_pdf_result(source: bytes = b"pdf bytes") -> bytes:
    value = {
        "protocol_version": 2,
        "filename": "source.pdf",
        "media_type": "application/pdf",
        "text": "[Page 1]\nA grounded source.",
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "parser": "pypdf",
        "parser_version": PARSER_VERSION,
        "page_count": 1,
        "source_locators": [
            {"kind": "pdf_page", "page": 1, "start_offset": 0, "end_offset": 27}
        ],
    }
    value["text"] = "[Page 1]\nA grounded source."
    value["source_locators"][0]["end_offset"] = len(value["text"])
    return json.dumps(value).encode()


def test_worker_result_validation_preserves_verified_source_metadata():
    source = b"pdf bytes"
    parsed = isolated._validate_worker_result(_valid_pdf_result(source), "source.pdf", source)
    assert parsed.filename == "source.pdf"
    assert parsed.parser == "pypdf"
    assert parsed.source_sha256 == hashlib.sha256(source).hexdigest()
    assert parsed.source_locators[0]["page"] == 1


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda value: value.update(source_sha256="0" * 64), "source hash"),
        (lambda value: value.update(parser="unexpected"), "parser identity"),
        (lambda value: value.update(protocol_version=1), "protocol version"),
        (lambda value: value.update(text=""), "extracted text"),
        (
            lambda value: value["source_locators"][0].update(end_offset=9999),
            "out-of-range",
        ),
        (lambda value: value.update(extra="untrusted"), "protocol"),
    ],
)
def test_worker_result_rejects_untrusted_or_malformed_payloads(mutate, message):
    source = b"pdf bytes"
    value = json.loads(_valid_pdf_result(source))
    mutate(value)
    with pytest.raises(RuntimeError, match=message):
        isolated._validate_worker_result(json.dumps(value).encode(), "source.pdf", source)



def test_worker_result_accepts_page_level_ocr_provenance():
    source = b"pdf bytes"
    value = json.loads(_valid_pdf_result(source))
    value["parser"] = "pypdf+tesseract"
    value["source_locators"][0].update({
        "kind": "pdf_page_ocr",
        "ocr_engine": "tesseract",
        "ocr_renderer": "pdfium",
        "ocr_languages": "eng+ukr",
        "ocr_confidence": 87.5,
    })
    parsed = isolated._validate_worker_result(json.dumps(value).encode(), "source.pdf", source)
    assert parsed.parser == "pypdf+tesseract"
    assert parsed.source_locators[0]["ocr_confidence"] == 87.5


def test_worker_result_rejects_invalid_ocr_confidence():
    source = b"pdf bytes"
    value = json.loads(_valid_pdf_result(source))
    value["parser"] = "pypdf+tesseract"
    value["source_locators"][0].update({
        "kind": "pdf_page_ocr",
        "ocr_engine": "tesseract",
        "ocr_renderer": "pdfium",
        "ocr_languages": "eng+ukr",
        "ocr_confidence": 101,
    })
    with pytest.raises(RuntimeError, match="OCR provenance"):
        isolated._validate_worker_result(json.dumps(value).encode(), "source.pdf", source)


def test_tesseract_tsv_output_is_parsed_with_word_confidence(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from humanity_os import document_ocr

    tessdata = tmp_path / "tessdata"
    tessdata.mkdir()
    monkeypatch.setattr(document_ocr, "TESSERACT_DATA", str(tessdata))
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Path, "is_dir", lambda self: True)
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num"
        "\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t90.0\tHumanity\n"
        "5\t1\t1\t1\t1\t2\t10\t0\t10\t10\t80.0\tOS\n"
    )
    def fake_tesseract(*args, **kwargs):
        kwargs["stdout"].write(tsv.encode())
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(document_ocr.subprocess, "run", fake_tesseract)
    text, confidence = document_ocr._recognize_page(b"png")
    assert text == "Humanity OS"
    assert confidence == 85.0




def test_tesseract_output_is_bounded_before_tsv_parsing(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from humanity_os import document_ocr

    tessdata = tmp_path / "tessdata"
    tessdata.mkdir()
    monkeypatch.setattr(document_ocr, "TESSERACT_DATA", str(tessdata))
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Path, "is_dir", lambda self: True)

    def oversized_output(*args, **kwargs):
        kwargs["stdout"].write(b"x" * (document_ocr.MAX_TSV_OUTPUT_BYTES + 1))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(document_ocr.subprocess, "run", oversized_output)
    with pytest.raises(RuntimeError, match="4 MiB"):
        document_ocr._recognize_page(b"png")


def test_pdf_ocr_pipeline_records_page_confidence_without_changing_source(monkeypatch):
    import sys
    from types import SimpleNamespace

    from humanity_os import document_ocr

    class SourcePage:
        def extract_text(self):
            return ""

    class Bitmap:
        width = 100
        height = 100
        stride = 100
        n_channels = 1
        mode = "L"
        buffer = bytes(100 * 100)

    class RenderPage:
        def get_size(self):
            return (100, 100)

        def render(self, scale, grayscale=False):
            assert scale == document_ocr.OCR_DPI_SCALE
            assert grayscale is True
            return Bitmap()

    class RenderedPdf:
        def __init__(self, data):
            self.pages = [RenderPage()]

        def __len__(self):
            return len(self.pages)

        def __getitem__(self, index):
            return self.pages[index]

        def close(self):
            pass

    class Reader:
        def __init__(self, stream, strict):
            self.is_encrypted = False
            self.pages = [SourcePage()]

    monkeypatch.setattr(document_ocr, "PdfReader", Reader)
    monkeypatch.setitem(sys.modules, "pypdfium2", SimpleNamespace(PdfDocument=RenderedPdf))
    monkeypatch.setattr(document_ocr, "_recognize_page", lambda image: ("Scanned evidence", 92.5))
    source = b"%PDF-1.7 source bytes"
    parsed = document_ocr.parse_pdf_with_ocr("scan.pdf", source)
    assert parsed.text == "[Page 1]\nScanned evidence"
    assert parsed.source_sha256 == hashlib.sha256(source).hexdigest()
    assert parsed.parser == "pypdf+tesseract"
    assert parsed.source_locators[0]["page"] == 1
    assert parsed.source_locators[0]["ocr_confidence"] == 92.5


def test_ocr_page_pixel_limit_is_enforced(monkeypatch):
    import sys
    from types import SimpleNamespace

    from humanity_os import document_ocr

    class SourcePage:
        def extract_text(self):
            return ""

    class Bitmap:
        width = 4000
        height = 3000

    class RenderPage:
        def get_size(self):
            return (4000, 3000)

        def render(self, scale):
            return Bitmap()

    class RenderedPdf:
        def __init__(self, data):
            self.pages = [RenderPage()]

        def __len__(self):
            return len(self.pages)

        def __getitem__(self, index):
            return self.pages[index]

        def close(self):
            pass

    class Reader:
        def __init__(self, stream, strict):
            self.is_encrypted = False
            self.pages = [SourcePage()]

    monkeypatch.setattr(document_ocr, "PdfReader", Reader)
    monkeypatch.setitem(sys.modules, "pypdfium2", SimpleNamespace(PdfDocument=RenderedPdf))
    with pytest.raises(ValueError, match="8-megapixel"):
        document_ocr.parse_pdf_with_ocr("scan.pdf", b"%PDF-1.7 source bytes")


def test_ocr_request_is_rejected_for_docx():
    with pytest.raises(ValueError, match="only for PDF"):
        isolated.parse_document_isolated("source.docx", b"docx", ocr_enabled=True)


def test_worker_result_rejects_oversized_response():
    with pytest.raises(RuntimeError, match="oversized"):
        isolated._validate_worker_result(
            b" " * (isolated.MAX_WORKER_OUTPUT_BYTES + 1), "source.pdf", b"source"
        )


def test_parser_fails_closed_without_linux_bubblewrap(monkeypatch):
    monkeypatch.setattr(isolated.platform, "system", lambda: "Linux")
    monkeypatch.setattr(isolated.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="install bubblewrap"):
        isolated.parse_document_isolated("source.pdf", b"%PDF-1.7")


def test_parser_fails_closed_on_non_linux_hosts(monkeypatch):
    monkeypatch.setattr(isolated.platform, "system", lambda: "Windows")
    with pytest.raises(RuntimeError, match="Linux bubblewrap"):
        isolated.parse_document_isolated("source.pdf", b"%PDF-1.7")


def test_bubblewrap_command_enforces_network_and_filesystem_boundaries(monkeypatch, tmp_path):
    monkeypatch.setattr(isolated.platform, "system", lambda: "Linux")
    monkeypatch.setattr(isolated.shutil, "which", lambda _: "/usr/bin/bwrap")
    monkeypatch.setattr(isolated.sys, "prefix", "/usr")
    monkeypatch.setattr(isolated.sys, "executable", "/usr/bin/python3")
    command = isolated._sandbox_command(tmp_path / "source")
    assert "--unshare-net" in command
    assert "--unshare-pid" in command
    assert "--unshare-ipc" in command
    assert "--cap-drop" in command and "ALL" in command
    assert "--clearenv" in command
    assert "--ro-bind" in command
    assert "--tmpfs" in command
    assert not any(
        command[index:index + 3] == ["--ro-bind", "/", "/"]
        for index in range(len(command) - 2)
    )
    assert [
        "--ro-bind", str(Path(isolated.sys.base_prefix)), str(Path(isolated.sys.base_prefix))
    ] in [
        command[index:index + 3] for index in range(len(command) - 2)
    ]
    assert "/input/source" in command
    assert "/app/document_parser_worker.py" in command
    assert "source" not in command[-1]



def test_ocr_sandbox_mounts_system_runtime_without_host_root(monkeypatch, tmp_path):
    monkeypatch.setattr(isolated.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        isolated.shutil, "which",
        lambda name: {"bwrap": "/usr/bin/bwrap", "tesseract": "/usr/bin/tesseract"}.get(name),
    )
    monkeypatch.setattr(isolated.sys, "prefix", "/opt/venv")
    monkeypatch.setattr(isolated.sys, "executable", "/opt/venv/bin/python")
    monkeypatch.setattr(isolated.sys, "base_prefix", "/usr/local")
    tessdata = tmp_path / "tessdata"
    tessdata.mkdir()
    monkeypatch.setattr(isolated, "TESSDATA_DIR", tessdata)
    command = isolated._sandbox_command(tmp_path / "source", ocr_enabled=True)
    triples = [command[index:index + 3] for index in range(len(command) - 2)]
    assert ["--ro-bind", "/usr", "/usr"] in triples
    assert ["--ro-bind", "/usr/local", "/usr/local"] in triples
    assert "--unshare-net" in command
    assert ["--setenv", "TESSDATA_PREFIX", str(tessdata)] in [
        command[index:index + 3] for index in range(len(command) - 2)
    ]
    assert ["--ro-bind", "/", "/"] not in triples


def test_worker_timeout_kills_and_reaps_process_group(monkeypatch):
    killed = []

    class TimedOutProcess:
        pid = 43210
        returncode = None

        def communicate(self, input, timeout):
            raise isolated.subprocess.TimeoutExpired("bwrap", timeout)

        def wait(self):
            self.returncode = -9
            return self.returncode

    monkeypatch.setattr(isolated, "_sandbox_command", lambda *args, **kwargs: ["bwrap"])
    monkeypatch.setattr(isolated.subprocess, "Popen", lambda *args, **kwargs: TimedOutProcess())
    monkeypatch.setattr(isolated.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(RuntimeError, match="15-second"):
        isolated.parse_document_isolated("source.pdf", b"%PDF-1.7")
    assert killed == [(43210, isolated.signal.SIGKILL)]


def test_worker_rejects_nonzero_exit_and_cleans_temporary_input(monkeypatch, tmp_path):
    observed = {}

    class FailedProcess:
        pid = 43211
        returncode = 9

        def communicate(self, input, timeout):
            observed["request"] = input

    def fake_popen(command, **kwargs):
        observed["source_paths"] = [item for item in command if item.endswith("/source")]
        observed["directory"] = observed["source_paths"][0].rsplit("/", 1)[0]
        return FailedProcess()

    monkeypatch.setattr(isolated, "_sandbox_command", lambda source, **kwargs: [
        "bwrap", str(source)
    ])
    monkeypatch.setattr(isolated.subprocess, "Popen", fake_popen)
    with pytest.raises(RuntimeError, match="resource limit"):
        isolated.parse_document_isolated("source.pdf", b"%PDF-1.7")
    assert observed["request"] == b'{"protocol_version":2,"filename":"source.pdf","ocr_enabled":false}'
    assert not Path(observed["directory"]).exists()


def test_worker_output_overflow_is_rejected(monkeypatch):
    class NoisyProcess:
        pid = 43212
        returncode = 0

        def communicate(self, input, timeout):
            output.write(b"x" * (isolated.MAX_WORKER_OUTPUT_BYTES + 1))

    def fake_popen(command, **kwargs):
        nonlocal output
        output = kwargs["stdout"]
        return NoisyProcess()

    output = None
    monkeypatch.setattr(isolated, "_sandbox_command", lambda *args, **kwargs: ["bwrap"])
    monkeypatch.setattr(isolated.subprocess, "Popen", fake_popen)
    with pytest.raises(RuntimeError, match="output exceeded"):
        isolated.parse_document_isolated("source.pdf", b"%PDF-1.7")


@pytest.mark.skipif(not shutil.which("bwrap"), reason="bubblewrap is not installed")
def test_real_bubblewrap_worker_parses_docx():
    import io

    from docx import Document

    output = io.BytesIO()
    document = Document()
    document.add_paragraph("Isolated parser integration test.")
    document.save(output)
    parsed = isolated.parse_document_isolated("isolated.docx", output.getvalue())
    assert parsed.parser == "python-docx"
    assert "Isolated parser integration test." in parsed.text



@pytest.mark.skipif(
    not shutil.which("bwrap")
    or not shutil.which("tesseract")
    or not Path("/usr/share/tesseract-ocr/5/tessdata").is_dir(),
    reason="bubblewrap and Tesseract language data are required",
)
def test_real_isolated_ocr_extracts_scanned_pdf_and_retains_provenance():
    source = _scanned_pdf_fixture()

    parsed = isolated.parse_document_isolated(
        "scanned.pdf", source, ocr_enabled=True
    )
    assert parsed.parser == "pypdf+tesseract"
    assert parsed.source_sha256 == hashlib.sha256(source).hexdigest()
    assert "HUMANITY" in parsed.text.upper()
    from humanity_os.ocr_evaluation import evaluate_samples

    recognized_text = parsed.text.removeprefix("[Page 1]").strip()
    metrics = evaluate_samples([{
        "language": "en",
        "reference": "HUMANITY OCR TEST 12345",
        "recognized": recognized_text,
    }])["overall"]
    assert metrics["cer"] <= 0.15
    assert metrics["wer"] <= 0.25
    locator = parsed.source_locators[0]
    assert locator["kind"] == "pdf_page_ocr"
    assert locator["page"] == 1
    assert 0 <= locator["ocr_confidence"] <= 100


def test_worker_parse_error_remains_a_client_validation_error(monkeypatch):
    class InvalidDocumentProcess:
        pid = 43213
        returncode = 5

        def communicate(self, input, timeout):
            return None

    monkeypatch.setattr(isolated, "_sandbox_command", lambda *args, **kwargs: ["bwrap"])
    monkeypatch.setattr(
        isolated.subprocess, "Popen", lambda *args, **kwargs: InvalidDocumentProcess()
    )
    with pytest.raises(ValueError, match="could not be parsed safely"):
        isolated.parse_document_isolated("source.pdf", b"%PDF-1.7")
