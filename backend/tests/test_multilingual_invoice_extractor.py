
from decimal import Decimal

import pytest

from app.extraction.invoice_extractor import InvoiceExtractor
from app.processors.document_processor import (
    DEFAULT_OCR_LANGUAGE,
    SUPPORTED_OCR_LANGUAGES,
    DocumentProcessor,
)


@pytest.fixture
def extractor():
    return InvoiceExtractor()


def test_exactly_ten_ocr_languages_are_configured():
    assert len(SUPPORTED_OCR_LANGUAGES) == 10

    assert set(SUPPORTED_OCR_LANGUAGES) == {
        "eng",
        "spa",
        "fra",
        "por",
        "deu",
        "ita",
        "nld",
        "ara",
        "ben",
        "chi_sim",
    }

    # English only by default; the other nine languages are opt-in through
    # DOCULEDGER_OCR_LANGUAGES.
    assert DEFAULT_OCR_LANGUAGE == "eng"
    assert set(DEFAULT_OCR_LANGUAGE.split("+")) <= set(SUPPORTED_OCR_LANGUAGES)


@pytest.mark.parametrize(
    ("language",),
    [
        ("eng",),
        ("spa",),
        ("fra",),
        ("por",),
        ("deu",),
        ("ita",),
        ("nld",),
        ("ara",),
        ("ben",),
        ("chi_sim",),
    ],
)
def test_each_supported_ocr_language_can_be_selected(language):
    processor = DocumentProcessor(ocr_language=language)

    assert processor.ocr_language == language


def test_unsupported_ocr_language_is_rejected():
    with pytest.raises(ValueError, match="Unsupported OCR"):
        DocumentProcessor(ocr_language="eng+rus")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12,20", Decimal("12.20")),
        ("1.234,56", Decimal("1234.56")),
        ("1,234.56", Decimal("1234.56")),
        ("1 234,56", Decimal("1234.56")),
        ("1250.50", Decimal("1250.50")),
        ("(1.250,50)", Decimal("-1250.50")),
        ("2,500.75", Decimal("2500.75")),
    ],
)
def test_localized_amount_parsing(raw, expected):
    assert InvoiceExtractor._parse_amount(raw) == expected


def test_extract_portuguese_invoice(extractor):
    text = """
    Fatura No: PT-2026-001
    Data: 15-12-2026
    Fornecedor: Empresa Exemplo
    Cliente: Cliente Exemplo
    Base tributÃ¡vel: 9,92
    IVA: 2,28
    Valor Total: 12,20 EUR
    """

    result = extractor.extract(text, "portuguese.pdf")

    assert result.invoice.invoice_number == "PT-2026-001"
    assert result.invoice.invoice_date == "2026-12-15"
    assert result.invoice.supplier_name == "Empresa Exemplo"
    assert result.invoice.customer_name == "Cliente Exemplo"
    assert result.invoice.subtotal == Decimal("9.92")
    assert result.invoice.tax == Decimal("2.28")
    assert result.invoice.total == Decimal("12.20")
    assert result.invoice.currency == "EUR"


def test_extract_spanish_invoice(extractor):
    text = """
    Factura No: ES-001
    Fecha: 2026-12-01
    Proveedor: Empresa Ejemplo
    Cliente: Cliente Ejemplo
    Base imponible: 100,00
    IVA: 21,00
    Importe total: 121,00 EUR
    """

    result = extractor.extract(text, "spanish.pdf")

    assert result.invoice.invoice_number == "ES-001"
    assert result.invoice.supplier_name == "Empresa Ejemplo"
    assert result.invoice.subtotal == Decimal("100.00")
    assert result.invoice.tax == Decimal("21.00")
    assert result.invoice.total == Decimal("121.00")


