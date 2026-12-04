# Evaluation report (rules only)

Dataset: 74 labeled valid files + 5 corrupted files + one 1000-page PDF. Generated deterministically (seed 42) by `run_evaluation.py`. Synthetic invoices: results show pipeline behavior on controlled data, not real-world invoice accuracy.

## Overall

| Metric | Value |
|---|---:|
| Processing success rate (valid files) | 100.0% |
| Processing failure rate (valid files) | 0.0% |
| Field-level accuracy | 93.4% |
| Fields missing (abstained) | 5.6% |
| Fields wrong | 1.1% |
| Fully correct documents | 91.9% |
| Imperfect documents flagged for manual review | 100.0% |
| Fully correct documents wrongly flagged | 0.0% |
| Corrupt files rejected gracefully | 5/5 |
| Time per document mean / median / p95 | 0.87s / 0.02s / 3.80s |
| 1000-page PDF processing time | 0.4s (completed) |

## By file type

| Type | Files | Success | Field accuracy | Mean time |
|---|---:|---:|---:|---:|
| csv_keyvalue | 4 | 100% | 100.0% | 0.01s |
| csv_tabular | 4 | 100% | 100.0% | 0.01s |
| digital_pdf | 20 | 100% | 100.0% | 0.01s |
| jpg | 6 | 100% | 100.0% | 1.76s |
| png | 6 | 100% | 100.0% | 1.74s |
| poor_quality_image | 6 | 100% | 18.5% | 3.88s |
| scanned_pdf | 6 | 100% | 100.0% | 2.06s |
| tiff | 4 | 100% | 100.0% | 1.79s |
| xlsx_keyvalue | 8 | 100% | 100.0% | 0.02s |
| xlsx_multi_sheet | 4 | 100% | 100.0% | 0.02s |
| xlsx_tabular | 6 | 100% | 100.0% | 0.02s |

## By field

| Field | Accuracy |
|---|---:|
| invoice_number | 94.6% |
| invoice_date | 93.2% |
| supplier_name | 91.9% |
| customer_name | 91.9% |
| subtotal | 91.9% |
| tax | 91.9% |
| total | 94.6% |
| currency | 98.6% |
| line_items | 91.9% |

## Failed or incorrect documents

- `poor_quality_image_01.png`: incorrect/missing: invoice_number, invoice_date, supplier_name, customer_name, subtotal, tax, line_items
- `poor_quality_image_02.png`: incorrect/missing: invoice_number, invoice_date, supplier_name, customer_name, subtotal, tax, line_items
- `poor_quality_image_03.png`: incorrect/missing: invoice_number, invoice_date, supplier_name, customer_name, subtotal, tax, total, currency, line_items
- `poor_quality_image_04.png`: incorrect/missing: supplier_name, customer_name, subtotal, tax, total, line_items
- `poor_quality_image_05.png`: incorrect/missing: invoice_date, supplier_name, customer_name, subtotal, tax, total, line_items
- `poor_quality_image_06.png`: incorrect/missing: invoice_number, invoice_date, supplier_name, customer_name, subtotal, tax, total, line_items

## Reproduce

```powershell
$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe .\evaluation\run_evaluation.py
```