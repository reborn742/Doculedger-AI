
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.extraction.invoice_models import (
    FieldEvidence,
    InvoiceData,
    InvoiceExtractionResult,
    InvoiceLineItem,
    InvoiceTaxBreakdown,
)


class InvoiceExtractor:
    """Extract invoice data using multilingual, evidence-based patterns."""

    MIN_VALID_YEAR = 1900
    MAX_VALID_YEAR = 2100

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

    FIELD_PATTERNS = {
        "invoice_number": [
            r"\b(?:invoice|inv)\s*(?:number|no\.?|#)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"\b(?:bill)\s*(?:number|no\.?|#)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"\b(?:factura|fatura|facture|fattura)\s+(?:no\.?|n[º°.]?|numero|number)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"\bnumero\s+fattura\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"\b(?:rechnungsnummer|factuurnummer)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"\b(?:numero\s+de\s+factura|número\s+de\s+factura|numero\s+de\s+facture)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"发票号码\s*[:：]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"رقم\s+الفاتورة\s*[:：]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"چالان\s*نمبر\s*[:：]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"চালান\s*নং\s*[:：]?\s*([A-Z0-9][A-Z0-9/_-]*)",
            r"\bFatura\s+Simplificada\s+Nr\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]*)",
        ],
        "invoice_type": [
            r"^\s*(?:document\s+type|invoice\s+type|tipo\s+de\s+factura|tipo\s+de\s+fatura|natureza|type\s+de\s+facture|rechnungsart)\s*[:：-]\s*(.+)$",
        ],
        "supplier_name": [
            r"^\s*(?:supplier|vendor|seller|proveedor|fornecedor|fournisseur|lieferant|fornitore|leverancier)\s*[:：-]\s*(.+?)\s*$",
            r"^\s*from\s*[:：]\s*(?!\d)(.+?)\s*$",
            r"^\s*(?:vendedor|vendeur)\s*[:：-]\s*(.+?)\s*$",
            r"^\s*(?:المورد|البائع)\s*[:：-]\s*(.+?)\s*$",
            r"^\s*(?:供应商)\s*[:：-]\s*(.+?)\s*$",
            r"^\s*(?:সরবরাহকারী)\s*[:：-]\s*(.+?)\s*$",
        ],
        "customer_name": [
            r"^\s*(?:customer|buyer|bill\s+to|sold\s+to|cliente|comprador|client|kunde|klant|acquirente|nome)\s*[:：-]\s*(.+?)\s*$",
            r"^\s*(?:المشتري|العميل)\s*[:：-]\s*(.+?)\s*$",
            r"^\s*(?:客户名称|购方)\s*[:：-]\s*(.+?)\s*$",
            r"^\s*(?:ক্রেতা|গ্রাহক)\s*[:：-]\s*(.+?)\s*$",
        ],
        "supplier_address": [
            r"^\s*(?:supplier\s+address|vendor\s+address|fornecedor\s+morada|morada\s+do\s+fornecedor|address\s+of\s+supplier)\s*[:：-]\s*(.+)$",
            r"^\s*(?:عنوان\s+المورد|供应商地址|সরবরাহকারীর\s+ঠিকানা)\s*[:：-]\s*(.+)$",
        ],
        "customer_address": [
            r"^\s*(?:customer\s+address|billing\s+address|shipping\s+address|morada\s+do\s+cliente|endereço\s+do\s+cliente)\s*[:：-]\s*(.+)$",
            r"^\s*(?:عنوان\s+العميل|客户地址|গ্রাহকের\s+ঠিকানা)\s*[:：-]\s*(.+)$",
        ],
        "supplier_tax_id": [
            r"^\s*(?:supplier\s+tax\s+id|vat\s+number|vat\s+id|tax\s+id|nif|número\s+de\s+contribuinte|contribuinte\s+n[ºo.]?)\s*[:：-]?\s*([A-Z0-9./ -]+)$",
            r"^\s*(?:رقم\s+ضريبة\s+المورد|供应商税号|সরবরাহকারীর\s+টিআইএন)\s*[:：-]?\s*([A-Z0-9./ -]+)$",
        ],
        "customer_tax_id": [
            r"^\s*(?:customer\s+tax\s+id|customer\s+vat|buyer\s+tax\s+id|nif\s+cliente)\s*[:：-]?\s*([A-Z0-9./ -]+)$",
            r"^\s*(?:رقم\s+ضريبة\s+العميل|客户税号|গ্রাহকের\s+টিআইএন)\s*[:：-]?\s*([A-Z0-9./ -]+)$",
        ],
        "purchase_order": [
            r"^\s*(?:purchase\s+order|po\s+(?:number|no\.?)|order\s+number|pedido\s+n[ºo.]?|ordem\s+de\s+compra|bestellnummer|bon\s+de\s+commande)\s*[:#-]?\s*(.+)$",
        ],
        "subtotal": [
            r"^\s*(?:sub\s*total|subtotal|importe\s+neto|base\s+imponible|base\s+tributável|base\s+imponivel|sous[- ]total|zwischensumme|imponibile|subtotaal|base\s+imp\.?)\s*[:：-]?\s*([^\n]+)$",
            r"^\s*(?:المجموع\s+الفرعي|المبلغ\s+قبل\s+الضريبة)\s*[:：-]?\s*([^\n]+)$",
            r"^\s*(?:小计|税前金额)\s*[:：-]?\s*([^\n]+)$",
            r"^\s*(?:উপমোট|কর-পূর্ব মোট)\s*[:：-]?\s*([^\n]+)$",
        ],
        "tax": [
            r"\b(?:sales\s+tax|tax|vat|gst|iva|impuesto|impostos?|tva|mwst|ust|imposta|btw|taxe|steuer)\s*(?:\([^)]*\))?\s*[:：-]\s*([^\n]+)$",
            r"^\s*(?:ضريبة|ضريبة\s+القيمة\s+المضافة)\s*[:：-]?\s*([^\n]+)$",
            r"^\s*(?:增值税|税额)\s*[:：-]?\s*([^\n]+)$",
            r"^\s*(?:ভ্যাট|কর)\s*[:：-]?\s*([^\n]+)$",
        ],
        "total": [
            r"\b(?:grand\s+total|invoice\s+total|total\s+due|amount\s+due|importe\s+total|total\s+a\s+pagar|valor\s+total|montant\s+total|gesamtbetrag|rechnungsbetrag|totale\s+fattura|totaalbedrag|totaal)\s*[:：-]\s*([^\n]+)$",
            r"(?<![\w-])total\s*[:：-]\s*([^\n]+)$",
            r"^\s*(?:المجموع\s+الكلي|الإجمالي|المبلغ\s+الإجمالي)\s*[:：-]?\s*([^\n]+)$",
            r"^\s*(?:合计|总计|价税合计)\s*[:：-]?\s*([^\n]+)$",
            r"^\s*(?:সর্বমোট|মোট মূল্য|মোট)\s*[:：-]?\s*([^\n]+)$",
        ],
        "discount": [
            r"^\s*(?:discount|desconto|descuento|rabais|remise|nachlass|sconto|korting|خصم|折扣|ছাড়)\s*[:：-]?\s*(.+)$",
        ],
        "shipping": [
            r"^\s*(?:shipping|delivery|freight|transport|portes|envio|envío|entrega|versand|spedizione|verzending|الشحن|运费|পরিবহন)\s*[:：-]?\s*(.+)$",
        ],
        "amount_due": [
            r"^\s*(?:amount\s+due|balance\s+due|total\s+due|saldo\s+em\s+divida|valor\s+em\s+falta|solde\s+dû|restbetrag|saldo\s+te\s+betalen|المبلغ\s+المستحق|应付金额|বকেয়া)\s*[:：-]?\s*(.+)$",
        ],
        "amount_paid": [
            r"^\s*(?:amount\s+paid|paid|payment\s+received|valor\s+pago|valor\s+recebido|montant\s+payé|bezahlt|betaald|المبلغ\s+المدفوع|已付金额|পরিশোধিত)\s*[:：-]?\s*(.+)$",
        ],
        "payment_method": [
            r"^\s*(?:payment\s+method|payment\s+type|forma\s+pag\.?|forma\s+de\s+pagamento|método\s+de\s+pago|mode\s+de\s+paiement|zahlungsart|betalingswijze|طريقة\s+الدفع|付款方式|পরিশোধের\s+পদ্ধতি)\s*[:：-]?\s*(.+)$",
        ],
        "payment_reference": [
            r"^\s*(?:payment\s+reference|transaction\s+id|transaction\s+reference|referência\s+de\s+pagamento|referencia\s+de\s+pago|référence\s+de\s+paiement|transaktionsnummer)\s*[:：-]?\s*(.+)$",
        ],
        "payment_terms": [
            r"^\s*(?:payment\s+terms|terms\s+of\s+payment|condições\s+de\s+pagamento|condiciones\s+de\s+pago|conditions\s+de\s+paiement|zahlungsbedingungen)\s*[:：-]?\s*(.+)$",
        ],
        "notes": [
            r"^\s*(?:notes|remarks|observations|observações|observaciones|commentaires|bemerkungen|opmerkingen|ملاحظات|备注|মন্তব্য)\s*[:：-]\s*(.+)$",
        ],
    }

    DATE_LABELS = {
        "invoice_date": (
            r"invoice\s+date|date\s+of\s+issue|\bdate\b|fecha|data|date\s+de\s+facture|"
            r"rechnungsdatum|fattura\s+data|factuurdatum|"
            r"تاريخ\s+الفاتورة|开票日期|چالان\s+کی\s+تاریخ|چালানের\s+তারিখ"
        ),
        "due_date": (
            r"due\s+date|payment\s+due|fecha\s+de\s+vencimiento|"
            r"data\s+de\s+vencimento|date\s+d'échéance|fälligkeitsdatum|"
            r"scadenza|vervaldatum|تاريخ\s+الاستحقاق|到期日|পরিশোধের\s+শেষ\s+তারিখ"
        ),
        "payment_date": (
            r"payment\s+date|date\s+paid|fecha\s+de\s+pago|"
            r"data\s+de\s+pagamento|date\s+de\s+paiement|"
            r"zahlungsdatum|betalingsdatum|تاريخ\s+الدفع|付款日期|পরিশোধের\s+তারিখ"
        ),
    }

    NUMBER_TOKEN = r"[+-]?\d[\d.,\u00a0\u202f ]*"

    NUMBERED_LINE_ITEM_PATTERN = re.compile(
        rf"^\s*(?P<item_number>\d{{1,4}})\s+"
        rf"(?P<description>.+?)\s+"
        rf"(?P<quantity>\d+(?:[.,]\d+)?)\s+"
        rf"(?P<unit_price>{NUMBER_TOKEN})\s+"
        rf"(?P<tax_rate>\d{{1,2}}(?:[.,]\d+)?\s*%)\s+"
        rf"(?P<amount>{NUMBER_TOKEN})\s*$"
    )

    LINE_ITEM_PATTERN = re.compile(
        rf"^\s*(?P<description>.+?)\s+"
        rf"(?P<quantity>\d+(?:[.,]\d+)?)\s+"
        rf"(?P<unit_price>{NUMBER_TOKEN})\s+"
        rf"(?P<amount>{NUMBER_TOKEN})\s*$"
    )

    SPLIT_LINE_ITEM_PATTERN = re.compile(
        rf"^\s*(?P<quantity>\d+(?:[.,]\d+)?)\s+"
        rf"(?P<unit_price>\d+(?:[.,]\d{{1,2}})?)\s+"
        rf"(?P<vat>\d{{1,2}}(?:[.,]\d+)?\s*%)\s*$"
    )

    MULTIPLIED_LINE_ITEM_PATTERN = re.compile(
        rf"^\s*(?P<quantity>\d+(?:[.,]\d+)?)\s*[xX×]\s*"
        rf"(?P<unit_price>{NUMBER_TOKEN})\s*"
        rf"(?:=|:)?\s*(?P<amount>{NUMBER_TOKEN})\s*$"
    )

    VAT_DESCRIPTION_PATTERN = re.compile(
        r"^\s*(?P<vat>\d{1,2}(?:[.,]\d+)?\s*%)\s*(?P<description>.+?)\s*$"
    )

    VAT_SUMMARY_PATTERN = re.compile(
        r"^\s*\d{1,2}(?:[.,]\d+)?\s*%\s+"
        r"\d[\d.,]*\s+\d[\d.,]*"
        r"(?:\s+\d[\d.,]*)?\s*$"
    )

    TAX_EXPLANATION_PATTERN = re.compile(
        r"^\s*(?:iva\s+inclu[ií]do|vat\s+included|tax\s+included|"
        r"imposto\s+inclu[ií]do|tva\s+incluse|taxe\s+incluse)\b",
        re.IGNORECASE,
    )

    CURRENCY_CODES = {
        code: code
        for code in (
            "BDT", "USD", "EUR", "GBP", "INR", "JPY", "CNY",
            "CAD", "AUD", "CHF", "BRL", "MXN", "AED", "SAR",
            "PKR", "NPR", "SGD", "HKD", "NZD", "ZAR", "TRY",
            "PLN", "SEK", "NOK", "DKK",
        )
    }

    MONTH_NAMES = {
        "janvier": "January", "janv": "Jan",
        "enero": "January", "ene": "Jan",
        "janeiro": "January", "januar": "January",
        "gennaio": "January", "januari": "January",
        "febrero": "February", "février": "February",
        "fevrier": "February", "fev": "Feb",
        "fevereiro": "February", "februar": "February",
        "febbraio": "February", "februari": "February",
        "marzo": "March", "mars": "March",
        "março": "March", "marco": "March",
        "märz": "March", "maerz": "March", "maart": "March",
        "abril": "April", "avril": "April",
        "aprile": "April", "april": "April",
        "mayo": "May", "mai": "May",
        "maggio": "May", "mei": "May",
        "junio": "June", "juin": "June",
        "junho": "June", "juni": "June", "giugno": "June",
        "julio": "July", "juillet": "July",
        "julho": "July", "juli": "July", "luglio": "July",
        "agosto": "August", "août": "August",
        "aout": "August", "august": "August",
        "setiembre": "September", "septiembre": "September",
        "septembre": "September", "setembro": "September",
        "september": "September", "settembre": "September",
        "oktober": "October", "octobre": "October",
        "outubro": "October", "ottobre": "October",
        "octubre": "October",
        "noviembre": "November", "novembre": "November",
        "novembro": "November", "november": "November",
        "diciembre": "December", "décembre": "December",
        "decembre": "December", "dezembro": "December",
        "dezember": "December", "dicembre": "December",
        "december": "December",
    }

    SUPPLIER_SUFFIX_PATTERN = re.compile(
        r"\b(?:lda\.?|ltd\.?|limited|s\.?a\.?r\.?l\.?|"
        r"gmbh|s\.?l\.?|s\.?r\.?l\.?|b\.?v\.?|"
        r"inc\.?|incorporated|corp\.?|corporation|company|co\.?)\s*$",
        re.IGNORECASE,
    )

    @staticmethod
    def _normalize_label(value: str) -> str:
        normalized = unicodedata.normalize("NFKD", value)
        return "".join(
            char for char in normalized
            if not unicodedata.combining(char)
        ).casefold()

    @classmethod
    def _validated_date(
        cls,
        parsed: date,
        source_line: str,
    ) -> tuple[str | None, str, bool]:
        if not cls.MIN_VALID_YEAR <= parsed.year <= cls.MAX_VALID_YEAR:
            return None, source_line, True
        return parsed.isoformat(), source_line, False

    @staticmethod
    def _add_evidence(
        result: InvoiceExtractionResult,
        field_name: str,
        source_text: str,
    ) -> None:
        if not source_text.strip():
            return

        result.evidence.append(
            FieldEvidence(
                field_name=field_name,
                source_text=source_text.strip(),
                extraction_method="regex",
            )
        )

    @classmethod
    def _add_uncertain(
        cls,
        result: InvoiceExtractionResult,
        field_name: str,
        message: str,
    ) -> None:
        if field_name not in result.uncertain_fields:
            result.uncertain_fields.append(field_name)
        if message not in result.warnings:
            result.warnings.append(message)

    def extract(
        self,
        text: str,
        source_filename: str,
    ) -> InvoiceExtractionResult:
        if not isinstance(text, str):
            raise TypeError("Invoice text must be a string.")

        if not isinstance(source_filename, str) or not source_filename.strip():
            raise ValueError("Source filename must not be empty.")

        result = InvoiceExtractionResult(source_filename=source_filename)

        if not text.strip():
            result.missing_fields = list(self.REQUIRED_FIELDS)
            result.warnings.append(
                "No document text was available for extraction."
            )
            return result

        # Normalize ASCII whitespace only. Unicode whitespace characters
        # may represent bytes in incorrectly decoded UTF-8 text; changing
        # them here would prevent _recover_mojibake() from restoring labels.
        lines = [
            re.sub(r"[ \t\f\v]+", " ", line).strip(" \t\f\v\r")
            for line in text.split("\n")
            if line.strip(" \t\f\v\r")
        ]

        # OCR often reads table borders as isolated "|" characters.
        lines = [self._clean_ocr_pipes(line) for line in lines]
        lines = [line for line in lines if line]

        values: dict[str, object] = {}

        # Extract explicitly labeled fields.
        for field_name, patterns in self.FIELD_PATTERNS.items():
            # A combined Bill To / Ship To header is not itself a customer
            # name. Handle its following column row separately.
            if field_name == "customer_name":
                customer = self._extract_column_customer_name(lines)

                if customer is not None:
                    value, source_line = customer
                    values[field_name] = value
                    self._add_evidence(result, field_name, source_line)
                    continue

                if any(
                    re.search(r"\bbill\s+to\b.*\bship\s+to\b", line, re.I)
                    for line in lines
                ):
                    continue

            if field_name == "payment_terms":
                payment_terms = self._extract_payment_terms(lines)

                if payment_terms is not None:
                    value, source_line = payment_terms
                    values[field_name] = value
                    self._add_evidence(result, field_name, source_line)
                    continue

            extracted = self._find_labeled_value(lines, patterns)

            if extracted is None:
                continue

            raw_value, source_line = extracted

            # Reject a tax-label fragment captured as payment terms
            # when OCR has merged multiple invoice fields onto one line.
            if (
                field_name == "payment_terms"
                and re.match(
                    r"^\s*(?:sales\s+tax|tax|vat|gst|iva|impuesto|"
                    r"impostos?|tva|mwst|ust|imposta|btw|taxe|steuer)\b",
                    raw_value,
                    re.IGNORECASE,
                )
            ):
                continue

            if field_name in {
                "subtotal", "tax", "total", "discount",
                "shipping", "amount_due", "amount_paid",
            }:
                amount = self._parse_amount(raw_value)

                if amount is None:
                    self._add_uncertain(
                        result,
                        field_name,
                        f"Could not reliably parse {field_name}.",
                    )
                    continue

                values[field_name] = amount
            else:
                values[field_name] = raw_value.strip()

            self._add_evidence(result, field_name, source_line)

        # Customer fallback: label alone on a line, or a doubled Bill To /
        # Ship To name when OCR lost the white-on-dark column headings.
        if "customer_name" not in values:
            customer = self._extract_unlabeled_customer(lines)

            if customer is not None:
                value, source_line = customer
                values["customer_name"] = value
                self._add_evidence(result, "customer_name", source_line)

        # Colon-less totals ("Sales Tax (20%) $33.20") when OCR dropped ":".
        for field_name in ("subtotal", "tax", "total"):
            if field_name in values:
                continue

            lenient = self._extract_lenient_amount(lines, field_name)

            if lenient is not None:
                amount, source_line = lenient
                values[field_name] = amount
                self._add_evidence(result, field_name, source_line)

        # Receipt number fallback.
        if "invoice_number" not in values:
            receipt_number = self._extract_receipt_number(lines)
            if receipt_number is not None:
                value, source_line = receipt_number
                values["invoice_number"] = value
                self._add_evidence(result, "invoice_number", source_line)

        # Date extraction.
        for field_name in ("invoice_date", "due_date", "payment_date"):
            extracted_date = self._extract_date(lines, field_name)

            if extracted_date is None:
                continue

            parsed_date, source_line, ambiguous = extracted_date

            if ambiguous:
                self._add_uncertain(
                    result,
                    field_name,
                    f"{field_name.replace('_', ' ').title()} is ambiguous or invalid.",
                )
            elif parsed_date is not None:
                values[field_name] = parsed_date
                self._add_evidence(result, field_name, source_line)

        # Supplier fallback: legal business suffix in the document header.
        if "supplier_name" not in values:
            supplier = self._extract_header_supplier(lines)

            if supplier is not None:
                value, source_line = supplier
                values["supplier_name"] = value
                self._add_evidence(result, "supplier_name", source_line)

        # Supplier fallback: the payee in the bank details is the supplier.
        if "supplier_name" not in values:
            payee = self._extract_payee_supplier(lines)

            if payee is not None:
                value, source_line = payee
                values["supplier_name"] = value
                self._add_evidence(result, "supplier_name", source_line)

        # Portuguese receipt fallback: the tax number is often labeled
        # "Contribuinte No" rather than "NIF".
        if "supplier_tax_id" not in values:
            tax_id = self._extract_tax_id(lines)

            if tax_id is not None:
                value, source_line = tax_id
                values["supplier_tax_id"] = value
                self._add_evidence(result, "supplier_tax_id", source_line)

        # Tax summary may supply tax and taxable base when labels are absent.
        tax_breakdown = self._extract_tax_breakdown(lines)

        if tax_breakdown:
            values["tax_breakdown"] = tax_breakdown

            for item in tax_breakdown:
                self._add_evidence(
                    result,
                    "tax_breakdown",
                    item.source_text or "",
                )

            if len(tax_breakdown) == 1:
                breakdown = tax_breakdown[0]

                if "tax" not in values and breakdown.tax_amount is not None:
                    values["tax"] = breakdown.tax_amount
                    self._add_evidence(
                        result,
                        "tax",
                        breakdown.source_text or "",
                    )

                if (
                    "subtotal" not in values
                    and breakdown.taxable_base is not None
                    and breakdown.tax_amount is not None
                ):
                    values["subtotal"] = breakdown.taxable_base
                    self._add_evidence(
                        result,
                        "subtotal",
                        breakdown.source_text or "",
                    )

                if "total" not in values and breakdown.tax_amount is not None:
                    if breakdown.taxable_base is not None:
                        calculated_total = (
                            breakdown.taxable_base + breakdown.tax_amount
                        )
                        values["total"] = calculated_total
                        self._add_evidence(
                            result,
                            "total",
                            breakdown.source_text or "",
                        )

        # Currency.
        currency = self._extract_currency(text)

        if currency is not None:
            currency_code, source_line, ambiguous = currency

            if ambiguous:
                self._add_uncertain(
                    result,
                    "currency",
                    "Currency symbol is ambiguous; currency was not assigned.",
                )
            else:
                values["currency"] = currency_code
                self._add_evidence(result, "currency", source_line)

        # Line items.
        line_items = self._extract_line_items(lines)

        for item in line_items:
            self._add_evidence(
                result,
                "line_items",
                item.source_text or "",
            )

        values["line_items"] = line_items

        # Flag rows whose quantity x unit price does not match the amount
        # (typically an OCR misread). The value is not changed.
        inconsistent = self._inconsistent_line_items(line_items)

        if inconsistent:
            self._add_uncertain(
                result,
                "line_items",
                "Line item quantity x unit price does not match the amount "
                "(possible OCR error): " + "; ".join(inconsistent),
            )

        result.invoice = InvoiceData(**values)

        for field_name in self.REQUIRED_FIELDS:
            field_value = getattr(result.invoice, field_name)

            if field_value is None or field_value == []:
                if field_name not in result.uncertain_fields:
                    result.missing_fields.append(field_name)

        return result

    @staticmethod
    def _extract_payment_terms(
        lines: list[str],
    ) -> tuple[str, str] | None:
        """Find explicit payment terms, including terms in merged OCR lines."""
        patterns = (
            r"\bnet\s+\d+\s+days?\b",
            r"\bdue\s+on\s+receipt\b",
            r"\bcash\s+on\s+delivery\b",
            r"\bwithin\s+\d+\s+days?\b",
            r"\bupon\s+receipt\b",
            r"\bprepaid\b",
            r"\bimmediate(?:ly)?\b",
        )

        for line in lines:
            for pattern in patterns:
                match = re.search(pattern, line, re.IGNORECASE)
                if match:
                    return match.group(0).strip(), line

        return None

    @staticmethod
    def _recover_mojibake(value: str) -> str | None:
        """Recover UTF-8 text incorrectly decoded as Latin-1/Windows-1252."""
        raw = bytearray()

        try:
            for character in value:
                codepoint = ord(character)
                if codepoint <= 0xFF:
                    raw.append(codepoint)
                else:
                    raw.extend(character.encode("cp1252"))

            recovered = raw.decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return None

        return recovered if recovered != value else None

    @staticmethod
    def _find_labeled_value(
        lines: list[str],
        patterns: list[str],
    ) -> tuple[str, str] | None:
        for line in lines:
            recovered = InvoiceExtractor._recover_mojibake(line)
            candidates = [line]

            if recovered is not None:
                candidates.append(recovered)

            for candidate in candidates:
                for pattern in patterns:
                    match = re.search(
                        pattern,
                        candidate,
                        flags=re.IGNORECASE,
                    )

                    if match:
                        value = match.group(1).strip()
                        if value:
                            return value, line

        return None

    @classmethod
    def _extract_column_customer_name(
        cls,
        lines: list[str],
    ) -> tuple[str, str] | None:
        """Extract a customer name when Bill To and Ship To share a row.

        Only returns a value when the OCR text clearly repeats the same
        customer name in both columns. It does not guess which of two
        different names is the billing customer.
        """
        for index, line in enumerate(lines):
            if not (
                re.search(r"\bbill\s+to\b", line, re.IGNORECASE)
                and re.search(r"\bship\s+to\b", line, re.IGNORECASE)
            ):
                continue

            if index + 1 >= len(lines):
                continue

            candidate = lines[index + 1].strip()

            # OCR may flatten two identical column values into one line:
            # "Global Enterprises Ltd. Global Enterprises Ltd."
            words = candidate.split()

            if len(words) < 2 or len(words) % 2:
                continue

            midpoint = len(words) // 2
            first_half = " ".join(words[:midpoint]).strip()
            second_half = " ".join(words[midpoint:]).strip()

            if (
                first_half
                and first_half.casefold() == second_half.casefold()
                and not re.search(r"\d", first_half)
            ):
                return first_half, candidate

        return None

    @staticmethod
    def _clean_ocr_pipes(line: str) -> str:
        cleaned = re.sub(r"(?:^|(?<=\s))[|¦]+(?=\s|$)", " ", line)
        return re.sub(r"[ \t]+", " ", cleaned).strip()

    @staticmethod
    def _repeated_phrase(text: str) -> str | None:
        """Return X when text starts with the same phrase X twice."""
        words = text.split()

        for size in range(2, len(words) // 2 + 1):
            first = " ".join(words[:size])
            second = " ".join(words[size : 2 * size])

            if first.casefold() == second.casefold() and not re.search(
                r"\d", first
            ):
                return first

        return None

    @classmethod
    def _trim_to_company_suffix(cls, candidate: str) -> str | None:
        """Cut trailing address/OCR junk after a legal suffix word."""
        match = re.match(
            r"^(?P<name>.*?\b(?:corporation|corp|incorporated|inc|ltd|"
            r"limited|llc|gmbh|company)\b\.?)(?P<rest>\s+.+)$",
            candidate,
            re.IGNORECASE,
        )

        if not match:
            return None

        rest = match.group("rest").strip()
        tokens = rest.split()

        if re.search(r"[\d,]", rest) or all(len(t) <= 3 for t in tokens):
            return match.group("name").strip()

        return None

    @classmethod
    def _extract_unlabeled_customer(
        cls,
        lines: list[str],
    ) -> tuple[str, str] | None:
        label_only = re.compile(
            r"^(?:bill(?:ed)?\s+to|sold\s+to|customer|buyer|client)\s*:?\s*$",
            re.IGNORECASE,
        )

        for index, line in enumerate(lines[:-1]):
            next_line = lines[index + 1]

            if label_only.match(line) and ":" not in next_line:
                phrase = cls._repeated_phrase(next_line) or next_line
                return phrase.strip(), next_line

            phrase = cls._repeated_phrase(line)

            if (
                phrase is not None
                and ":" not in line
                and re.match(r"^\d{1,6}\s+\S", next_line)
            ):
                return phrase, line

        return None

    @classmethod
    def _extract_payee_supplier(
        cls,
        lines: list[str],
    ) -> tuple[str, str] | None:
        pattern = re.compile(
            r"^(?:account\s+name|account\s+holder|beneficiary(?:\s+name)?|"
            r"payee|pay\s+to)\s*:\s*(.+?)\s*$",
            re.IGNORECASE,
        )

        for line in lines:
            match = pattern.match(line)

            if match and not re.search(r"\d{4,}", match.group(1)):
                return match.group(1).strip(), line

        return None

    @classmethod
    def _extract_lenient_amount(
        cls,
        lines: list[str],
        field_name: str,
    ) -> tuple[Decimal, str] | None:
        labels = {
            "subtotal": r"(?:sub\s*total)",
            "tax": r"(?:sales\s+tax|tax|vat|gst)(?:\s*\([^)]*\))?",
            "total": r"(?:grand\s+total|total(?:\s+due)?)",
        }
        pattern = re.compile(
            rf"(?:^|\s){labels[field_name]}\s+[$€£]\s*(\d[\d.,]*)\s*$",
            re.IGNORECASE,
        )

        for line in lines:
            match = pattern.search(line)

            if match:
                amount = cls._parse_amount(match.group(1))

                if amount is not None:
                    return amount, line

        return None

    @staticmethod
    def _inconsistent_line_items(items: list[InvoiceLineItem]) -> list[str]:
        problems: list[str] = []

        for item in items:
            if (
                item.quantity is None
                or item.unit_price is None
                or item.amount is None
                or item.discount is not None
            ):
                continue

            expected = item.quantity * item.unit_price
            candidates = [expected]

            if item.tax_rate is not None:
                candidates.append(expected * (1 + item.tax_rate / 100))

            if not any(abs(c - item.amount) <= Decimal("0.02") for c in candidates):
                problems.append(item.description or item.source_text or "?")

        return problems

    @staticmethod
    def _repair_noisy_numbered_row(line: str) -> str | None:
        """Repair an OCR-damaged quantity token in a numbered table row.

        Only accepted by the caller when quantity x unit price matches
        the printed amount, so no value is invented.
        """
        match = re.match(
            r"^(?P<n>\d{1,3})\s+(?P<desc>.+?)\s+(?P<q>\S{1,3})\s+"
            r"(?P<up>\d[\d.,]*)\s+(?P<rate>\d{1,2}(?:[.,]\d+)?\s*%)\s+"
            r"(?P<amt>\d[\d.,]*)\s*$",
            line,
        )

        if not match:
            return None

        token = re.sub(r"^[^\w|!]+|[^\w|!]+$", "", match.group("q"))
        if token and not any(ch.isdigit() for ch in token) and set(token) <= set("lIi|!"):
            token = "1"
        token = token.translate(str.maketrans("lIi|!Oo", "1111000"))

        if not token.isdigit():
            return None

        return (
            f"{match.group('n')} {match.group('desc')} {token} "
            f"{match.group('up')} {match.group('rate')} {match.group('amt')}"
        )

    @classmethod
    def _extract_receipt_number(
        cls,
        lines: list[str],
    ) -> tuple[str, str] | None:
        patterns = (
            r"\b(FS\s+[A-Z0-9]+/\d{3,})\b",
            r"\b(?:fatura\s+simplificada\s+nr\.?)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]+)",
        )

        for line in lines:
            for pattern in patterns:
                match = re.search(pattern, line, re.IGNORECASE)
                if match:
                    return match.group(1).strip(" '\""), line

        return None

    @classmethod
    def _extract_header_supplier(
        cls,
        lines: list[str],
    ) -> tuple[str, str] | None:
        excluded = re.compile(
            r"\b(?:fatura|factura|invoice|simplificada|original|"
            r"contribuinte|nif|tel|telefone|taxa|total)\b",
            re.IGNORECASE,
        )

        for line in lines[:12]:
            candidate = line.strip(" \t,;:-")

            if len(candidate) < 4:
                continue

            # Lines such as 'Customer: X' or 'Bill To: X' belong to other fields.
            if re.match(r"^[A-Za-z][A-Za-z .#/]{0,30}\s*[:：]\s*\S", candidate):
                continue

            # A doubled Bill To / Ship To value is not a supplier.
            if cls._repeated_phrase(candidate) is not None:
                continue

            # "Acme Corporation New York, NY 10001" -> "Acme Corporation"
            trimmed = cls._trim_to_company_suffix(candidate)

            if trimmed is not None:
                if re.search(
                    r"\b(?:customer|client|buyer|bill|ship|sold)\b",
                    trimmed,
                    re.IGNORECASE,
                ) or not re.match(r"^[A-Za-z][A-Za-z0-9&.'-]{2,}", trimmed):
                    continue

                candidate = trimmed

            if cls.SUPPLIER_SUFFIX_PATTERN.search(candidate):
                if re.search(r"\d{4,}", candidate):
                    continue
                if excluded.search(candidate):
                    continue

                # OCR can flatten two identical Bill To / Ship To
                # column names into one line. Do not mistake that
                # duplicated value for a supplier name.
                words = candidate.split()
                if len(words) >= 2 and len(words) % 2 == 0:
                    midpoint = len(words) // 2
                    first_half = " ".join(words[:midpoint])
                    second_half = " ".join(words[midpoint:])

                    if first_half.casefold() == second_half.casefold():
                        continue

                return candidate, line

        # Fallback: a short plain company name printed as the first header line.
        not_a_name = re.compile(
            r"\b(?:receipt|bill|statement|page|quotation|quote|order|"
            r"delivery|credit|debit|copy|duplicate)\b",
            re.IGNORECASE,
        )

        for line in lines[:2]:
            candidate = line.strip(" \t,;:-")
            words = candidate.split()

            if (
                3 < len(candidate) <= 60
                and 1 <= len(words) <= 5
                and not re.search(r"\d", candidate)
                and ":" not in candidate
                and not excluded.search(candidate)
                and not not_a_name.search(candidate)
            ):
                return candidate, line

        return None

    @staticmethod
    def _extract_tax_id(
        lines: list[str],
    ) -> tuple[str, str] | None:
        pattern = re.compile(
            r"\b(?:NIF|VAT\s*(?:NO|NUMBER)?|"
            r"Contribuinte\s*(?:No\.?|N[º°.]?)?)\s*[:#-]?\s*"
            r"([A-Z0-9][A-Z0-9./-]{5,})",
            re.IGNORECASE,
        )

        for line in lines[:20]:
            match = pattern.search(line)
            if match:
                return match.group(1).strip(), line

        return None

    @staticmethod
    def _parse_amount(value: str) -> Decimal | None:
        if not isinstance(value, str):
            return None

        cleaned = value.strip()
        if not cleaned:
            return None

        negative = cleaned.startswith("(") and cleaned.endswith(")")
        if negative:
            cleaned = cleaned[1:-1].strip()

        cleaned = re.sub(
            r"(?i)\b(?:BDT|USD|EUR|GBP|INR|JPY|CNY|CAD|AUD|CHF|"
            r"BRL|MXN|AED|SAR|PKR|NPR|SGD|HKD|NZD|ZAR|TRY|PLN|"
            r"SEK|NOK|DKK|Tk\.?)\b",
            "",
            cleaned,
        )

        for symbol in (
            "€", "£", "৳", "₹", "¥", "$", "₩",
            "د.إ", "ر.س",
        ):
            cleaned = cleaned.replace(symbol, "")

        cleaned = (
            cleaned.replace("\u00a0", "")
            .replace("\u202f", "")
            .replace(" ", "")
        )

        match = re.match(r"^[+-]?\d[\d.,]*", cleaned)
        if not match:
            return None

        cleaned = match.group(0)

        sign = ""
        if cleaned.startswith(("-", "+")):
            sign = cleaned[0]
            cleaned = cleaned[1:]

        if not cleaned or not any(char.isdigit() for char in cleaned):
            return None

        comma_count = cleaned.count(",")
        dot_count = cleaned.count(".")

        if comma_count and dot_count:
            decimal_separator = (
                "," if cleaned.rfind(",") > cleaned.rfind(".") else "."
            )
            grouping_separator = (
                "." if decimal_separator == "," else ","
            )
            cleaned = cleaned.replace(grouping_separator, "")
            cleaned = cleaned.replace(decimal_separator, ".")

        elif comma_count:
            parts = cleaned.split(",")

            if comma_count == 1 and len(parts[-1]) in (1, 2):
                cleaned = ".".join(parts)
            elif all(len(part) == 3 for part in parts[1:]):
                cleaned = "".join(parts)
            else:
                return None

        elif dot_count:
            parts = cleaned.split(".")

            if dot_count > 1:
                if all(len(part) == 3 for part in parts[1:]):
                    cleaned = "".join(parts)
                else:
                    return None

            elif len(parts[-1]) == 3 and len(parts[0]) <= 3:
                cleaned = "".join(parts)

        cleaned = sign + cleaned

        if negative:
            cleaned = "-" + cleaned.lstrip("+-")

        try:
            amount = Decimal(cleaned)
            return amount if amount.is_finite() else None
        except InvalidOperation:
            return None

    @classmethod
    def _extract_date(
        cls,
        lines: list[str],
        field_name: str = "invoice_date",
    ) -> tuple[str | None, str, bool] | None:
        label_pattern = cls.DATE_LABELS.get(
            field_name,
            cls.DATE_LABELS["invoice_date"],
        )

        date_pattern = re.compile(
            rf"^\s*(?:{label_pattern})\s*[:：-]\s*(.+?)\s*$",
            re.IGNORECASE,
        )

        french_context = bool(
            re.search(
                r"\b(?:facture|fournisseur|sous[- ]?total|tva|montant)\b",
                " ".join(lines),
                re.IGNORECASE,
            )
        )

        formats = (
            "%Y-%m-%d",
            "%Y/%m/%d",
            "%d-%b-%Y",
            "%d %b %Y",
            "%d-%B-%Y",
            "%d %B %Y",
            "%B %d, %Y",
            "%b %d, %Y",
        )

        date_formats = (
            formats + ("%d-%m-%Y", "%d/%m/%Y")
            if french_context
            else formats
        )

        for line in lines:
            match = date_pattern.search(line)

            if match:
                raw_date = match.group(1).strip()
            elif field_name == "invoice_date":
                match = re.search(
                    r"\b(\d{4}[-/]\d{2}[-/]\d{2})"
                    r"(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?",
                    line,
                )
                if not match:
                    continue
                raw_date = match.group(1)
            else:
                continue

            for date_format in date_formats:
                try:
                    parsed = datetime.strptime(
                        raw_date,
                        date_format,
                    ).date()
                    return cls._validated_date(parsed, line)
                except ValueError:
                    continue

            normalized_date = raw_date.casefold()

            for localized, english in cls.MONTH_NAMES.items():
                normalized_date = re.sub(
                    rf"\b{re.escape(localized)}\b",
                    english,
                    normalized_date,
                    flags=re.IGNORECASE,
                )

            for date_format in date_formats:
                try:
                    parsed = datetime.strptime(
                        normalized_date,
                        date_format,
                    ).date()
                    return cls._validated_date(parsed, line)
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

                if not cls.MIN_VALID_YEAR <= year <= cls.MAX_VALID_YEAR:
                    return None, line, True

                # If both components can be months, do not guess locale.
                if first <= 12 and second <= 12:
                    return None, line, True

                try:
                    if first > 12:
                        parsed = date(year, second, first)
                    else:
                        parsed = date(year, first, second)

                    return cls._validated_date(parsed, line)
                except ValueError:
                    return None, line, True

            return None, line, True

        return None

    @classmethod
    def _extract_currency(
        cls,
        text: str,
    ) -> tuple[str | None, str, bool] | None:
        lines = text.splitlines()

        # Explicit currency codes take precedence over symbols anywhere
        # in the document.
        for line in lines:
            for code, currency in cls.CURRENCY_CODES.items():
                match = re.search(
                    rf"\b{re.escape(code)}\b",
                    line,
                    flags=re.IGNORECASE,
                )
                if match:
                    return currency, line.strip(), False

        # Explicit currency names and unambiguous symbols.
        for line in lines:
            if re.search(r"\bBDT\b|\bTk\.?\b|\u09f3", line, re.IGNORECASE):
                return "BDT", line.strip(), False

            if re.search(r"\b(?:euros?|eur)\b", line, re.IGNORECASE):
                return "EUR", line.strip(), False

            if re.search(r"\b(?:pounds?|gbp)\b", line, re.IGNORECASE):
                return "GBP", line.strip(), False

            if re.search(r"\b(?:rupees?|inr)\b", line, re.IGNORECASE):
                return "INR", line.strip(), False

            if "\u20ac" in line or "\u00e2\u201a\u00ac" in line:
                return "EUR", line.strip(), False

            if "\u00a3" in line or "\u00c2\u00a3" in line:
                return "GBP", line.strip(), False

            if "\u20b9" in line or "\u00e2\u201a\u00b9" in line:
                return "INR", line.strip(), False

        # Ambiguous symbols are considered only if no explicit identifier
        # was found anywhere in the document.
        for line in lines:
            if "$" in line or "¥" in line:
                return None, line.strip(), True

        return None

    @classmethod
    def _extract_tax_breakdown(
        cls,
        lines: list[str],
    ) -> list[InvoiceTaxBreakdown]:
        results: list[InvoiceTaxBreakdown] = []

        for line in lines:
            match = re.match(
                r"^\s*(?P<rate>\d{1,2}(?:[.,]\d+)?\s*%)\s+"
                r"(?P<base>\d[\d.,]*)\s+"
                r"(?P<tax>\d[\d.,]*)"
                r"(?:\s+(?P<total>\d[\d.,]*))?\s*$",
                line,
            )

            if not match:
                continue

            rate_text = match.group("rate").replace("%", "").strip()
            rate = cls._parse_amount(rate_text)
            base = cls._parse_amount(match.group("base"))
            tax = cls._parse_amount(match.group("tax"))

            if rate is None or base is None or tax is None:
                continue

            if base < 0 or tax < 0:
                continue

            results.append(
                InvoiceTaxBreakdown(
                    tax_category="VAT",
                    tax_rate=rate,
                    taxable_base=base,
                    tax_amount=tax,
                    source_text=line,
                )
            )

        return results

    @classmethod
    def _extract_line_items(
        cls,
        lines: list[str],
    ) -> list[InvoiceLineItem]:
        excluded_descriptions = re.compile(
            r"\b(?:subtotal|grand total|tax|vat|total due|total|"
            r"iva|tva|mwst|btw|impuesto|steuer|imposta|"
            r"items|itens|quantidade|quantity|description|"
            r"descrição|descricao|valor|base|taxa|"
            r"taxa valor|valor iva|base imp)\b",
            re.IGNORECASE,
        )

        items: list[InvoiceLineItem] = []
        consumed_indexes: set[int] = set()

        # First pass: numbered rows with quantity, unit price,
        # VAT percentage and line amount.
        for index, line in enumerate(lines):
            match = cls.NUMBERED_LINE_ITEM_PATTERN.match(line)

            if not match:
                repaired = cls._repair_noisy_numbered_row(line)
                repaired_match = (
                    cls.NUMBERED_LINE_ITEM_PATTERN.match(repaired)
                    if repaired
                    else None
                )

                if repaired_match is not None:
                    q = cls._parse_amount(repaired_match.group("quantity"))
                    u = cls._parse_amount(repaired_match.group("unit_price"))
                    a = cls._parse_amount(repaired_match.group("amount"))

                    if (
                        q is not None
                        and u is not None
                        and a is not None
                        and abs(q * u - a) <= Decimal("0.02")
                    ):
                        match = repaired_match

            if not match:
                continue

            description = match.group("description").strip()

            if (
                not description
                or excluded_descriptions.search(
                    cls._normalize_label(description)
                )
            ):
                continue

            quantity = cls._parse_amount(match.group("quantity"))
            unit_price = cls._parse_amount(match.group("unit_price"))
            tax_rate = cls._parse_amount(
                match.group("tax_rate").replace("%", "").strip()
            )
            amount = cls._parse_amount(match.group("amount"))

            if (
                quantity is None
                or unit_price is None
                or tax_rate is None
                or amount is None
                or quantity <= 0
                or unit_price < 0
                or tax_rate < 0
                or amount < 0
            ):
                continue

            items.append(
                InvoiceLineItem(
                    description=description,
                    quantity=quantity,
                    unit_price=unit_price,
                    tax_rate=tax_rate,
                    amount=amount,
                    line_total=amount,
                    source_text=line,
                )
            )
            consumed_indexes.add(index)

        # Second pass: quantity x unit price = line amount.
        for index, line in enumerate(lines):
            if index in consumed_indexes:
                continue

            match = cls.MULTIPLIED_LINE_ITEM_PATTERN.match(line)
            if not match:
                continue

            quantity = cls._parse_amount(match.group("quantity"))
            unit_price = cls._parse_amount(match.group("unit_price"))
            amount = cls._parse_amount(match.group("amount"))

            if (
                quantity is None
                or unit_price is None
                or amount is None
                or quantity <= 0
                or unit_price < 0
                or amount < 0
            ):
                continue

            description = None
            tax_rate = None
            description_index = index - 1

            if description_index >= 0:
                candidate = lines[description_index]
                vat_match = cls.VAT_DESCRIPTION_PATTERN.match(candidate)

                if vat_match:
                    tax_rate = cls._parse_amount(
                        vat_match.group("vat").replace("%", "").strip()
                    )
                    description = vat_match.group("description").strip()
                else:
                    description = candidate.strip()

                if (
                    not description
                    or excluded_descriptions.search(
                        cls._normalize_label(description)
                    )
                    or re.fullmatch(r"[\d\s.,%+-]+", description)
                ):
                    description = None
                    tax_rate = None

            items.append(
                InvoiceLineItem(
                    description=description,
                    quantity=quantity,
                    unit_price=unit_price,
                    tax_rate=tax_rate,
                    amount=amount,
                    line_total=amount,
                    source_text=(
                        f"{lines[description_index]} | {line}"
                        if description is not None
                        else line
                    ),
                )
            )

            consumed_indexes.add(index)
            if description_index >= 0 and description is not None:
                consumed_indexes.add(description_index)

        # Third pass: split description and quantity/price/VAT rows.
        for index, line in enumerate(lines):
            if index in consumed_indexes:
                continue

            match = cls.SPLIT_LINE_ITEM_PATTERN.match(line)
            if not match:
                continue

            description_index = index - 1
            if description_index < 0:
                continue

            description = lines[description_index].strip()

            if (
                not description
                or excluded_descriptions.search(
                    cls._normalize_label(description)
                )
                or re.fullmatch(r"[\d\s.,%+-]+", description)
            ):
                continue

            quantity = cls._parse_amount(match.group("quantity"))
            unit_price = cls._parse_amount(match.group("unit_price"))
            tax_rate = cls._parse_amount(
                match.group("vat").replace("%", "").strip()
            )

            if (
                quantity is None
                or unit_price is None
                or tax_rate is None
                or quantity <= 0
                or unit_price < 0
            ):
                continue

            amount = quantity * unit_price

            items.append(
                InvoiceLineItem(
                    description=description,
                    quantity=quantity,
                    unit_price=unit_price,
                    tax_rate=tax_rate,
                    amount=amount,
                    line_total=amount,
                    source_text=f"{description} | {line}",
                )
            )

            consumed_indexes.add(index)
            consumed_indexes.add(description_index)

        # Fourth pass: conventional single-line item rows.
        for index, line in enumerate(lines):
            if index in consumed_indexes:
                continue

            if cls.VAT_SUMMARY_PATTERN.match(line):
                continue

            match = cls.LINE_ITEM_PATTERN.match(line)
            if not match:
                continue

            description = match.group("description").strip()

            if excluded_descriptions.search(
                cls._normalize_label(description)
            ):
                continue

            quantity = cls._parse_amount(match.group("quantity"))
            unit_price = cls._parse_amount(match.group("unit_price"))
            amount = cls._parse_amount(match.group("amount"))

            if (
                quantity is None
                or unit_price is None
                or amount is None
                or quantity <= 0
                or unit_price < 0
                or amount < 0
            ):
                continue

            items.append(
                InvoiceLineItem(
                    description=description,
                    quantity=quantity,
                    unit_price=unit_price,
                    amount=amount,
                    line_total=amount,
                    source_text=line,
                )
            )

        return items
