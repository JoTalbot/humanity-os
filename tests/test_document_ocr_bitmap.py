from types import SimpleNamespace

import pytest

from humanity_os.document_ocr import MAX_OCR_PIXELS_PER_PAGE, _bitmap_to_pgm


def test_bitmap_to_pgm_discards_row_padding():
    bitmap = SimpleNamespace(
        width=2,
        height=2,
        stride=4,
        n_channels=1,
        mode="L",
        buffer=bytes((1, 2, 99, 99, 3, 4, 99, 99)),
    )

    assert _bitmap_to_pgm(bitmap) == b"P5\\n2 2\\n255\\n\\x01\\x02\\x03\\x04"


def test_bitmap_to_pgm_rejects_non_grayscale_and_truncated_buffers():
    bitmap = SimpleNamespace(
        width=2, height=1, stride=6, n_channels=3, mode="BGR", buffer=bytes(6)
    )
    with pytest.raises(ValueError, match="grayscale"):
        _bitmap_to_pgm(bitmap)

    bitmap.n_channels = 1
    bitmap.mode = "L"
    bitmap.buffer = bytes((1, 2))
    with pytest.raises(ValueError, match="truncated"):
        _bitmap_to_pgm(bitmap)


def test_bitmap_to_pgm_rejects_oversized_images():
    bitmap = SimpleNamespace(
        width=MAX_OCR_PIXELS_PER_PAGE + 1,
        height=1,
        stride=MAX_OCR_PIXELS_PER_PAGE + 1,
        n_channels=1,
        mode="L",
        buffer=b"",
    )
    with pytest.raises(ValueError, match="grayscale"):
        _bitmap_to_pgm(bitmap)
