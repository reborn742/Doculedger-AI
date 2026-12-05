from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.database.models import DocumentRecord, InvoiceRecord


class CrossDocumentVerifier:
    """Compare invoice data extracted from two related documents."""

    PDF_EXTENSIONS = {".pdf"}
    SPREADSHEET_EXTENSIONS = {".xlsx", ".xls", ".csv"}

    COMPARISON_FIELDS = (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
    )

    @staticmethod
    def _normalize_text(value: Any) -> str | None:
        if value is None:
            return None

        normalized = " ".join(str(value).casefold().split())
        return normalized or None

    @staticmethod
    def _normalize_identifier(value: Any) -> str | None:
        if value is None:
            return None

        normalized = re.sub(
            r"\s+",
            "",
            str(value).casefold(),
        )

        return normalized or None

    @staticmethod
    def _normalize_supplier(value: Any) -> str | None:
        if value is None:
            return None

        normalized = re.sub(
            r"[^a-z0-9]+",
            " ",
            str(value).casefold(),
        ).strip()

        # "Acme Corp", "Acme Corporation" and "Acme Corporation Ltd."
        # name the same company, so legal-form words are ignored.
        legal_forms = {
            "corporation",
            "corp",
            "incorporated",
            "inc",
            "limited",
            "ltd",
            "llc",
            "company",
            "co",
            "gmbh",
            "plc",
        }
        words = [w for w in normalized.split() if w not in legal_forms]

        return " ".join(words) or normalized or None

    @staticmethod
    def _normalize_decimal(value: Any) -> Decimal | None:
        if value is None:
            return None

        try:
            normalized = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError):
            return None

        if not normalized.is_finite():
            return None

        return normalized

    @classmethod
    def _normalize_field(
        cls,
        field_name: str,
        value: Any,
    ) -> Any:
        if field_name == "invoice_number":
            return cls._normalize_identifier(value)

        if field_name == "supplier_name":
            return cls._normalize_supplier(value)

        if field_name in {"subtotal", "tax", "total"}:
            return cls._normalize_decimal(value)

        return cls._normalize_text(value)

    @classmethod
    def _document_type(cls, document: DocumentRecord) -> str | None:
        extension = Path(document.filename).suffix.lower()

        if extension in cls.PDF_EXTENSIONS:
            return "pdf"

        if extension in cls.SPREADSHEET_EXTENSIONS:
            return "spreadsheet"

        return None

    @classmethod
    def _validate_document_pair(
        cls,
        first_document: DocumentRecord,
        second_document: DocumentRecord,
    ) -> tuple[str, str]:
        if first_document.id == second_document.id:
            raise ValueError(
                "Cross-document verification requires two distinct documents."
            )

        first_type = cls._document_type(first_document)
        second_type = cls._document_type(second_document)

        supported_pair = (
            first_type == "pdf"
            and second_type in {"pdf", "spreadsheet"}
        ) or (
            second_type == "pdf"
            and first_type == "spreadsheet"
        )

        if not supported_pair:
            raise ValueError(
                "Supported comparisons are PDF-to-PDF "
                "and PDF-to-spreadsheet."
            )

        return first_type, second_type

    @classmethod
    def _identity_match(
        cls,
        first: InvoiceRecord,
        second: InvoiceRecord,
    ) -> tuple[bool, dict[str, Any]]:
        first_supplier = cls._normalize_supplier(
            first.supplier_name
        )
        second_supplier = cls._normalize_supplier(
            second.supplier_name
        )

        first_number = cls._normalize_identifier(
            first.invoice_number
        )
        second_number = cls._normalize_identifier(
            second.invoice_number
        )

        identity = {
            "supplier_name": {
                "first": first.supplier_name,
                "second": second.supplier_name,
                "comparable": bool(
                    first_supplier and second_supplier
                ),
                "match": (
                    first_supplier == second_supplier
                    if first_supplier and second_supplier
                    else None
                ),
            },
            "invoice_number": {
                "first": first.invoice_number,
                "second": second.invoice_number,
                "comparable": bool(
                    first_number and second_number
                ),
                "match": (
                    first_number == second_number
                    if first_number and second_number
                    else None
                ),
            },
        }

        identity_match = (
            first_supplier is not None
            and second_supplier is not None
            and first_number is not None
            and second_number is not None
            and first_supplier == second_supplier
            and first_number == second_number
        )

        return identity_match, identity

    @classmethod
    def verify(
        cls,
        first_document: DocumentRecord,
        first_invoice: InvoiceRecord,
        second_document: DocumentRecord,
        second_invoice: InvoiceRecord,
    ) -> dict[str, Any]:
        """
        Compare two supported documents using their latest invoice records.

        Missing values are never interpreted as matches. A mismatch is
        reported without modifying either stored invoice.
        """

        first_type, second_type = cls._validate_document_pair(
            first_document,
            second_document,
        )

        identity_match, identity = cls._identity_match(
            first_invoice,
            second_invoice,
        )

        result: dict[str, Any] = {
            "first_document": {
                "document_id": first_document.id,
                "filename": first_document.filename,
                "document_type": first_type,
                "invoice_record_id": first_invoice.id,
            },
            "second_document": {
                "document_id": second_document.id,
                "filename": second_document.filename,
                "document_type": second_type,
                "invoice_record_id": second_invoice.id,
            },
            "identity_match": identity_match,
            "identity": identity,
            "status": "unmatched",
            "requires_review": True,
            "summary": {
                "matched_fields": 0,
                "mismatched_fields": 0,
                "not_comparable_fields": 0,
            },
            "comparisons": {},
            "mismatches": [],
            "not_comparable": [],
        }

        if not identity_match:
            result["message"] = (
                "Supplier and invoice number must both match "
                "before invoice fields can be compared."
            )
            return result

        matched_fields: list[str] = []
        mismatched_fields: list[str] = []
        not_comparable_fields: list[str] = []

        for field_name in cls.COMPARISON_FIELDS:
            first_value = getattr(first_invoice, field_name)
            second_value = getattr(second_invoice, field_name)

            first_normalized = cls._normalize_field(
                field_name,
                first_value,
            )
            second_normalized = cls._normalize_field(
                field_name,
                second_value,
            )

            if (
                first_normalized is None
                or second_normalized is None
            ):
                field_status = "not_comparable"
                not_comparable_fields.append(field_name)

            elif first_normalized == second_normalized:
                field_status = "match"
                matched_fields.append(field_name)

            else:
                field_status = "mismatch"
                mismatched_fields.append(field_name)

            result["comparisons"][field_name] = {
                "first": (
                    str(first_value)
                    if first_value is not None
                    else None
                ),
                "second": (
                    str(second_value)
                    if second_value is not None
                    else None
                ),
                "status": field_status,
            }

        result["summary"] = {
            "matched_fields": len(matched_fields),
            "mismatched_fields": len(mismatched_fields),
            "not_comparable_fields": len(
                not_comparable_fields
            ),
        }

        result["mismatches"] = mismatched_fields
        result["not_comparable"] = not_comparable_fields

        if mismatched_fields:
            result["status"] = "mismatch"
            result["requires_review"] = True
            result["message"] = (
                "One or more invoice fields differ between the documents."
            )

        elif not_comparable_fields:
            result["status"] = "incomplete"
            result["requires_review"] = True
            result["message"] = (
                "The documents match on available fields, "
                "but some fields could not be compared."
            )

        else:
            result["status"] = "match"
            result["requires_review"] = False
            result["message"] = (
                "All compared invoice fields match."
            )

        return result