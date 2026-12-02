
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from datetime import datetime

from app.extraction.invoice_models import (
    FieldEvidence,
    InvoiceData,
    InvoiceExtractionResult,
    InvoiceLineItem,
)


class InvoiceExtractor:
    """Extract invoice fields from document text using explicit patterns."""

    FIELD_PATTERNS = {
        "invoice_number": [
            r"\b(?:invoice|inv)\s*(?:number|no\.?|#)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"\b(?:bill)\s*(?:number|no\.?|#)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
        ],
        "supplier_name": [
            r"^\s*(?:supplier|vendor|seller)\s*[:\-]\s*(.+?)\s*$",
        ],
        "customer_name": [
            r"^\s*(?:customer|buyer|bill\s+to|sold\s+to)\s*[:\-]\s*(.+?)\s*$",
        ],
        "subtotal": [
            r"^\s*(?:sub\s*total|subtotal)\s*[:\-]?\s*([^\n]+)$",
        ],
        "tax": [
            r"^\s*(?:tax|vat|sales\s+tax|gst)\s*[:\-]?\s*([^\n]+)$",
        ],
        "total": [
            r"^\s*(?:grand\s+total|invoice\s+total|total\s+due|amount\s+due|total)\s*[:\-]?\s*([^\n]+)$",
        ],
    }

    DATE_PATTERN = re.compile(
        r"^\s*(?:invoice\s+date|date)\s*[:\-]\s*(.+?)\s*$",
        re.IGNORECASE,
    )

    LINE_ITEM_PATTERN = re.compile(
        r"^\s*(?P<description>.+?)\s+"
        r"(?P<quantity>\d+(?:\.\d+)?)\s+"
        r"(?P<unit_price>\d[\d,]*\.\d{2})\s+"
        r"(?P<amount>\d[\d,]*\.\d{2})\s*$"
    )

    CURRENCY_CODES = {
        "BDT": "BDT",
        "USD": "USD",
        "EUR": "EUR",
        "GBP": "GBP",
        "INR": "INR",
        "JPY": "JPY",
        "CAD": "CAD",
        "AUD": "AUD",
    }

    def extract(
        self,
        text: str,
        source_filename: str,
    ) -> InvoiceExtractionResult:
        """Extract available invoice information from document text."""

        if not isinstance(text, str):
            raise TypeError("Invoice text must be a string.")

        if not isinstance(source_filename, str) or not source_filename.strip():
            raise ValueError("Source filename must not be empty.")

        result = InvoiceExtractionResult(
            source_filename=source_filename,
        )

        if not text.strip():
            result.missing_fields = [
                "invoice_number",
                "invoice_date",
                "supplier_name",
                "customer_name",
                "subtotal",
                "tax",
                "total",
                "currency",
                "line_items",
            ]
            result.warnings.append(
                "No document text was available for extraction."
            )
            return result

        lines = [
            line.strip()
            for line in text.splitlines()
            if line.strip()
        ]

        values: dict[str, object] = {}

        for field_name, patterns in self.FIELD_PATTERNS.items():
            extracted = self._find_labeled_value(
                lines,
                patterns,
            )

            if extracted is None:
                continue

            raw_value, source_line = extracted

            if field_name in {"subtotal", "tax", "total"}:
                amount = self._parse_amount(raw_value)

                if amount is None:
                    result.uncertain_fields.append(field_name)
                    result.warnings.append(
                        f"Could not reliably parse {field_name}."
                    )
                    continue

                values[field_name] = amount

            else:
                values[field_name] = raw_value.strip()

            result.evidence.append(
                FieldEvidence(
                    field_name=field_name,
                    source_text=source_line,
                    extraction_method="regex",
                )
            )

        invoice_date = self._extract_date(lines)

        if invoice_date is not None:
            parsed_date, source_line, ambiguous = invoice_date

            if ambiguous:
                result.uncertain_fields.append("invoice_date")
                result.warnings.append(
                    "Invoice date is ambiguous and was not normalized."
                )
            elif parsed_date is not None:
                values["invoice_date"] = parsed_date

                result.evidence.append(
                    FieldEvidence(
                        field_name="invoice_date",
                        source_text=source_line,
                        extraction_method="regex",
                    )
                )

        currency = self._extract_currency(text)

        if currency is not None:
            currency_code, source_line, ambiguous = currency

            if ambiguous:
                result.uncertain_fields.append("currency")
                result.warnings.append(
                    "Currency symbol is ambiguous; currency was not assigned."
                )
            else:
                values["currency"] = currency_code

                result.evidence.append(
                    FieldEvidence(
                        field_name="currency",
                        source_text=source_line,
                        extraction_method="regex",
                    )
                )

        line_items = self._extract_line_items(lines)

        for item in line_items:
            result.evidence.append(
                FieldEvidence(
                    field_name="line_items",
                    source_text=item.source_text or "",
                    extraction_method="regex",
                )
            )

        result.invoice = InvoiceData(
            **values,
            line_items=line_items,
        )

        required_fields = [
            "invoice_number",
            "invoice_date",
            "supplier_name",
            "customer_name",
            "subtotal",
            "tax",
            "total",
            "currency",
            "line_items",
        ]

        for field_name in required_fields:
            field_value = getattr(result.invoice, field_name)

            if field_value is None or field_value == []:
                if field_name not in result.uncertain_fields:
                    result.missing_fields.append(field_name)

        return result

    @staticmethod
    def _find_labeled_value(
        lines: list[str],
        patterns: list[str],
    ) -> tuple[str, str] | None:
        """Find the first value matching one of the supplied labels."""

        for line in lines:
            for pattern in patterns:
                match = re.search(
                    pattern,
                    line,
                    flags=re.IGNORECASE,
                )

                if match:
                    value = match.group(1).strip()

                    if value:
                        return value, line

        return None

    @staticmethod
    def _parse_amount(value: str) -> Decimal | None:
        """Parse a monetary amount without using floating-point arithmetic."""

        cleaned = value.strip()

        cleaned = re.sub(
            r"^(?:BDT|USD|EUR|GBP|INR|Tk\.?|αº│)\s*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )

        cleaned = cleaned.replace(",", "")
        cleaned = cleaned.replace(chr(8364), '')
        cleaned = cleaned.replace("αº│", "").strip()

        if cleaned.startswith("(") and cleaned.endswith(")"):
            cleaned = "-" + cleaned[1:-1].strip()

        cleaned = cleaned.replace(" ", "")

        try:
            amount = Decimal(cleaned)

            if not amount.is_finite():
                return None

            return amount

        except InvalidOperation:
            return None

    @staticmethod
    def _extract_date(
        lines: list[str],
    ) -> tuple[str | None, str, bool] | None:
        """Parse an explicitly labelled date conservatively."""

        for line in lines:
            match = InvoiceExtractor.DATE_PATTERN.search(line)

            if not match:
                continue

            raw_date = match.group(1).strip()

            formats = (
                "%Y-%m-%d",
                "%Y/%m/%d",
                "%d-%b-%Y",
                "%d %b %Y",
                "%d-%B-%Y",
                "%d %B %Y",
            )

            for date_format in formats:
                try:
                    parsed = datetime.strptime(
                        raw_date,
                        date_format,
                    ).date()

                    return parsed.isoformat(), line, False

                except ValueError:
                    continue

            numeric_match = re.fullmatch(
                r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})",
                raw_date,
            )

            if numeric_match:
                first = int(numeric_match.group(1))
                second = int(numeric_match.group(2))
                year = int(numeric_match.group(3))

                # A date such as 03/04/2026 is ambiguous.
                if first <= 12 and second <= 12:
                    return None, line, True

                try:
                    if first > 12:
                        parsed = datetime(year, second, first).date()
                    else:
                        parsed = datetime(year, first, second).date()

                    return parsed.isoformat(), line, False

                except ValueError:
                    return None, line, True

            return None, line, True

        return None

    @classmethod
    def _extract_currency(
        cls,
        text: str,
    ) -> tuple[str | None, str, bool] | None:
        """Identify explicit currency codes or unambiguous symbols."""

        for line in text.splitlines():
            for code, currency in cls.CURRENCY_CODES.items():
                match = re.search(
                    rf"\b{code}\b",
                    line,
                    flags=re.IGNORECASE,
                )

                if match:
                    return currency, line.strip(), False

            if re.search(r"\bBDT\b|\bTk\.?\b|αº│", line, re.IGNORECASE):
                return "BDT", line.strip(), False

            if "Γé¼" in line:
                return "EUR", line.strip(), False

            if "┬ú" in line:
                return "GBP", line.strip(), False

            if any(ord(char) == 8364 for char in line):
                return "EUR", line.strip(), False
            if "$" in line:
                return None, line.strip(), True

        return None

    @classmethod
    def _extract_line_items(
        cls,
        lines: list[str],
    ) -> list[InvoiceLineItem]:
        """Extract rows matching a conservative four-column pattern."""

        items: list[InvoiceLineItem] = []

        for line in lines:
            match = cls.LINE_ITEM_PATTERN.match(line)

            if not match:
                continue

            description = match.group("description").strip()

            # Avoid interpreting labelled invoice totals as products.
            if re.search(
                r"\b(subtotal|grand total|tax|vat|total due)\b",
                description,
                re.IGNORECASE,
            ):
                continue

            try:
                quantity = Decimal(match.group("quantity"))
                unit_price = Decimal(
                    match.group("unit_price").replace(",", "")
                )
                amount = Decimal(
                    match.group("amount").replace(",", "")
                )

            except InvalidOperation:
                continue

            items.append(
                InvoiceLineItem(
                    description=description,
                    quantity=quantity,
                    unit_price=unit_price,
                    amount=amount,
                    source_text=line,
                )
            )

        return items
