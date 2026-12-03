# Evaluation

## Evaluation status

A controlled synthetic evaluation has been completed using three generated digital-text PDF invoices.

This benchmark measures the current `DocumentProcessor` and rule-based `InvoiceExtractor` pipeline. It is a reproducible functional benchmark, not a representative real-world accuracy study.

### Latest completed synthetic benchmark

| Metric | Result |
|---|---:|
| Synthetic PDF documents | 3 |
| Processing success rate | 100.00% |
| Processing failure rate | 0.00% |
| Field-level exact-match accuracy | 100.00% (27/27) |
| Fully correct document rate | 100.00% |
| Mean processing + extraction time | 0.026876 seconds |
| Median processing + extraction time | 0.017176 seconds |

The timing is from one local run and should not be interpreted as a general performance guarantee. Re-running the benchmark may produce different timing measurements.

Detailed results are available in:

- `synthetic_evaluation_report.md`
- `synthetic_evaluation_report.json`

Reproduce the benchmark from the project root in PowerShell:

```powershell
$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe .\evaluation\run_synthetic_evaluation.py
```

The script generates the synthetic PDF dataset and overwrites the JSON and Markdown reports.

## Benchmark methodology

1. Generate three synthetic invoice PDFs with known expected values.
2. Process each PDF using the project's `DocumentProcessor`.
3. Pass extracted text to the current `InvoiceExtractor`.
4. Compare the extracted invoice number, date, supplier, customer, subtotal, tax, total, currency, and line items against embedded ground truth.
5. Compare monetary and quantity values using normalized decimal representations.
6. Record processing success, field-level correctness, fully correct document rate, and processing plus extraction time.

PDF generation time is excluded from the processing-time measurements.

## Evaluation limitations

The synthetic benchmark does not measure:

- Real-world invoice extraction accuracy.
- OCR accuracy on scanned PDFs or images.
- Image-processing accuracy.
- Spreadsheet extraction accuracy.
- Generalization to unseen invoice layouts.
- Performance on large or approximately 1,000-page PDFs.
- Production throughput or concurrent processing.

The current extractor is rule/regular-expression based. It is not an LLM-backed extraction pipeline.

## Further evaluation required

A representative labeled real-document evaluation remains outstanding.

Before publishing broader extraction metrics:

1. Assemble a representative set of permitted invoice documents.
2. Create ground-truth labels for invoice number, date, supplier, customer, subtotal, tax, total, currency, and line items.
3. Record the document format and whether each PDF is digital or scanned.
4. Run the system without manually changing extracted outputs.
5. Compare extracted values against ground truth using documented normalization rules.
6. Record per-document processing time and total run time.
7. Record successful, partially successful, and failed documents.
8. Preserve the dataset version, test environment, software commit, and evaluation script.

For the real-document evaluation, report:

| Metric | Definition |
|---|---|
| Field-level exact-match accuracy | Correct evaluated field values / all evaluated field values |
| Per-field accuracy | Correct values for a field / labeled values for that field |
| Document success rate | Documents meeting predefined success criteria / all evaluated documents |
| Failure rate | Documents that failed processing / all evaluated documents |
| Mean processing time | Mean per-document processing time |
| Median processing time | Median per-document processing time |
| OCR-specific performance | Results on scanned documents, reported separately |

Do not invent or estimate these values. Define document success criteria before conducting the evaluation. Report partial extraction separately from complete extraction.

## Responsible reporting

- Do not present synthetic benchmark metrics as real-world accuracy.
- Separate results by document format and digital/scanned status.
- Disclose OCR limitations and the effect of OCR errors on downstream extraction.
- Do not claim approximately 1,000-page PDF performance without a dedicated benchmark.
- Keep human review in the workflow for uncertain or flagged invoice values.
