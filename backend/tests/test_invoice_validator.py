
from decimal import Decimal

import pytest

from app.extraction.invoice_models import (
    InvoiceData,
    InvoiceExtractionResult,
    InvoiceLineItem,
    InvoiceTaxBreakdown,
)
from app.validation.invoice_validator import InvoiceValidator


def make_extraction(
    invoice=None,
    uncertain_fields=None,
):
    if invoice is None:
        invoice = InvoiceData(
            invoice_number="INV-001",
            invoice_date="2026-12-01",
            supplier_name="ABC Traders",
            customer_name="XYZ Corporation",
            subtotal=Decimal("1000.00"),
            tax=Decimal("150.00"),
            total=Decimal("1150.00"),
            currency="BDT",
            line_items=[
                InvoiceLineItem(
                    description="Paper A4",
                    quantity=Decimal("10"),
                    unit_price=Decimal("100.00"),
                    amount=Decimal("1000.00"),
                )
            ],
        )

    return InvoiceExtractionResult(
        source_filename="invoice.pdf",
        invoice=invoice,
        uncertain_fields=uncertain_fields or [],
    )


def test_valid_invoice_passes_all_checks():
    result = InvoiceValidator().validate(make_extraction())

    assert result.is_valid is True
    assert result.requires_review is False
    assert result.issues == []
    assert "subtotal_plus_tax_equals_total" in result.checks_passed
    assert "line_items_sum_equals_subtotal" in result.checks_passed


