# Synthetic Invoice Extraction Evaluation

> This is a controlled synthetic benchmark, not a real-world accuracy study. The dataset contains generated digital-text PDFs only. It does not measure OCR, image processing, spreadsheet extraction, or generalization to real invoices.

## Summary

| Metric | Measured result |
|---|---:|
| Documents | 3 |
| Document processing success rate | 100.00% |
| Document processing failure rate | 0.00% |
| Fully correct document rate (all 9 expected fields) | 100.00% |
| Field-level exact-match accuracy | 100.00% (27/27) |
| Mean processing + extraction time | 0.026876 s |
| Median processing + extraction time | 0.017176 s |

## Per-document results

| Document | Processing | Correct fields | Field accuracy | Time (s) |
|---|---|---:|---:|---:|
| synthetic_invoice_001.pdf | Success | 9/9 | 100.00% | 0.048179 |
| synthetic_invoice_002.pdf | Success | 9/9 | 100.00% | 0.017176 |
| synthetic_invoice_003.pdf | Success | 9/9 | 100.00% | 0.015274 |

## Field-level details

### synthetic_invoice_001.pdf

| Field | Expected | Actual | Correct |
|---|---|---|---|
| invoice_number | `"INV-2026-101"` | `"INV-2026-101"` | Yes |
| invoice_date | `"2026-12-01"` | `"2026-12-01"` | Yes |
| supplier_name | `"ABC Traders"` | `"ABC Traders"` | Yes |
| customer_name | `"XYZ Corporation"` | `"XYZ Corporation"` | Yes |
| subtotal | `"1000.00"` | `"1000.00"` | Yes |
| tax | `"150.00"` | `"150.00"` | Yes |
| total | `"1150.00"` | `"1150.00"` | Yes |
| currency | `"BDT"` | `"BDT"` | Yes |
| line_items | `[{"description": "Paper A4", "quantity": "10", "unit_price": "100.00", "amount": "1000.00"}]` | `[{"description": "Paper A4", "quantity": "10", "unit_price": "100.00", "amount": "1000.00"}]` | Yes |

### synthetic_invoice_002.pdf

| Field | Expected | Actual | Correct |
|---|---|---|---|
| invoice_number | `"INV-2026-102"` | `"INV-2026-102"` | Yes |
| invoice_date | `"2026-12-15"` | `"2026-12-15"` | Yes |
| supplier_name | `"Northwind Supplies"` | `"Northwind Supplies"` | Yes |
| customer_name | `"Contoso Ltd"` | `"Contoso Ltd"` | Yes |
| subtotal | `"900.00"` | `"900.00"` | Yes |
| tax | `"135.00"` | `"135.00"` | Yes |
| total | `"1035.00"` | `"1035.00"` | Yes |
| currency | `"BDT"` | `"BDT"` | Yes |
| line_items | `[{"description": "Printer Ink", "quantity": "2", "unit_price": "450.00", "amount": "900.00"}]` | `[{"description": "Printer Ink", "quantity": "2", "unit_price": "450.00", "amount": "900.00"}]` | Yes |

### synthetic_invoice_003.pdf

| Field | Expected | Actual | Correct |
|---|---|---|---|
| invoice_number | `"INV-2026-103"` | `"INV-2026-103"` | Yes |
| invoice_date | `"2026-12-20"` | `"2026-12-20"` | Yes |
| supplier_name | `"Delta Office Mart"` | `"Delta Office Mart"` | Yes |
| customer_name | `"Example Services"` | `"Example Services"` | Yes |
| subtotal | `"650.00"` | `"650.00"` | Yes |
| tax | `"97.50"` | `"97.50"` | Yes |
| total | `"747.50"` | `"747.50"` | Yes |
| currency | `"BDT"` | `"BDT"` | Yes |
| line_items | `[{"description": "Notebook", "quantity": "5", "unit_price": "80.00", "amount": "400.00"}, {"description": "Pen Set", "quantity": "2", "unit_price": "125.00", "amount": "250.00"}]` | `[{"description": "Notebook", "quantity": "5", "unit_price": "80.00", "amount": "400.00"}, {"description": "Pen Set", "quantity": "2", "unit_price": "125.00", "amount": "250.00"}]` | Yes |

## Method and limitations

- The script generates three invoices as digital-text PDF files using PyMuPDF.
- It sends each generated PDF through the project's `DocumentProcessor` and then the current `InvoiceExtractor`.
- Ground truth is embedded in the benchmark script and compared field by field.
- Monetary values are compared as decimal strings, not floating-point values.
- Timing includes document processing and extraction, but excludes PDF generation.
- The current extractor is rule-based. This benchmark does not evaluate an LLM.
- The sample is intentionally small and synthetic. Do not present these metrics as expected production or real-world performance.

## Reproduce

From the project root in PowerShell:

```powershell
$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe .\evaluation\run_synthetic_evaluation.py
```

The command regenerates the PDFs in `evaluation/synthetic_dataset/` and overwrites this report and `synthetic_evaluation_report.json`.