def test_extract_french_invoice(extractor):
    text = """
    Facture No: FR-001
    Date: 01-12-2026
    Fournisseur: Exemple SARL
    Client: Client Exemple
    Sous-total: 100,00
    TVA: 20,00
    Montant total: 120,00 EUR
    """

    result = extractor.extract(text, "french.pdf")

    assert result.invoice.invoice_number == "FR-001"
    assert result.invoice.invoice_date == "2026-12-01"
    assert result.invoice.supplier_name == "Exemple SARL"
    assert result.invoice.subtotal == Decimal("100.00")
    assert result.invoice.tax == Decimal("20.00")
    assert result.invoice.total == Decimal("120.00")


def test_extract_german_invoice(extractor):
    text = """
    Rechnungsnummer: DE-001
    Rechnungsdatum: 2026-12-01
    Lieferant: Beispiel GmbH
    Kunde: Kunde Beispiel
    Zwischensumme: 100,00
    MwSt: 19,00
    Gesamtbetrag: 119,00 EUR
    """

    result = extractor.extract(text, "german.pdf")

    assert result.invoice.invoice_number == "DE-001"
    assert result.invoice.supplier_name == "Beispiel GmbH"
    assert result.invoice.subtotal == Decimal("100.00")
    assert result.invoice.tax == Decimal("19.00")
    assert result.invoice.total == Decimal("119.00")


def test_extract_italian_invoice(extractor):
    text = """
    Numero fattura: IT-001
    Data: 2026-12-01
    Fornitore: Esempio SRL
    Cliente: Cliente Esempio
    Imponibile: 100,00
    Imposta: 22,00
    Totale fattura: 122,00 EUR
    """

    result = extractor.extract(text, "italian.pdf")

    assert result.invoice.invoice_number == "IT-001"
    assert result.invoice.supplier_name == "Esempio SRL"
    assert result.invoice.subtotal == Decimal("100.00")
    assert result.invoice.total == Decimal("122.00")


def test_extract_dutch_invoice(extractor):
    text = """
    Factuurnummer: NL-001
    Factuurdatum: 2026-12-01
    Leverancier: Voorbeeld BV
    Klant: Klant Voorbeeld
    Subtotaal: 100,00
    BTW: 21,00
    Totaalbedrag: 121,00 EUR
    """

    result = extractor.extract(text, "dutch.pdf")

    assert result.invoice.invoice_number == "NL-001"
    assert result.invoice.supplier_name == "Voorbeeld BV"
    assert result.invoice.subtotal == Decimal("100.00")
    assert result.invoice.total == Decimal("121.00")


def test_extract_chinese_invoice(extractor):
    text = """
    å‘ç¥¨å·ç : CN-001
    å¼€ç¥¨æ—¥æœŸ: 2026-12-01
    ä¾›åº”å•†: ç¤ºä¾‹å…¬å¸
    å®¢æˆ·åç§°: ç¤ºä¾‹å®¢æˆ·
    å°è®¡: 100.00
    å¢žå€¼ç¨Ž: 13.00
    åˆè®¡: 113.00 CNY
    """

    result = extractor.extract(text, "chinese.pdf")

    assert result.invoice.invoice_number == "CN-001"
    assert result.invoice.invoice_date == "2026-12-01"
    assert result.invoice.supplier_name == "示例公司"
    assert result.invoice.customer_name == "示例客户"
    assert result.invoice.subtotal == Decimal("100.00")
    assert result.invoice.tax == Decimal("13.00")
    assert result.invoice.total == Decimal("113.00")
    assert result.invoice.currency == "CNY"


def test_ambiguous_date_is_not_guessed(extractor):
    result = extractor.extract(
        "Invoice Date: 03/04/2026",
        "ambiguous.pdf",
    )

    assert result.invoice.invoice_date is None
    assert "invoice_date" in result.uncertain_fields


def test_corrupted_year_is_not_silently_corrected(extractor):
    result = extractor.extract(
        "Data: 9020-11-04",
        "corrupted-date.pdf",
    )

    assert result.invoice.invoice_date is None
    assert "invoice_date" in result.uncertain_fields
