
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.extraction.invoice_models import (
    FieldEvidence,
    InvoiceData,
    InvoiceExtractionResult,
    InvoiceLineItem,
)


def test_invoice_data_accepts_complete_invoice():
    invoice = InvoiceData(
        invoice_number="INV-2026-001",
        invoice_date="2026-12-01",
        supplier_name="ABC Traders",
        customer_name="XYZ Corporation",
        subtotal=Decimal("1000.00"),
        tax=Decimal("150.00"),
        total=Decimal("1150.00"),
        currency="BDT",
    )

    assert invoice.invoice_number == "INV-2026-001"
    assert invoice.total == Decimal("1150.00")
    assert invoice.currency == "BDT"


def test_invoice_data_allows_missing_fields():
    invoice = InvoiceData()

    assert invoice.invoice_number is None
    assert invoice.invoice_date is None
    assert invoice.supplier_name is None
    assert invoice.total is None
    assert invoice.line_items == []


def test_invoice_line_item_accepts_partial_information():
    item = InvoiceLineItem(
        description="Office supplies",
        amount=Decimal("500.00"),
    )

    assert item.description == "Office supplies"
    assert item.amount == Decimal("500.00")
    assert item.quantity is None
    assert item.unit_price is None


def test_invoice_supports_multiple_line_items():
    invoice = InvoiceData(
        line_items=[
            InvoiceLineItem(
                description="Paper",
                quantity=Decimal("2"),
                unit_price=Decimal("100.00"),
                amount=Decimal("200.00"),
            ),
            InvoiceLineItem(
                description="Printer ink",
                quantity=Decimal("1"),
                unit_price=Decimal("800.00"),
                amount=Decimal("800.00"),
            ),
        ]
    )

    assert len(invoice.line_items) == 2
    assert invoice.line_items[0].amount == Decimal("200.00")
    assert invoice.line_items[1].description == "Printer ink"


def test_field_evidence_records_extraction_source():
    evidence = FieldEvidence(
        field_name="invoice_number",
        source_text="Invoice No: INV-2026-001",
        page_number=1,
        confidence=0.98,
        extraction_method="regex",
    )

    assert evidence.field_name == "invoice_number"
    assert evidence.page_number == 1
    assert evidence.confidence == 0.98


def test_evidence_rejects_invalid_confidence():
    with pytest.raises(ValidationError):
        FieldEvidence(
            field_name="total",
            source_text="Total: 1000",
            confidence=1.5,
            extraction_method="regex",
        )


def test_evidence_rejects_invalid_page_number():
    with pytest.raises(ValidationError):
        FieldEvidence(
            field_name="invoice_number",
            source_text="INV-001",
            page_number=0,
            extraction_method="regex",
        )


def test_extraction_result_tracks_missing_and_uncertain_fields():
    result = InvoiceExtractionResult(
        source_filename="invoice.pdf",
        invoice=InvoiceData(
            invoice_number="INV-001",
            total=Decimal("1000.00"),
        ),
        missing_fields=["invoice_date", "supplier_name"],
        uncertain_fields=["currency"],
        warnings=["Currency could not be identified reliably."],
    )

    assert result.source_filename == "invoice.pdf"
    assert "invoice_date" in result.missing_fields
    assert "currency" in result.uncertain_fields
    assert len(result.warnings) == 1


def test_extraction_result_serializes_to_json_friendly_dict():
    result = InvoiceExtractionResult(
        source_filename="invoice.pdf",
        invoice=InvoiceData(
            invoice_number="INV-001",
            total=Decimal("1250.50"),
        ),
    )

    output = result.to_dict()

    assert output["source_filename"] == "invoice.pdf"
    assert output["invoice"]["invoice_number"] == "INV-001"
    assert output["invoice"]["total"] == "1250.50"
    assert output["missing_fields"] == []


def test_extraction_method_must_be_supported():
    with pytest.raises(ValidationError):
        FieldEvidence(
            field_name="total",
            source_text="Total: 1000",
            extraction_method="guess",
        )

