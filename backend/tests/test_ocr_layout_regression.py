"""Regression tests for a glossy invoice whose OCR text lost the white-on-blue
'Bill To' / 'Ship To' / 'Total' headings and misread some table cells."""

from decimal import Decimal

from app.extraction.invoice_extractor import InvoiceExtractor

LOST_HEADINGS = """A Q 123 Business Avenue
Acme Corporation New York, NY 10001, USA
Innovative Solutions. Lasting Value. billing@acmecorp.com
@ www.acmecorp.com
| NVO | C FE Invoice Number: INV-2025-0427
Invoice Date: Apr 27, 2025
Due Date: May 27, 2025
Currency: USD
Global Enterprises Ltd. Global Enterprises Ltd.
456 Commerce Blvd 789 Distribution Road
London, SW1A 1AA, UK London, SW1A 1AA, UK
# | Description | Quantity Unit Price Tax Amount
1 Wireless Mouse 2 25.00 20% 50.00
2 | USB-C Cable | 8 12.00 20% 36.00
3 Laptop Sleeve 1 35.00 20% 35.00
4 Monitor Stand | 1 45.00 20% 45.00
Subtotal: $166.00
Payment Terms: Sales Tax (20%): $33.20
Net 30 days. Please include the invoice number Total: $199.20
with your payment.
Account Name: Acme Corporation
Bank Name: Chase Bank
"""

NOISY_QUANTITIES = """Acme Corporation
Invoice Number: INV-2025-0427
Invoice Date: Apr 27, 2025
Bill To: Ship To:
Global Enterprises Ltd. Global Enterprises Ltd.
1 Wireless Mouse 2 25.00 20% 50.00
2 USB-C Cable 3) 12.00 20% 36.00
3 Laptop Sleeve 1 35.00 20% 35.00
4 Monitor Stand il 45.00 20% 45.00
Subtotal: $166.00
Sales Tax (20%): $33.20
Total: $199.20
"""


def test_supplier_is_not_the_customer_and_trailing_address_is_trimmed():
    invoice = InvoiceExtractor().extract(LOST_HEADINGS, "inv.png").invoice

    assert invoice.supplier_name == "Acme Corporation"
    assert invoice.customer_name == "Global Enterprises Ltd."


def test_totals_and_currency_are_extracted():
    invoice = InvoiceExtractor().extract(LOST_HEADINGS, "inv.png").invoice

    assert invoice.subtotal == Decimal("166.00")
    assert invoice.tax == Decimal("33.20")
    assert invoice.total == Decimal("199.20")
    assert invoice.currency == "USD"


def test_table_pipes_are_removed_from_descriptions():
    invoice = InvoiceExtractor().extract(LOST_HEADINGS, "inv.png").invoice

    assert [i.description for i in invoice.line_items] == [
        "Wireless Mouse",
        "USB-C Cable",
        "Laptop Sleeve",
        "Monitor Stand",
    ]


def test_misread_quantity_is_flagged_not_silently_trusted():
    result = InvoiceExtractor().extract(LOST_HEADINGS, "inv.png")

    # OCR read "3" as "8": 8 x 12.00 != 36.00, so it must go to review.
    assert "line_items" in result.uncertain_fields


def test_noisy_quantity_tokens_are_repaired_only_when_amount_matches():
    result = InvoiceExtractor().extract(NOISY_QUANTITIES, "inv.png")
    quantities = [i.quantity for i in result.invoice.line_items]

    assert quantities == [Decimal("2"), Decimal("3"), Decimal("1"), Decimal("1")]
    assert "line_items" not in result.uncertain_fields
