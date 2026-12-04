
from decimal import Decimal

import pytest

from app.extraction.invoice_extractor import InvoiceExtractor


@pytest.fixture
def extractor():
    return InvoiceExtractor()


def test_extract_complete_invoice(extractor):
    text = """
    Invoice Number: INV-2026-001
    Invoice Date: 2026-12-01
    Supplier: ABC Traders
    Customer: XYZ Corporation
    Paper A4 10 100.00 1000.00
    Subtotal: BDT 1,000.00
    VAT: BDT 150.00
    Grand Total: BDT 1,150.00
    """

    result = extractor.extract(text, "invoice.pdf")

    assert result.invoice.invoice_number == "INV-2026-001"
    assert result.invoice.invoice_date == "2026-12-01"
    assert result.invoice.supplier_name == "ABC Traders"
    assert result.invoice.customer_name == "XYZ Corporation"
    assert result.invoice.subtotal == Decimal("1000.00")
    assert result.invoice.tax == Decimal("150.00")
    assert result.invoice.total == Decimal("1150.00")
    assert result.invoice.currency == "BDT"

    assert len(result.invoice.line_items) == 1
    assert result.invoice.line_items[0].description == "Paper A4"
    assert result.invoice.line_items[0].quantity == Decimal("10")
    assert result.invoice.line_items[0].unit_price == Decimal("100.00")
    assert result.invoice.line_items[0].amount == Decimal("1000.00")

    assert result.missing_fields == []
    assert result.uncertain_fields == []


def test_missing_fields_are_not_invented(extractor):
    text = """
    Invoice Number: INV-002
    Total: 500.00
    """

    result = extractor.extract(text, "partial.pdf")

    assert result.invoice.invoice_number == "INV-002"
    assert result.invoice.total == Decimal("500.00")
    assert result.invoice.supplier_name is None
    assert result.invoice.customer_name is None
    assert result.invoice.invoice_date is None
    assert result.invoice.subtotal is None
    assert result.invoice.tax is None
    assert result.invoice.currency is None
    assert result.invoice.line_items == []

    assert "supplier_name" in result.missing_fields
    assert "customer_name" in result.missing_fields
    assert "invoice_date" in result.missing_fields


def test_extract_invoice_date(extractor):
    text = "Invoice Date: 15-Dec-2026"

    result = extractor.extract(text, "date.pdf")

    assert result.invoice.invoice_date == "2026-12-15"
    assert "invoice_date" not in result.uncertain_fields


def test_ambiguous_date_is_flagged(extractor):
    text = "Invoice Date: 03/04/2026"

    result = extractor.extract(text, "date.pdf")

    assert result.invoice.invoice_date is None
    assert "invoice_date" in result.uncertain_fields
    assert "invoice_date" not in result.missing_fields


def test_extract_line_items(extractor):
    text = """
    Invoice Number: INV-003
    Paper A4 2 100.00 200.00
    Printer Ink 1 800.00 800.00
    Total: 1000.00
    """

    result = extractor.extract(text, "items.pdf")

    assert len(result.invoice.line_items) == 2

    first_item = result.invoice.line_items[0]

    assert first_item.description == "Paper A4"
    assert first_item.quantity == Decimal("2")
    assert first_item.unit_price == Decimal("100.00")
    assert first_item.amount == Decimal("200.00")
    assert first_item.source_text is not None

    second_item = result.invoice.line_items[1]

    assert second_item.description == "Printer Ink"
    assert second_item.quantity == Decimal("1")
    assert second_item.unit_price == Decimal("800.00")
    assert second_item.amount == Decimal("800.00")


def test_ambiguous_dollar_currency_is_not_assigned(extractor):
    text = """
    Invoice Number: INV-004
    Total: $1,000.00
    """

    result = extractor.extract(text, "dollar.pdf")

    assert result.invoice.currency is None
    assert "currency" in result.uncertain_fields


def test_explicit_currency_code_takes_precedence_over_header_symbol(extractor):
    text = """
    $ www.acmecorp.com
    Invoice Number: INV-2025-0427
    Currency: USD
    Subtotal: $166.00
    Total: $199.20
    """

    result = extractor.extract(text, "currency-priority.pdf")

    assert result.invoice.currency == "USD"
    assert "currency" not in result.uncertain_fields


def test_extract_euro_currency(extractor):
    text = """
    Invoice Number: INV-005
    Total: €500.00
    """

    result = extractor.extract(text, "euro.pdf")

    assert result.invoice.currency == "EUR"


