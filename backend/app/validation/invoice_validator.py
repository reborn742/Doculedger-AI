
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

        # 1. Check required fields.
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

        # 2. Preserve extraction uncertainty for manual review.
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

        # 3. Check monetary values.
        monetary_fields = ("subtotal", "tax", "total")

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

        # 4. Check subtotal + tax = total when all values are available.
        if (
            invoice.subtotal is not None
            and invoice.tax is not None
            and invoice.total is not None
            and all(
                amount.is_finite()
                for amount in (
                    invoice.subtotal,
                    invoice.tax,
                    invoice.total,
                )
            )
        ):
            calculated_total = invoice.subtotal + invoice.tax

            if abs(calculated_total - invoice.total) > self.tolerance:
                add_issue(
                    code="invoice_total_mismatch",
                    severity="error",
                    field_name="total",
                    message=(
                        f"Subtotal plus tax is {calculated_total}, "
                        f"but the extracted total is {invoice.total}."
                    ),
                )
            else:
                checks_passed.append("subtotal_plus_tax_equals_total")

        # 5. Check line-item values and arithmetic.
        line_item_amounts: list[Decimal] = []
        all_line_item_amounts_available = bool(invoice.line_items)

        for index, item in enumerate(invoice.line_items):
            prefix = f"line_items[{index}]"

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

            if item.amount is None or not item.amount.is_finite():
                all_line_item_amounts_available = False

                if item.amount is not None:
                    add_issue(
                        code="invalid_line_item_amount",
                        severity="error",
                        field_name=f"{prefix}.amount",
                        message="Line-item amount is not finite.",
                    )
                continue

            line_item_amounts.append(item.amount)

            if item.amount < 0:
                add_issue(
                    code="negative_line_item_amount",
                    severity="warning",
                    field_name=f"{prefix}.amount",
                    message="Line-item amount is negative.",
                )

            # Check quantity multiplied by unit price.
            if (
                item.quantity is not None
                and item.unit_price is not None
                and item.quantity.is_finite()
                and item.unit_price.is_finite()
            ):
                expected_amount = item.quantity * item.unit_price

                if abs(expected_amount - item.amount) > self.tolerance:
                    add_issue(
                        code="line_item_calculation_mismatch",
                        severity="warning",
                        field_name=f"{prefix}.amount",
                        message=(
                            f"Quantity multiplied by unit price is "
                            f"{expected_amount}, but the extracted "
                            f"line-item amount is {item.amount}."
                        ),
                    )
                else:
                    checks_passed.append(
                        f"line_item_calculation:{index}"
                    )

        # 6. Compare line-item amounts with subtotal.
        if (
            invoice.subtotal is not None
            and invoice.subtotal.is_finite()
            and invoice.line_items
            and all_line_item_amounts_available
            and len(line_item_amounts) == len(invoice.line_items)
        ):
            calculated_subtotal = sum(
                line_item_amounts,
                Decimal("0"),
            )

            if abs(calculated_subtotal - invoice.subtotal) > self.tolerance:
                add_issue(
                    code="line_items_subtotal_mismatch",
                    severity="warning",
                    field_name="subtotal",
                    message=(
                        f"Sum of line-item amounts is "
                        f"{calculated_subtotal}, but the extracted "
                        f"subtotal is {invoice.subtotal}."
                    ),
                )
            else:
                checks_passed.append(
                    "line_items_sum_equals_subtotal"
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
