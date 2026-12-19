from pathlib import Path
from types import SimpleNamespace

import pytest

from kyc_pipeline.documents.ocr import UnsupportedDocumentError, check_file, to_ocr_result


def word(confidence):
    return SimpleNamespace(confidence=confidence)


def test_ocr_result_has_text_pages_and_mean_confidence():
    result = SimpleNamespace(
        content="Name: Test User\nDate of Birth: 01/01/1990",
        pages=[
            SimpleNamespace(words=[word(0.9), word(0.8)]),
            SimpleNamespace(words=[word(1.0)]),
        ],
    )
    ocr = to_ocr_result(result, Path("data/sample/id_card.pdf"))

    assert ocr.text.startswith("Name: Test User")
    assert ocr.page_count == 2
    assert ocr.ocr_confidence == 0.9
    assert ocr.source_path == "data/sample/id_card.pdf"


def test_missing_word_confidences_are_skipped():
    result = SimpleNamespace(content="x", pages=[SimpleNamespace(words=[word(None), word(0.5)])])
    assert to_ocr_result(result, Path("a.pdf")).ocr_confidence == 0.5


def test_empty_result_has_no_confidence():
    result = SimpleNamespace(content=None, pages=None)
    ocr = to_ocr_result(result, Path("a.pdf"))
    assert ocr.text == ""
    assert ocr.page_count == 0
    assert ocr.ocr_confidence is None


def test_check_file_rejects_unsupported_type(tmp_path):
    path = tmp_path / "notes.docx"
    path.write_bytes(b"x")
    with pytest.raises(UnsupportedDocumentError, match="Unsupported file type"):
        check_file(path)


def test_check_file_rejects_empty_file(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"")
    with pytest.raises(UnsupportedDocumentError, match="empty"):
        check_file(path)


def test_check_file_rejects_large_file(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"x" * 2048)
    with pytest.raises(UnsupportedDocumentError, match="limit"):
        check_file(path, max_file_mb=0.001)


def test_check_file_accepts_normal_scan(tmp_path):
    path = tmp_path / "scan.JPG"
    path.write_bytes(b"x" * 100)
    check_file(path)
