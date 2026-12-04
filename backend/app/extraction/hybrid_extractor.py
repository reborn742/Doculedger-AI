"""Hybrid invoice extractor: Gemini LLM + rule-based fallback.

- Rule-based InvoiceExtractor always runs first (baseline, offline).
- If GEMINI_API_KEY is set, Gemini extracts the same fields as JSON.
- Every LLM value is checked against the source text. Values that cannot
  be found in the document are discarded (never invented).
- Disagreements between LLM and rules are flagged for manual review.
- Any LLM failure (no key, timeout, bad JSON) falls back to rules only.

Environment:
    GEMINI_API_KEY           enables the LLM path (get one at aistudio.google.com/apikey)
    GEMINI_MODEL             default: gemini-2.5-flash
    LLM_EXTRACTION_ENABLED   default: true (set to false to force rules only)
    LLM_MAX_INPUT_CHARS      default: 60000
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

import httpx

from app.extraction.invoice_extractor import InvoiceExtractor
from app.extraction.invoice_models import (
    FieldEvidence,
    InvoiceExtractionResult,
    InvoiceLineItem,
)

logger = logging.getLogger(__name__)

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

SYSTEM_PROMPT = (
    "You extract structured data from business invoices. "
    "Use ONLY information that is explicitly present in the document text. "
    "If a field is missing or unclear, return null. Never guess, infer, "
    "calculate or invent values. Copy numbers exactly as printed (digits only, "
    "use '.' as the decimal separator, no currency symbols or thousands "
    "separators). Dates must be ISO format YYYY-MM-DD. Currency must be an "
    "ISO 4217 code only if the code or symbol is printed in the document. "
    "Respond with a single JSON object and nothing else."
)

USER_PROMPT_TEMPLATE = (
    "Extract these fields from the invoice text below.\n"
    "JSON schema:\n"
    "{{\n"
    '  "invoice_number": string|null,\n'
    '  "invoice_date": string|null,\n'
    '  "supplier_name": string|null,\n'
    '  "customer_name": string|null,\n'
    '  "subtotal": number|null,\n'
    '  "tax": number|null,\n'
    '  "total": number|null,\n'
    '  "currency": string|null,\n'
    '  "line_items": [{{"description": string|null, "quantity": number|null, '
    '"unit_price": number|null, "amount": number|null}}]\n'
    "}}\n\n"
    "INVOICE TEXT:\n<<<\n{text}\n>>>"
)

SCALAR_TEXT_FIELDS = ("invoice_number", "supplier_name", "customer_name")
AMOUNT_FIELDS = ("subtotal", "tax", "total")

Transport = Callable[[str, dict[str, Any], dict[str, str], float], dict[str, Any]]


def _http_transport(
    url: str, body: dict[str, Any], headers: dict[str, str], timeout: float
) -> dict[str, Any]:
    response = httpx.post(url, json=body, headers=headers, timeout=timeout)
    response.raise_for_status()
    return response.json()


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _number_values(text: str) -> set[Decimal]:
    """All numbers in the text, under both US and EU separator readings."""

    values: set[Decimal] = set()
    for token in re.findall(r"\d[\d.,\s]*\d|\d", text):
        token = token.strip()
        compact = re.sub(r"\s", "", token)
        candidates = {
            compact.replace(",", ""),  # 1,150.00
            compact.replace(".", "").replace(",", "."),  # 1.150,00
            compact.replace(",", "."),  # 1150,00
        }
        for candidate in candidates:
            try:
                values.add(Decimal(candidate))
            except InvalidOperation:
                continue
    return values


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


class HybridInvoiceExtractor:
    """Drop-in replacement for InvoiceExtractor.extract(text, source_filename)."""

    def __init__(
        self,
        rule_extractor: InvoiceExtractor | None = None,
        api_key: str | None = None,
        model: str | None = None,
        transport: Transport | None = None,
        timeout: float = 45.0,
        max_retries: int = 2,
    ) -> None:
        self.rule_extractor = rule_extractor or InvoiceExtractor()
        self.api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.transport = transport or _http_transport
        self.timeout = timeout
        self.max_retries = max_retries
        self.max_chars = int(os.getenv("LLM_MAX_INPUT_CHARS", "60000"))
        self.enabled = os.getenv("LLM_EXTRACTION_ENABLED", "true").lower() not in {
            "0",
            "false",
            "no",
        }

    @property
    def llm_available(self) -> bool:
        return bool(self.enabled and self.api_key)

    # ------------------------------------------------------------------ API

    def extract(self, text: str, source_filename: str) -> InvoiceExtractionResult:
        result = self.rule_extractor.extract(text=text, source_filename=source_filename)

        if not self.llm_available or not text.strip():
            return result

        try:
            llm_data = self._call_llm(text)
        except Exception as exc:  # noqa: BLE001 - fall back on any LLM failure
            logger.warning("LLM extraction failed (%s); using rule-based result.", type(exc).__name__)
            result.warnings.append(
                f"LLM extraction unavailable ({type(exc).__name__}); rule-based result used."
            )
            return result

        self._merge(result, llm_data, text)
        return result

    # ------------------------------------------------------------------ LLM

    def _call_llm(self, text: str) -> dict[str, Any]:
        truncated = text[: self.max_chars]
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": USER_PROMPT_TEMPLATE.format(text=truncated)}],
                }
            ],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
            },
        }
        headers = {"x-goog-api-key": str(self.api_key), "Content-Type": "application/json"}
        url = GEMINI_URL.format(model=self.model)

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                payload = self.transport(url, body, headers, self.timeout)
                raw = payload["candidates"][0]["content"]["parts"][0]["text"]
                return self._parse_json(raw)
            except httpx.HTTPStatusError as exc:
                last_error = exc
                if exc.response.status_code not in {429, 500, 502, 503, 504}:
                    break
            except (httpx.TransportError, KeyError, IndexError, ValueError) as exc:
                last_error = exc
            time.sleep(min(2**attempt, 4))
        raise last_error or RuntimeError("LLM call failed")

    @staticmethod
    def _parse_json(raw: str) -> dict[str, Any]:
        cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
        data = json.loads(cleaned)
        if not isinstance(data, dict):
            raise ValueError("LLM output is not a JSON object")
        return data

    # ---------------------------------------------------------------- merge

    def _merge(
        self, result: InvoiceExtractionResult, llm: dict[str, Any], text: str
    ) -> None:
        norm_text = _norm(text)
        numbers = _number_values(text)
        invoice = result.invoice

        def add_evidence(field: str, value: Any) -> None:
            result.evidence.append(
                FieldEvidence(
                    field_name=field,
                    source_text=str(value),
                    confidence=0.8,
                    extraction_method="llm",
                )
            )

        def mark_resolved(field: str) -> None:
            if field in result.missing_fields:
                result.missing_fields.remove(field)

        def flag(field: str, message: str) -> None:
            if field not in result.uncertain_fields:
                result.uncertain_fields.append(field)
            result.warnings.append(message)

        # Text fields
        for field in SCALAR_TEXT_FIELDS:
            value = llm.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            value = value.strip()
            if _norm(value) not in norm_text:
                result.warnings.append(f"LLM value for {field} not found in document; discarded.")
                continue
            current = getattr(invoice, field)
            if not current:
                setattr(invoice, field, value)
                mark_resolved(field)
                add_evidence(field, value)
            elif _norm(current) != _norm(value):
                flag(field, f"{field}: rules='{current}' vs LLM='{value}'. Manual review needed.")

        # Amount fields
        for field in AMOUNT_FIELDS:
            value = _to_decimal(llm.get(field))
            if value is None:
                continue
            if value not in numbers:
                result.warnings.append(f"LLM value for {field} not found in document; discarded.")
                continue
            current = getattr(invoice, field)
            if current is None:
                setattr(invoice, field, value)
                mark_resolved(field)
                add_evidence(field, value)
            elif Decimal(str(current)) != value:
                flag(field, f"{field}: rules={current} vs LLM={value}. Manual review needed.")

        # Currency: code or symbol must appear in text
        currency = llm.get("currency")
        if isinstance(currency, str) and currency.strip():
            code = currency.strip().upper()
            symbols = {"USD": "$", "EUR": "€", "GBP": "£", "BDT": "৳", "INR": "₹", "JPY": "¥"}
            if code.lower() in norm_text or (symbols.get(code) and symbols[code] in text):
                if not invoice.currency:
                    invoice.currency = code
                    mark_resolved("currency")
                    add_evidence("currency", code)
                elif invoice.currency.upper() != code:
                    flag("currency", f"currency: rules={invoice.currency} vs LLM={code}.")
            else:
                result.warnings.append("LLM currency not found in document; discarded.")

        # Date: must be valid ISO and its year must appear in the text
        raw_date = llm.get("invoice_date")
        if isinstance(raw_date, str) and raw_date.strip():
            try:
                parsed = date.fromisoformat(raw_date.strip())
                if str(parsed.year) not in text:
                    raise ValueError("year not in text")
                if not invoice.invoice_date:
                    invoice.invoice_date = parsed.isoformat()
                    mark_resolved("invoice_date")
                    add_evidence("invoice_date", parsed.isoformat())
                elif invoice.invoice_date != parsed.isoformat():
                    flag("invoice_date", f"invoice_date: rules={invoice.invoice_date} vs LLM={parsed.isoformat()}.")
            except ValueError:
                result.warnings.append("LLM invoice_date invalid or unsupported by text; discarded.")

        # Line items: only fill when rules found none; each amount must be in text
        llm_items = llm.get("line_items")
        if isinstance(llm_items, list) and llm_items:
            verified: list[InvoiceLineItem] = []
            for item in llm_items:
                if not isinstance(item, dict):
                    continue
                amounts = {k: _to_decimal(item.get(k)) for k in ("quantity", "unit_price", "amount")}
                if any(v is not None and v not in numbers for v in amounts.values()):
                    continue
                description = item.get("description")
                if isinstance(description, str) and _norm(description) not in norm_text:
                    description = None
                if description is None and all(v is None for v in amounts.values()):
                    continue
                verified.append(
                    InvoiceLineItem(
                        description=description,
                        quantity=amounts["quantity"],
                        unit_price=amounts["unit_price"],
                        amount=amounts["amount"],
                    )
                )
            if verified and not invoice.line_items:
                invoice.line_items = verified
                mark_resolved("line_items")
                add_evidence("line_items", f"{len(verified)} item(s)")
            elif verified and len(verified) != len(invoice.line_items):
                flag(
                    "line_items",
                    f"line_items: rules found {len(invoice.line_items)}, LLM found {len(verified)}.",
                )
