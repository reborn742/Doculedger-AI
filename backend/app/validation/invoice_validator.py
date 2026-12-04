
from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.extraction.invoice_models import InvoiceExtractionResult


class ValidationIssue(BaseModel):
    """A single invoice validation finding."""

    code: str
    severity: Literal["error", "warning"]
    field_name: str
    message: str
    requires_review: bool = True


class InvoiceValidationResult(BaseModel):
    """Structured outcome of invoice validation."""

    source_filename: str
    is_valid: bool
    requires_review: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    checks_passed: list[str] = Field(default_factory=list)

    def to_dict(self) -> dict:
        return self.model_dump(mode="json")


class InvoiceValidator:
    """Validate extracted invoice data without modifying its values."""

    REQUIRED_FIELDS = (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
        "line_items",
    )

    def __init__(
        self,
        tolerance: Decimal = Decimal("0.01"),
    ) -> None:
        if not isinstance(tolerance, Decimal):
            raise TypeError("Tolerance must be a Decimal.")

        if not tolerance.is_finite() or tolerance < 0:
            raise ValueError(
                "Tolerance must be a finite, non-negative Decimal."
            )

        self.tolerance = tolerance

    @staticmethod
    def _is_finite(value: Decimal | None) -> bool:
        return value is not None and value.is_finite()

    def validate(
        self,
        extraction: InvoiceExtractionResult,
    ) -> InvoiceValidationResult:
        """Validate an extraction result and return review findings."""

        if not isinstance(extraction, InvoiceExtractionResult):
            raise TypeError(
                "Expected an InvoiceExtractionResult instance."
            )

        invoice = extraction.invoice
        issues: list[ValidationIssue] = []
        checks_passed: list[str] = []

        def add_issue(
            code: str,
            severity: Literal["error", "warning"],
            field_name: str,
            message: str,
        ) -> None:
            issues.append(
                ValidationIssue(
                    code=code,
                    severity=severity,
                    field_name=field_name,
                    message=message,
                    requires_review=True,
                )
            )

        # 1. Required-field checks.
        # Missing fields require review, but do not alone invalidate
        # an otherwise usable extraction.
        for field_name in self.REQUIRED_FIELDS:
            value = getattr(invoice, field_name)

            missing = (
                value is None
                or (isinstance(value, str) and not value.strip())
                or (field_name == "line_items" and not value)
            )

            if missing:
                add_issue(
                    code="missing_required_field",
                    severity="warning",
                    field_name=field_name,
                    message=f"Required field '{field_name}' is missing.",
                )
            else:
                checks_passed.append(
                    f"required_field:{field_name}"
                )

        # 2. Preserve extraction uncertainty.
        for field_name in extraction.uncertain_fields:
            add_issue(
                code="uncertain_extraction",
                severity="warning",
                field_name=field_name,
                message=(
                    f"Field '{field_name}' could not be extracted "
                    "with sufficient certainty."
                ),
            )

        # 3. Validate monetary fields.
        monetary_fields = (
            "subtotal",
            "discount",
            "shipping",
            "tax",
            "total",
            "amount_due",
            "amount_paid",
        )

        for field_name in monetary_fields:
            amount = getattr(invoice, field_name)

            if amount is None:
                continue

            if not amount.is_finite():
                add_issue(
                    code="invalid_monetary_value",
                    severity="error",
                    field_name=field_name,
                    message=f"Field '{field_name}' is not a finite amount.",
                )
                continue

            if amount < 0:
                add_issue(
                    code="negative_monetary_value",
                    severity="warning",
                    field_name=field_name,
                    message=(
                        f"Field '{field_name}' contains a negative amount. "
                        "Review whether this is a credit or adjustment."
                    ),
                )

        # 4. Validate invoice-level arithmetic.
        #
        # Convention used when all values are available:
        # total = subtotal - discount + shipping + tax
        #
        # Discount and shipping are optional. Their absence is treated
        # as zero. Non-finite values prevent arithmetic validation.
        arithmetic_fields = (
            invoice.subtotal,
            invoice.discount,
            invoice.shipping,
            invoice.tax,
            invoice.total,
        )

        if (
            invoice.subtotal is not None
            and invoice.tax is not None
            and invoice.total is not None
            and all(
                value is None or value.is_finite()
                for value in arithmetic_fields
            )
        ):
            discount = invoice.discount or Decimal("0")
            shipping = invoice.shipping or Decimal("0")

            calculated_total = (
                invoice.subtotal
                - discount
                + shipping
                + invoice.tax
            )

            if abs(calculated_total - invoice.total) > self.tolerance:
                add_issue(
                    code="invoice_total_mismatch",
                    severity="error",
                    field_name="total",
                    message=(
                        f"Subtotal minus discount plus shipping and tax "
                        f"is {calculated_total}, but the extracted total "
                        f"is {invoice.total}."
                    ),
                )
            else:
                checks_passed.append(
                    "subtotal_discount_shipping_tax_equals_total"
                )

                # Retain the previous check name for compatibility
                # with existing consumers.
                if invoice.discount is None and invoice.shipping is None:
                    checks_passed.append(
                        "subtotal_plus_tax_equals_total"
                    )

        # 5. Validate line-item values and arithmetic.
        comparable_line_amounts: list[Decimal] = []
        can_compare_line_totals = bool(invoice.line_items)

        for index, item in enumerate(invoice.line_items):
            prefix = f"line_items[{index}]"

            # An identified line item without quantity or unit price
            # is incomplete and must be reviewed. Do not infer either
            # value from an ambiguous OCR fragment.
            if (
                item.description
                and item.description.strip()
                and (
                    item.quantity is None
                    or item.unit_price is None
                )
            ):
                missing_components = []

                if item.quantity is None:
                    missing_components.append("quantity")

                if item.unit_price is None:
                    missing_components.append("unit price")

                add_issue(
                    code="incomplete_line_item",
                    severity="warning",
                    field_name=prefix,
                    message=(
                        f"Line item '{item.description}' is missing "
                        f"{' and '.join(missing_components)}. "
                        "Review the original source text."
                    ),
                )

            # Quantity.
            if item.quantity is not None:
                if not item.quantity.is_finite():
                    add_issue(
                        code="invalid_line_item_quantity",
                        severity="error",
                        field_name=f"{prefix}.quantity",
                        message="Line-item quantity is not finite.",
                    )
                elif item.quantity <= 0:
                    add_issue(
                        code="non_positive_quantity",
                        severity="warning",
                        field_name=f"{prefix}.quantity",
                        message=(
                            "Line-item quantity is zero or negative. "
                            "Review this value."
                        ),
                    )

            # Unit price.
            if item.unit_price is not None:
                if not item.unit_price.is_finite():
                    add_issue(
                        code="invalid_line_item_unit_price",
                        severity="error",
                        field_name=f"{prefix}.unit_price",
                        message="Line-item unit price is not finite.",
                    )
                elif item.unit_price < 0:
                    add_issue(
                        code="negative_unit_price",
                        severity="warning",
                        field_name=f"{prefix}.unit_price",
                        message="Line-item unit price is negative.",
                    )

            # Validate optional line-level monetary values.
            for field_name in (
                "discount",
                "tax_amount",
                "amount",
                "line_total",
            ):
                amount = getattr(item, field_name)

                if amount is None:
                    continue

                if not amount.is_finite():
                    add_issue(
                        code="invalid_line_item_amount",
                        severity="error",
                        field_name=f"{prefix}.{field_name}",
                        message=(
                            f"Line-item {field_name} is not a finite amount."
                        ),
                    )
                elif amount < 0:
                    add_issue(
                        code="negative_line_item_amount",
                        severity="warning",
                        field_name=f"{prefix}.{field_name}",
                        message=(
                            f"Line-item {field_name} is negative. "
                            "Review this value."
                        ),
                    )

            # Prefer explicit line_total; fall back to amount.
            selected_amount = (
                item.line_total
                if item.line_total is not None
                else item.amount
            )

            if selected_amount is None or not selected_amount.is_finite():
                can_compare_line_totals = False
                continue

            comparable_line_amounts.append(selected_amount)

            # A line-level discount or tax amount can change the
            # relationship between quantity * unit price and the
            # final line amount. Their interpretation is not assumed.
            has_line_adjustments = (
                item.discount is not None
                or item.tax_amount is not None
            )

            if (
                item.quantity is not None
                and item.unit_price is not None
                and item.quantity.is_finite()
                and item.unit_price.is_finite()
                and not has_line_adjustments
            ):
                expected_amount = item.quantity * item.unit_price

                if abs(expected_amount - selected_amount) > self.tolerance:
                    add_issue(
                        code="line_item_calculation_mismatch",
                        severity="warning",
                        field_name=(
                            f"{prefix}."
                            f"{'line_total' if item.line_total is not None else 'amount'}"
                        ),
                        message=(
                            f"Quantity multiplied by unit price is "
                            f"{expected_amount}, but the extracted "
                            f"line amount is {selected_amount}."
                        ),
                    )
                else:
                    checks_passed.append(
                        f"line_item_calculation:{index}"
                    )

            # If line adjustments exist, the relationship between
            # the displayed unit price and final line amount is
            # ambiguous. Do not make an unsupported comparison.
            if has_line_adjustments:
                can_compare_line_totals = False

        # 6. Compare line totals with subtotal only when the comparison
        # is meaningful. Tax-inclusive or adjusted line amounts may
        # not represent the invoice subtotal.
        if (
            invoice.subtotal is not None
            and invoice.subtotal.is_finite()
            and invoice.line_items
            and can_compare_line_totals
            and len(comparable_line_amounts) == len(invoice.line_items)
        ):
            calculated_subtotal = sum(
                comparable_line_amounts,
                Decimal("0"),
            )

            if abs(calculated_subtotal - invoice.subtotal) > self.tolerance:
                add_issue(
                    code="line_items_subtotal_mismatch",
                    severity="warning",
                    field_name="subtotal",
                    message=(
                        f"Sum of line-item totals is "
                        f"{calculated_subtotal}, but the extracted "
                        f"subtotal is {invoice.subtotal}."
                    ),
                )
            else:
                checks_passed.append(
                    "line_items_sum_equals_subtotal"
                )

        # 7. Cross-check a complete tax breakdown against invoice tax.
        #
        # Only compare when every breakdown entry has a finite tax
        # amount. This avoids treating incomplete breakdowns as totals.
        if (
            invoice.tax is not None
            and invoice.tax.is_finite()
            and invoice.tax_breakdown
            and all(
                item.tax_amount is not None
                and item.tax_amount.is_finite()
                for item in invoice.tax_breakdown
            )
        ):
            breakdown_tax = sum(
                (
                    item.tax_amount
                    for item in invoice.tax_breakdown
                    if item.tax_amount is not None
                ),
                Decimal("0"),
            )

            if abs(breakdown_tax - invoice.tax) > self.tolerance:
                add_issue(
                    code="tax_breakdown_mismatch",
                    severity="warning",
                    field_name="tax",
                    message=(
                        f"Sum of tax breakdown amounts is "
                        f"{breakdown_tax}, but the extracted invoice "
                        f"tax is {invoice.tax}."
                    ),
                )
            else:
                checks_passed.append(
                    "tax_breakdown_sum_equals_invoice_tax"
                )

        has_errors = any(
            issue.severity == "error"
            for issue in issues
        )

        return InvoiceValidationResult(
            source_filename=extraction.source_filename,
            is_valid=not has_errors,
            requires_review=bool(issues),
            issues=issues,
            checks_passed=checks_passed,
        )
