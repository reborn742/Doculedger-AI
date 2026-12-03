

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class InvoiceLineItem(BaseModel):
    """A line item extracted from an invoice."""

    product_code: str | None = None
    description: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    discount: Decimal | None = None
    tax_rate: Decimal | None = None
    tax_amount: Decimal | None = None

    # Existing field retained for backward compatibility.
    amount: Decimal | None = None

    # Explicit line-total field for richer invoice formats.
    line_total: Decimal | None = None

    source_text: str | None = None


class InvoiceTaxBreakdown(BaseModel):
    """A tax rate/category and its corresponding taxable base and amount."""

    tax_category: str | None = None
    tax_rate: Decimal | None = None
    taxable_base: Decimal | None = None
    tax_amount: Decimal | None = None
    source_text: str | None = None


class InvoiceData(BaseModel):
    """Structured invoice data, including optional document-specific details."""

    # Invoice identification
    invoice_number: str | None = None
    invoice_type: str | None = None
    purchase_order: str | None = None
    other_references: list[str] = Field(default_factory=list)

    # Dates
    invoice_date: str | None = None
    due_date: str | None = None
    payment_date: str | None = None

    # Supplier
    supplier_name: str | None = None
    supplier_address: str | None = None
    supplier_tax_id: str | None = None

    # Customer
    customer_name: str | None = None
    customer_address: str | None = None
    customer_tax_id: str | None = None

    # Financial totals
    currency: str | None = None
    subtotal: Decimal | None = None
    discount: Decimal | None = None
    shipping: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    amount_due: Decimal | None = None
    amount_paid: Decimal | None = None

    # Tax details
    tax_breakdown: list[InvoiceTaxBreakdown] = Field(default_factory=list)

    # Products and services
    line_items: list[InvoiceLineItem] = Field(default_factory=list)

    # Payment information
    payment_method: str | None = None
    payment_reference: str | None = None
    payment_terms: str | None = None

    # Additional information
    notes: str | None = None


class FieldEvidence(BaseModel):
    """Source evidence supporting an extracted field."""

    field_name: str
    source_text: str
    page_number: int | None = Field(default=None, ge=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    extraction_method: Literal[
        "regex",
        "ocr",
        "manual",
        "llm",
        "spreadsheet",
    ]


class InvoiceExtractionResult(BaseModel):
    """Complete extraction result with evidence and review information."""

    source_filename: str
    invoice: InvoiceData = Field(default_factory=InvoiceData)
    evidence: list[FieldEvidence] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    uncertain_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def to_dict(self) -> dict:
        return self.model_dump(mode="json")
