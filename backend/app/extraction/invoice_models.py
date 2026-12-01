
from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class InvoiceLineItem(BaseModel):
    """A single product or service listed on an invoice."""

    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None

    # Original text used to identify this line item.
    source_text: str | None = None


class InvoiceData(BaseModel):
    """Structured invoice information extracted from a document."""

    invoice_number: str | None = None
    invoice_date: str | None = None

    supplier_name: str | None = None
    customer_name: str | None = None

    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None

    currency: str | None = None

    line_items: list[InvoiceLineItem] = Field(
        default_factory=list
    )


class FieldEvidence(BaseModel):
    """Records where an extracted field value came from."""

    field_name: str

    source_text: str

    page_number: int | None = Field(
        default=None,
        ge=1,
    )

    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
    )

    extraction_method: Literal[
        "regex",
        "ocr",
        "manual",
        "llm",
        "spreadsheet",
    ]


class InvoiceExtractionResult(BaseModel):
    """Complete extraction result with traceability information."""

    source_filename: str

    invoice: InvoiceData = Field(
        default_factory=InvoiceData
    )

    evidence: list[FieldEvidence] = Field(
        default_factory=list
    )

    missing_fields: list[str] = Field(
        default_factory=list
    )

    uncertain_fields: list[str] = Field(
        default_factory=list
    )

    warnings: list[str] = Field(
        default_factory=list
    )

    def to_dict(self) -> dict:
        """Return JSON-compatible structured extraction data."""

        return self.model_dump(mode="json")