def test_missing_required_fields_require_review():
    invoice = InvoiceData(
        invoice_number="INV-002",
        total=Decimal("500.00"),
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert result.is_valid is True
    assert result.requires_review is True

    missing_fields = {
        issue.field_name
        for issue in result.issues
        if issue.code == "missing_required_field"
    }

    assert "supplier_name" in missing_fields
    assert "customer_name" in missing_fields
    assert "invoice_date" in missing_fields
    assert "subtotal" in missing_fields
    assert "tax" in missing_fields
    assert "currency" in missing_fields
    assert "line_items" in missing_fields


def test_uncertain_extraction_requires_review():
    extraction = make_extraction(
        uncertain_fields=["invoice_date", "currency"]
    )

    result = InvoiceValidator().validate(extraction)

    uncertain_issues = [
        issue
        for issue in result.issues
        if issue.code == "uncertain_extraction"
    ]

    assert len(uncertain_issues) == 2
    assert result.requires_review is True


def test_subtotal_tax_total_mismatch_is_an_error():
    invoice = InvoiceData(
        invoice_number="INV-003",
        subtotal=Decimal("1000.00"),
        tax=Decimal("150.00"),
        total=Decimal("1200.00"),
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    mismatch = [
        issue
        for issue in result.issues
        if issue.code == "invoice_total_mismatch"
    ]

    assert len(mismatch) == 1
    assert mismatch[0].severity == "error"
    assert mismatch[0].field_name == "total"
    assert result.is_valid is False
    assert result.requires_review is True


def test_arithmetic_within_tolerance_passes():
    invoice = InvoiceData(
        subtotal=Decimal("1000.00"),
        tax=Decimal("150.00"),
        total=Decimal("1150.01"),
    )

    result = InvoiceValidator(
        tolerance=Decimal("0.02")
    ).validate(make_extraction(invoice))

    assert not any(
        issue.code == "invoice_total_mismatch"
        for issue in result.issues
    )

    assert "subtotal_plus_tax_equals_total" in result.checks_passed


def test_line_item_sum_mismatch_requires_review():
    invoice = InvoiceData(
        subtotal=Decimal("1000.00"),
        line_items=[
            InvoiceLineItem(
                description="Paper",
                quantity=Decimal("5"),
                unit_price=Decimal("100.00"),
                amount=Decimal("500.00"),
            )
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    mismatch = [
        issue
        for issue in result.issues
        if issue.code == "line_items_subtotal_mismatch"
    ]

    assert len(mismatch) == 1
    assert mismatch[0].severity == "warning"
    assert result.is_valid is True
    assert result.requires_review is True


def test_line_item_quantity_price_mismatch_is_flagged():
    invoice = InvoiceData(
        line_items=[
            InvoiceLineItem(
                description="Printer Ink",
                quantity=Decimal("2"),
                unit_price=Decimal("100.00"),
                amount=Decimal("250.00"),
            )
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    mismatch = [
        issue
        for issue in result.issues
        if issue.code == "line_item_calculation_mismatch"
    ]

    assert len(mismatch) == 1
    assert mismatch[0].severity == "warning"
    assert result.requires_review is True


def test_negative_monetary_amount_requires_review():
    invoice = InvoiceData(
        subtotal=Decimal("-100.00"),
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    negative_issues = [
        issue
        for issue in result.issues
        if issue.code == "negative_monetary_value"
    ]

    assert len(negative_issues) == 1
    assert negative_issues[0].field_name == "subtotal"
    assert negative_issues[0].severity == "warning"
    assert result.is_valid is True
    assert result.requires_review is True


def test_non_positive_line_item_quantity_is_flagged():
    invoice = InvoiceData(
        line_items=[
            InvoiceLineItem(
                description="Test item",
                quantity=Decimal("0"),
                unit_price=Decimal("100.00"),
                amount=Decimal("0.00"),
            )
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert any(
        issue.code == "non_positive_quantity"
        for issue in result.issues
    )


def test_missing_tax_skips_total_arithmetic_check():
    invoice = InvoiceData(
        subtotal=Decimal("1000.00"),
        total=Decimal("1000.00"),
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert not any(
        issue.code == "invoice_total_mismatch"
        for issue in result.issues
    )

    assert any(
        issue.code == "missing_required_field"
        and issue.field_name == "tax"
        for issue in result.issues
    )


def test_empty_line_items_require_review():
    invoice = InvoiceData(
        subtotal=Decimal("100.00"),
        line_items=[],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert any(
        issue.code == "missing_required_field"
        and issue.field_name == "line_items"
        for issue in result.issues
    )


def test_validator_does_not_modify_invoice_values():
    extraction = make_extraction()

    original_total = extraction.invoice.total
    original_subtotal = extraction.invoice.subtotal

    InvoiceValidator().validate(extraction)

    assert extraction.invoice.total == original_total
    assert extraction.invoice.subtotal == original_subtotal


def test_validation_result_is_json_serializable():
    result = InvoiceValidator().validate(make_extraction())
    data = result.to_dict()

    assert isinstance(data, dict)
    assert data["source_filename"] == "invoice.pdf"
    assert data["is_valid"] is True
    assert isinstance(data["issues"], list)
    assert isinstance(data["checks_passed"], list)


def test_invalid_extraction_input_is_rejected():
    with pytest.raises(TypeError):
        InvoiceValidator().validate(None)


def test_invalid_tolerance_type_is_rejected():
    with pytest.raises(TypeError):
        InvoiceValidator(tolerance=0.01)


def test_negative_tolerance_is_rejected():
    with pytest.raises(ValueError):
        InvoiceValidator(tolerance=Decimal("-0.01"))


# New financial-validation regression tests.


def test_invoice_total_accounts_for_discount_and_shipping():
    invoice = InvoiceData(
        subtotal=Decimal("1000.00"),
        discount=Decimal("100.00"),
        shipping=Decimal("50.00"),
        tax=Decimal("142.50"),
        total=Decimal("1092.50"),
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert not any(
        issue.code == "invoice_total_mismatch"
        for issue in result.issues
    )
    assert (
        "subtotal_discount_shipping_tax_equals_total"
        in result.checks_passed
    )


def test_invoice_total_mismatch_accounts_for_discount_and_shipping():
    invoice = InvoiceData(
        subtotal=Decimal("1000.00"),
        discount=Decimal("100.00"),
        shipping=Decimal("50.00"),
        tax=Decimal("142.50"),
        total=Decimal("1100.00"),
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert any(
        issue.code == "invoice_total_mismatch"
        and issue.severity == "error"
        for issue in result.issues
    )
    assert result.is_valid is False


def test_line_total_is_preferred_over_legacy_amount():
    invoice = InvoiceData(
        subtotal=Decimal("500.00"),
        line_items=[
            InvoiceLineItem(
                description="Paper",
                quantity=Decimal("5"),
                unit_price=Decimal("100.00"),
                amount=Decimal("1000.00"),
                line_total=Decimal("500.00"),
            )
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert not any(
        issue.code == "line_items_subtotal_mismatch"
        for issue in result.issues
    )
    assert "line_items_sum_equals_subtotal" in result.checks_passed


def test_line_item_discount_and_tax_skip_ambiguous_arithmetic():
    invoice = InvoiceData(
        subtotal=Decimal("450.00"),
        line_items=[
            InvoiceLineItem(
                description="Product",
                quantity=Decimal("5"),
                unit_price=Decimal("100.00"),
                discount=Decimal("50.00"),
                tax_amount=Decimal("0.00"),
                line_total=Decimal("450.00"),
            )
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert not any(
        issue.code == "line_item_calculation_mismatch"
        for issue in result.issues
    )
    assert not any(
        issue.code == "line_items_subtotal_mismatch"
        for issue in result.issues
    )


def test_multiple_tax_rates_are_summed_before_comparison():
    invoice = InvoiceData(
        subtotal=Decimal("100.00"),
        tax=Decimal("15.00"),
        total=Decimal("115.00"),
        tax_breakdown=[
            InvoiceTaxBreakdown(
                tax_rate=Decimal("5"),
                taxable_base=Decimal("50.00"),
                tax_amount=Decimal("2.50"),
            ),
            InvoiceTaxBreakdown(
                tax_rate=Decimal("10"),
                taxable_base=Decimal("50.00"),
                tax_amount=Decimal("5.00"),
            ),
            InvoiceTaxBreakdown(
                tax_rate=Decimal("7.5"),
                taxable_base=Decimal("100.00"),
                tax_amount=Decimal("7.50"),
            ),
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    # All breakdown amounts sum to 15.00.
    assert not any(
        issue.code == "tax_breakdown_mismatch"
        for issue in result.issues
    )
    assert "tax_breakdown_sum_equals_invoice_tax" in result.checks_passed


def test_incomplete_tax_breakdown_skips_comparison():
    invoice = InvoiceData(
        tax=Decimal("15.00"),
        tax_breakdown=[
            InvoiceTaxBreakdown(
                tax_rate=Decimal("5"),
                taxable_base=Decimal("50.00"),
                tax_amount=Decimal("2.50"),
            ),
            InvoiceTaxBreakdown(
                tax_rate=Decimal("10"),
                taxable_base=Decimal("50.00"),
                tax_amount=None,
            ),
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert not any(
        issue.code == "tax_breakdown_mismatch"
        for issue in result.issues
    )


def test_tax_breakdown_mismatch_requires_review():
    invoice = InvoiceData(
        tax=Decimal("16.00"),
        tax_breakdown=[
            InvoiceTaxBreakdown(
                tax_rate=Decimal("5"),
                taxable_base=Decimal("100.00"),
                tax_amount=Decimal("5.00"),
            ),
            InvoiceTaxBreakdown(
                tax_rate=Decimal("10"),
                taxable_base=Decimal("100.00"),
                tax_amount=Decimal("10.00"),
            ),
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    assert any(
        issue.code == "tax_breakdown_mismatch"
        and issue.severity == "warning"
        for issue in result.issues
    )
    assert result.is_valid is True
    assert result.requires_review is True


def test_incomplete_line_item_requires_review_but_amount_can_be_reconciled():
    invoice = InvoiceData(
        subtotal=Decimal("166.00"),
        tax=Decimal("33.20"),
        total=Decimal("199.20"),
        line_items=[
            InvoiceLineItem(
                description="Wireless Mouse",
                quantity=Decimal("2"),
                unit_price=Decimal("25.00"),
                amount=Decimal("50.00"),
            ),
            InvoiceLineItem(
                description="USB-C Cable",
                quantity=None,
                unit_price=None,
                tax_rate=Decimal("20"),
                amount=Decimal("36.00"),
            ),
            InvoiceLineItem(
                description="Laptop Sleeve",
                quantity=Decimal("1"),
                unit_price=Decimal("35.00"),
                amount=Decimal("35.00"),
            ),
            InvoiceLineItem(
                description="Monitor Stand",
                quantity=Decimal("1"),
                unit_price=Decimal("45.00"),
                amount=Decimal("45.00"),
            ),
        ],
    )

    result = InvoiceValidator().validate(make_extraction(invoice))

    incomplete = [
        issue
        for issue in result.issues
        if issue.code == "incomplete_line_item"
    ]

    assert len(incomplete) == 1
    assert incomplete[0].severity == "warning"
    assert incomplete[0].field_name == "line_items[1]"
    assert result.is_valid is True
    assert result.requires_review is True
    assert "line_items_sum_equals_subtotal" in result.checks_passed
    assert not any(
        issue.code == "line_items_subtotal_mismatch"
        for issue in result.issues
    )