def test_extract_evidence_for_identified_fields(extractor):
    text = """
    Invoice Number: INV-006
    Supplier: ABC Traders
    """

    result = extractor.extract(text, "evidence.pdf")

    evidence_fields = {
        item.field_name
        for item in result.evidence
    }

    assert "invoice_number" in evidence_fields
    assert "supplier_name" in evidence_fields

    invoice_evidence = next(
        item for item in result.evidence
        if item.field_name == "invoice_number"
    )

    assert invoice_evidence.source_text == "Invoice Number: INV-006"
    assert invoice_evidence.extraction_method == "regex"


def test_empty_document_returns_missing_fields(extractor):
    result = extractor.extract("", "empty.pdf")

    assert result.invoice.invoice_number is None
    assert result.invoice.total is None
    assert "invoice_number" in result.missing_fields
    assert "line_items" in result.missing_fields
    assert result.warnings


def test_whitespace_document_returns_missing_fields(extractor):
    result = extractor.extract("   \n  ", "blank.pdf")

    assert result.invoice.invoice_number is None
    assert result.invoice.line_items == []
    assert result.warnings


def test_invalid_text_input_is_rejected(extractor):
    with pytest.raises(TypeError):
        extractor.extract(None, "invoice.pdf")


def test_empty_source_filename_is_rejected(extractor):
    with pytest.raises(ValueError):
        extractor.extract("Invoice Number: INV-007", "   ")


def test_extract_invoice_number_variants(extractor):
    samples = [
        ("Invoice No: INV-008", "INV-008"),
        ("Invoice #: INV-009", "INV-009"),
        ("Inv Number: INV-010", "INV-010"),
        ("Bill Number: BILL-011", "BILL-011"),
    ]

    for text, expected in samples:
        result = extractor.extract(text, "number.pdf")
        assert result.invoice.invoice_number == expected


def test_invalid_amount_is_not_invented(extractor):
    text = """
    Invoice Number: INV-012
    Subtotal: not available
    """

    result = extractor.extract(text, "invalid-amount.pdf")

    assert result.invoice.subtotal is None
    assert "subtotal" in result.uncertain_fields
    assert "subtotal" not in result.missing_fields


def test_extract_negative_amount_in_parentheses(extractor):
    amount = extractor._parse_amount("(1,250.50)")

    assert amount == Decimal("-1250.50")


def test_extract_amount_with_currency_prefix(extractor):
    amount = extractor._parse_amount("BDT 2,500.75")

    assert amount == Decimal("2500.75")


def test_total_label_is_extracted(extractor):
    text = "Total: BDT 750.00"

    result = extractor.extract(text, "total.pdf")

    assert result.invoice.total == Decimal("750.00")
    assert result.invoice.currency == "BDT"


def test_extraction_result_is_json_serializable(extractor):
    text = """
    Invoice Number: INV-013
    Invoice Date: 2026-12-01
    Supplier: ABC Traders
    Total: BDT 500.00
    """

    result = extractor.extract(text, "serializable.pdf")
    data = result.to_dict()

    assert isinstance(data, dict)
    assert data["source_filename"] == "serializable.pdf"
    assert data["invoice"]["invoice_number"] == "INV-013"
    assert data["invoice"]["total"] == "500.00"

def test_duplicate_header_company_name_is_not_supplier(extractor):
    duplicated_name = "Global Enterprises Ltd. Global Enterprises Ltd."

    result = extractor._extract_header_supplier([duplicated_name])

    assert result is None


def test_single_header_company_name_can_be_supplier(extractor):
    text = """
    Global Enterprises Ltd.
    Invoice Number: INV-2025-0428
    Total: 199.20
    """

    result = extractor.extract(text, "single-company.pdf")

    assert result.invoice.supplier_name == "Global Enterprises Ltd."

def test_payment_terms_are_extracted_from_merged_ocr_line(extractor):
    text = """
    Invoice Number: INV-2025-0427
    Payment Terms: Sales Tax (20%): $33.20
    Net 30 days. Please include the invoice number with your payment.
    """

    result = extractor.extract(text, "merged-payment-terms.pdf")

    assert result.invoice.payment_terms == "Net 30 days"

    evidence = next(
        item for item in result.evidence
        if item.field_name == "payment_terms"
    )
    assert evidence.source_text.startswith("Net 30 days")


def test_payment_terms_do_not_capture_sales_tax_label(extractor):
    text = """
    Payment Terms: Sales Tax (20%): $33.20
    """

    result = extractor.extract(text, "tax-not-payment-terms.pdf")

    assert result.invoice.payment_terms is None
