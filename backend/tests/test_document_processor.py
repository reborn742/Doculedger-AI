
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.processors.document_processor import DocumentProcessor


def create_pdf(path: Path, text: str = "") -> None:
    """Create a small PDF for document-processing tests."""
    document = pymupdf.open()
    page = document.new_page()

    if text:
        page.insert_text((72, 72), text)

    document.save(path)
    document.close()


def test_digital_pdf_extraction(tmp_path):
    pdf_path = tmp_path / "digital_invoice.pdf"
    expected_text = "INVOICE INV-2026-001 TOTAL 1500.00"

    create_pdf(pdf_path, expected_text)

    processor = DocumentProcessor()
    result = processor.process(pdf_path)

    assert result.success is True
    assert result.page_count == 1
    assert expected_text in result.extracted_text
    assert result.pages[0].extraction_method == "digital_text"


def test_scanned_pdf_uses_ocr(tmp_path, monkeypatch):
    pdf_path = tmp_path / "scanned_invoice.pdf"
    create_pdf(pdf_path)

    processor = DocumentProcessor()
    monkeypatch.setattr(
        processor,
        "_ocr_image",
        lambda image: "SCANNED INVOICE INV-2026-002",
    )

    result = processor.process(pdf_path)

    assert result.success is True
    assert "INV-2026-002" in result.extracted_text
    assert result.pages[0].extraction_method == "ocr"


def test_png_image_uses_ocr(tmp_path, monkeypatch):
    image_path = tmp_path / "invoice.png"

    image = Image.new("RGB", (500, 200), "white")
    image.save(image_path)

    processor = DocumentProcessor()
    monkeypatch.setattr(
        processor,
        "_ocr_image",
        lambda image: "INVOICE INV-2026-003",
    )

    result = processor.process(image_path)

    assert result.success is True
    assert "INV-2026-003" in result.extracted_text
    assert result.pages[0].extraction_method == "ocr"


def test_multipage_tiff_processing(tmp_path, monkeypatch):
    image_path = tmp_path / "multipage_invoice.tiff"

    first_page = Image.new("RGB", (300, 200), "white")
    second_page = Image.new("RGB", (300, 200), "white")

    first_page.save(
        image_path,
        save_all=True,
        append_images=[second_page],
    )

    processor = DocumentProcessor()

    call_count = {"value": 0}

    def fake_ocr(image):
        call_count["value"] += 1
        return f"TIFF PAGE {call_count['value']}"

    monkeypatch.setattr(processor, "_ocr_image", fake_ocr)

    result = processor.process(image_path)

    assert result.success is True
    assert result.page_count == 2
    assert "TIFF PAGE 1" in result.extracted_text
    assert "TIFF PAGE 2" in result.extracted_text
    assert call_count["value"] == 2


def test_unsupported_file_format(tmp_path):
    file_path = tmp_path / "invoice.txt"
    file_path.write_text("This is not a supported document.")

    processor = DocumentProcessor()
    result = processor.process(file_path)

    assert result.success is False
    assert len(result.errors) > 0


def test_empty_file(tmp_path):
    file_path = tmp_path / "empty.pdf"
    file_path.write_bytes(b"")

    processor = DocumentProcessor()
    result = processor.process(file_path)

    assert result.success is False
    assert len(result.errors) > 0


def test_corrupted_pdf(tmp_path):
    file_path = tmp_path / "corrupted.pdf"
    file_path.write_bytes(b"This is not a valid PDF document.")

    processor = DocumentProcessor()
    result = processor.process(file_path)

    assert result.success is False
    assert len(result.errors) > 0


def test_missing_file(tmp_path):
    file_path = tmp_path / "missing.pdf"

    processor = DocumentProcessor()
    result = processor.process(file_path)

    assert result.success is False
    assert len(result.errors) > 0


def test_invalid_dpi():
    with pytest.raises(ValueError, match="DPI"):
        DocumentProcessor(dpi=50)


def test_real_tesseract_invoice_recognition(tmp_path):
    image_path = tmp_path / "ocr_invoice.png"

    image = Image.new("RGB", (1400, 300), "white")
    draw = ImageDraw.Draw(image)

    font = ImageFont.truetype(
        r"C:\Windows\Fonts\arial.ttf",
        64,
    )

    draw.text(
        (50, 80),
        "INVOICE INV-2026-001 TOTAL 1500.00",
        fill="black",
        font=font,
    )

    image.save(image_path)

    processor = DocumentProcessor(ocr_language="eng")
    result = processor.process(image_path)

    assert result.success is True
    assert "INV-2026-001" in result.extracted_text
    assert "1500.00" in result.extracted_text
