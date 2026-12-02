from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.cross_document_verifier import (
    CrossDocumentVerifier,
)


def make_document(
    document_id: int,
    filename: str,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=document_id,
        filename=filename,
    )


def make_invoice(
    invoice_record_id: int,
    *,
    invoice_number: str | None = "INV-100",
    supplier_name: str | None = "ABC Traders",
    invoice_date: str | None = "2026-12-01",
    customer_name: str | None = "XYZ Corporation",
    subtotal: Decimal | None = Decimal("1000.00"),
    tax: Decimal | None = Decimal("150.00"),
    total: Decimal | None = Decimal("1150.00"),
    currency: str | None = "BDT",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=invoice_record_id,
        invoice_number=invoice_number,
        supplier_name=supplier_name,
        invoice_date=invoice_date,
        customer_name=customer_name,
        subtotal=subtotal,
        tax=tax,
        total=total,
        currency=currency,
    )


def test_pdf_to_pdf_matching_invoices() -> None:
    first_document = make_document(1, "invoice_original.pdf")
    second_document = make_document(2, "invoice_copy.pdf")

    first_invoice = make_invoice(101)
    second_invoice = make_invoice(102)

    result = CrossDocumentVerifier.verify(
        first_document,
        first_invoice,
        second_document,
        second_invoice,
    )

    assert result["identity_match"] is True
    assert result["status"] == "match"
    assert result["requires_review"] is False
    assert result["summary"]["matched_fields"] == 8
    assert result["summary"]["mismatched_fields"] == 0
    assert result["summary"]["not_comparable_fields"] == 0


def test_pdf_to_spreadsheet_detects_total_mismatch() -> None:
    pdf_document = make_document(1, "invoice.pdf")
    spreadsheet_document = make_document(2, "invoices.xlsx")

    pdf_invoice = make_invoice(101)
    spreadsheet_invoice = make_invoice(
        102,
        total=Decimal("1200.00"),
    )

    result = CrossDocumentVerifier.verify(
        pdf_document,
        pdf_invoice,
        spreadsheet_document,
        spreadsheet_invoice,
    )

    assert result["identity_match"] is True
    assert result["status"] == "mismatch"
    assert result["requires_review"] is True
    assert result["mismatches"] == ["total"]
    assert result["comparisons"]["total"]["status"] == "mismatch"


def test_pdf_to_csv_is_supported() -> None:
    pdf_document = make_document(1, "invoice.pdf")
    csv_document = make_document(2, "invoice_register.csv")

    result = CrossDocumentVerifier.verify(
        pdf_document,
        make_invoice(101),
        csv_document,
        make_invoice(102),
    )

    assert result["status"] == "match"
    assert result["second_document"]["document_type"] == "spreadsheet"


def test_missing_values_are_not_treated_as_matches() -> None:
    first_document = make_document(1, "invoice.pdf")
    second_document = make_document(2, "invoice.xlsx")

    first_invoice = make_invoice(
        101,
        tax=None,
    )
    second_invoice = make_invoice(
        102,
        tax=None,
    )

    result = CrossDocumentVerifier.verify(
        first_document,
        first_invoice,
        second_document,
        second_invoice,
    )

    assert result["status"] == "incomplete"
    assert result["requires_review"] is True
    assert result["comparisons"]["tax"]["status"] == "not_comparable"
    assert "tax" in result["not_comparable"]


def test_different_invoice_identity_is_not_compared() -> None:
    first_document = make_document(1, "invoice.pdf")
    second_document = make_document(2, "register.xlsx")

    first_invoice = make_invoice(101)
    second_invoice = make_invoice(
        102,
        invoice_number="INV-200",
    )

    result = CrossDocumentVerifier.verify(
        first_document,
        first_invoice,
        second_document,
        second_invoice,
    )

    assert result["identity_match"] is False
    assert result["status"] == "unmatched"
    assert result["requires_review"] is True
    assert result["comparisons"] == {}


def test_supplier_and_invoice_number_matching_is_normalized() -> None:
    first_document = make_document(1, "invoice.pdf")
    second_document = make_document(2, "register.xlsx")

    first_invoice = make_invoice(
        101,
        invoice_number="INV-100",
        supplier_name="ABC Traders Ltd.",
    )
    second_invoice = make_invoice(
        102,
        invoice_number="inv-100",
        supplier_name="abc traders ltd",
    )

    result = CrossDocumentVerifier.verify(
        first_document,
        first_invoice,
        second_document,
        second_invoice,
    )

    assert result["identity_match"] is True


def test_numeric_values_are_compared_numerically() -> None:
    first_document = make_document(1, "invoice.pdf")
    second_document = make_document(2, "register.xlsx")

    first_invoice = make_invoice(
        101,
        total=Decimal("1150.00"),
    )
    second_invoice = make_invoice(
        102,
        total=Decimal("1150.0000"),
    )

    result = CrossDocumentVerifier.verify(
        first_document,
        first_invoice,
        second_document,
        second_invoice,
    )

    assert result["comparisons"]["total"]["status"] == "match"
    assert result["status"] == "match"


def test_spreadsheet_to_spreadsheet_is_rejected() -> None:
    with pytest.raises(ValueError, match="PDF-to-PDF"):
        CrossDocumentVerifier.verify(
            make_document(1, "first.xlsx"),
            make_invoice(101),
            make_document(2, "second.csv"),
            make_invoice(102),
        )


def test_same_document_cannot_be_compared_with_itself() -> None:
    with pytest.raises(ValueError, match="two distinct documents"):
        CrossDocumentVerifier.verify(
            make_document(1, "invoice.pdf"),
            make_invoice(101),
            make_document(1, "invoice.pdf"),
            make_invoice(102),
        )


def test_missing_identity_is_not_assumed_to_match() -> None:
    result = CrossDocumentVerifier.verify(
        make_document(1, "invoice.pdf"),
        make_invoice(101, invoice_number=None),
        make_document(2, "register.xlsx"),
        make_invoice(102, invoice_number=None),
    )

    assert result["identity_match"] is False
    assert result["status"] == "unmatched"
    assert result["comparisons"] == {}