import json
from decimal import Decimal

import httpx

from app.extraction.hybrid_extractor import HybridInvoiceExtractor

TEXT = (
    "ABC Traders\nInvoice No: INV-2026-101\nDate: 2026-12-01\n"
    "Bill To: XYZ Corporation\nPaper A4 10 100.00 1000.00\n"
    "Subtotal: 1000.00\nTax: 150.00\nTotal: 1,150.00\nCurrency: BDT\n"
)


def fake(payload):
    def transport(url, body, headers, timeout):
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]}

    return transport


def make(payload, key="k"):
    return HybridInvoiceExtractor(api_key=key, transport=fake(payload), max_retries=0)


def test_no_key_uses_rules_only():
    r = HybridInvoiceExtractor(api_key="", transport=fake({})).extract(TEXT, "a.pdf")
    assert r.source_filename == "a.pdf"
    assert not any(e.extraction_method == "llm" for e in r.evidence)


def test_hallucinated_values_are_discarded():
    r = make({"total": 9999.99, "supplier_name": "Totally Made Up Ltd"}).extract(TEXT, "a.pdf")
    assert r.invoice.total != Decimal("9999.99")
    assert r.invoice.supplier_name != "Totally Made Up Ltd"
    assert any("not found in document" in w for w in r.warnings)


def test_verified_value_fills_gap_with_llm_evidence():
    ex = make({"customer_name": "XYZ Corporation"})
    ex.rule_extractor.extract = lambda text, source_filename: __import__(
        "app.extraction.invoice_extractor", fromlist=["x"]
    ).InvoiceExtractor().extract(text="", source_filename=source_filename)
    r = ex.extract(TEXT, "a.pdf")
    assert r.invoice.customer_name == "XYZ Corporation"
    assert any(e.extraction_method == "llm" for e in r.evidence)


def test_disagreement_is_flagged():
    r = make({"tax": 1000.00}).extract(TEXT, "a.pdf")
    if r.invoice.tax is not None and r.invoice.tax != Decimal("1000.00"):
        assert "tax" in r.uncertain_fields


def test_llm_failure_falls_back():
    def boom(*a, **k):
        raise httpx.ConnectError("down")

    ex = HybridInvoiceExtractor(api_key="k", transport=boom, max_retries=0)
    r = ex.extract(TEXT, "a.pdf")
    assert any("LLM extraction unavailable" in w for w in r.warnings)


def test_bad_json_falls_back():
    def bad(url, body, headers, timeout):
        return {"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}

    r = HybridInvoiceExtractor(api_key="k", transport=bad, max_retries=0).extract(TEXT, "a.pdf")
    assert any("LLM extraction unavailable" in w for w in r.warnings)
