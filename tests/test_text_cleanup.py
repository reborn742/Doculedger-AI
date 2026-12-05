import pymupdf

from app.processors.document_processor import DocumentProcessor, strip_stray_scripts

JUNK = (
    "Acme Corporation, 123 Business Avenue, New York\n"
    "Innovative Solutions. Lasting Value. চাই তা\n"
    "Invoice Number: INV-1\nInvoice Date: Apr 27, 2025\n"
    "Wireless Mouse 2 25.00 50.00\nLaptop Sleeve 1 35.00 35.00\n"
    "Subtotal: USD 85.00\nTotal: USD 85.00"
)


def test_stray_bengali_is_removed_from_english_text():
    cleaned = strip_stray_scripts(JUNK, ["eng"])
    assert "চ" not in cleaned and "তা" not in cleaned
    assert "Innovative Solutions. Lasting Value." in cleaned
    assert "Invoice Number: INV-1" in cleaned


def test_requested_language_is_kept():
    assert strip_stray_scripts(JUNK, ["eng", "ben"]) == JUNK


def test_mostly_foreign_page_is_not_touched():
    bengali_page = "চালান নম্বর ইনভয়েস মোট টাকা Total 10"
    assert strip_stray_scripts(bengali_page, ["eng"]) == bengali_page


def test_plain_english_is_unchanged():
    text = "Invoice Number: INV-1\nTotal: USD 10.00"
    assert strip_stray_scripts(text, ["eng"]) == text


def make_pdf(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in ["INVOICE", "Invoice Number: INV-77", "Invoice Date: 2026-01-05", "Total: USD 10.00"]:
        page.insert_text((72, y), line, fontsize=14)
        y += 24
    path = tmp_path / "a.pdf"
    doc.save(path)
    return path


def test_digital_text_layer_is_used_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("DOCULEDGER_FORCE_OCR", raising=False)
    result = DocumentProcessor().process(make_pdf(tmp_path))
    assert result.pages[0].extraction_method == "digital_text"


def test_force_ocr_ignores_the_text_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCULEDGER_FORCE_OCR", "true")
    result = DocumentProcessor().process(make_pdf(tmp_path))
    assert result.pages[0].extraction_method == "ocr"
