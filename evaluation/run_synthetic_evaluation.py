from __future__ import annotations

import json
import statistics
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf

from app.extraction.invoice_extractor import InvoiceExtractor
from app.processors.document_processor import DocumentProcessor


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = PROJECT_ROOT / "evaluation" / "synthetic_dataset"
REPORT_JSON = PROJECT_ROOT / "evaluation" / "synthetic_evaluation_report.json"
REPORT_MD = PROJECT_ROOT / "evaluation" / "synthetic_evaluation_report.md"

# These are deliberately synthetic, controlled digital-PDF test cases.
# They test the current digital-text + regex extraction path, not OCR quality
# or real-world invoice generalization.
CASES: list[dict[str, Any]] = [
    {
        "filename": "synthetic_invoice_001.pdf",
        "text": [
            "Invoice Number: INV-2026-101",
            "Invoice Date: 2026-12-01",
            "Supplier: ABC Traders",
            "Customer: XYZ Corporation",
            "Paper A4 10 100.00 1000.00",
            "Subtotal: BDT 1,000.00",
            "VAT: BDT 150.00",
            "Grand Total: BDT 1,150.00",
        ],
        "expected": {
            "invoice_number": "INV-2026-101",
            "invoice_date": "2026-12-01",
            "supplier_name": "ABC Traders",
            "customer_name": "XYZ Corporation",
            "subtotal": "1000.00",
            "tax": "150.00",
            "total": "1150.00",
            "currency": "BDT",
            "line_items": [
                {
                    "description": "Paper A4",
                    "quantity": "10",
                    "unit_price": "100.00",
                    "amount": "1000.00",
                }
            ],
        },
    },
    {
        "filename": "synthetic_invoice_002.pdf",
        "text": [
            "Invoice No: INV-2026-102",
            "Invoice Date: 15-Dec-2026",
            "Supplier: Northwind Supplies",
            "Customer: Contoso Ltd",
            "Printer Ink 2 450.00 900.00",
            "Subtotal: BDT 900.00",
            "Tax: BDT 135.00",
            "Total Due: BDT 1,035.00",
        ],
        "expected": {
            "invoice_number": "INV-2026-102",
            "invoice_date": "2026-12-15",
            "supplier_name": "Northwind Supplies",
            "customer_name": "Contoso Ltd",
            "subtotal": "900.00",
            "tax": "135.00",
            "total": "1035.00",
            "currency": "BDT",
            "line_items": [
                {
                    "description": "Printer Ink",
                    "quantity": "2",
                    "unit_price": "450.00",
                    "amount": "900.00",
                }
            ],
        },
    },
    {
        "filename": "synthetic_invoice_003.pdf",
        "text": [
            "Invoice #: INV-2026-103",
            "Date: 2026-12-20",
            "Vendor: Delta Office Mart",
            "Bill To: Example Services",
            "Notebook 5 80.00 400.00",
            "Pen Set 2 125.00 250.00",
            "Subtotal: BDT 650.00",
            "GST: BDT 97.50",
            "Invoice Total: BDT 747.50",
        ],
        "expected": {
            "invoice_number": "INV-2026-103",
            "invoice_date": "2026-12-20",
            "supplier_name": "Delta Office Mart",
            "customer_name": "Example Services",
            "subtotal": "650.00",
            "tax": "97.50",
            "total": "747.50",
            "currency": "BDT",
            "line_items": [
                {
                    "description": "Notebook",
                    "quantity": "5",
                    "unit_price": "80.00",
                    "amount": "400.00",
                },
                {
                    "description": "Pen Set",
                    "quantity": "2",
                    "unit_price": "125.00",
                    "amount": "250.00",
                },
            ],
        },
    },
]

SCALAR_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
)
ALL_FIELDS = (*SCALAR_FIELDS, "line_items")


def create_pdf(path: Path, lines: list[str]) -> None:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontsize=11)
        y += 28
    document.save(path)
    document.close()


def decimal_string(value: Any) -> str | None:
    if value is None:
        return None
    return format(Decimal(str(value)), "f")


def actual_line_items(invoice: Any) -> list[dict[str, str | None]]:
    return [
        {
            "description": item.description,
            "quantity": decimal_string(item.quantity),
            "unit_price": decimal_string(item.unit_price),
            "amount": decimal_string(item.amount),
        }
        for item in invoice.line_items
    ]


def evaluate_case(
    case: dict[str, Any],
    processor: DocumentProcessor,
    extractor: InvoiceExtractor,
) -> dict[str, Any]:
    pdf_path = DATASET_DIR / case["filename"]
    create_pdf(pdf_path, case["text"])

    started = time.perf_counter()
    processing = processor.process(pdf_path)

    extraction = None
    if processing.success:
        extraction = extractor.extract(
            processing.extracted_text,
            case["filename"],
        )
    elapsed_seconds = time.perf_counter() - started

    field_results: dict[str, dict[str, Any]] = {}
    if extraction is not None:
        invoice = extraction.invoice
        for field in SCALAR_FIELDS:
            actual = getattr(invoice, field)
            expected = case["expected"][field]

            if field in {"subtotal", "tax", "total"}:
                actual_value = decimal_string(actual)
            else:
                actual_value = actual

            field_results[field] = {
                "expected": expected,
                "actual": actual_value,
                "correct": actual_value == expected,
            }

        actual_items = actual_line_items(invoice)
        expected_items = case["expected"]["line_items"]
        field_results["line_items"] = {
            "expected": expected_items,
            "actual": actual_items,
            "correct": actual_items == expected_items,
        }

    correct_fields = sum(
        1 for result in field_results.values() if result["correct"]
    )
    evaluated_fields = len(ALL_FIELDS)
    extraction_complete = (
        processing.success
        and evaluated_fields == len(field_results)
        and correct_fields == evaluated_fields
    )

    return {
        "filename": case["filename"],
        "document_type": "pdf",
        "processing_success": processing.success,
        "page_count": processing.page_count,
        "extraction_method": (
            processing.pages[0].extraction_method
            if processing.pages
            else None
        ),
        "processing_and_extraction_time_seconds": round(elapsed_seconds, 6),
        "correct_fields": correct_fields,
        "evaluated_fields": len(field_results),
        "field_accuracy": (
            correct_fields / len(field_results)
            if field_results
            else 0.0
        ),
        "all_expected_fields_correct": extraction_complete,
        "field_results": field_results,
        "missing_fields": (
            extraction.missing_fields if extraction is not None else []
        ),
        "uncertain_fields": (
            extraction.uncertain_fields if extraction is not None else []
        ),
        "warnings": extraction.warnings if extraction is not None else [],
        "processing_errors": processing.errors,
    }


def main() -> None:
    DATASET_DIR.mkdir(parents=True, exist_ok=True)

    processor = DocumentProcessor()
    extractor = InvoiceExtractor()

    results = [
        evaluate_case(case, processor, extractor)
        for case in CASES
    ]

    total_documents = len(results)
    successful_processing = sum(
        1 for result in results if result["processing_success"]
    )
    fully_correct_documents = sum(
        1
        for result in results
        if result["all_expected_fields_correct"]
    )
    total_correct_fields = sum(
        result["correct_fields"] for result in results
    )
    total_evaluated_fields = sum(
        result["evaluated_fields"] for result in results
    )
    durations = [
        result["processing_and_extraction_time_seconds"]
        for result in results
    ]

    summary = {
        "dataset_type": "synthetic controlled benchmark",
        "dataset_size": total_documents,
        "document_processing_success_rate": (
            successful_processing / total_documents
        ),
        "document_processing_failure_rate": (
            (total_documents - successful_processing) / total_documents
        ),
        "fully_correct_document_rate": (
            fully_correct_documents / total_documents
        ),
        "field_level_exact_match_accuracy": (
            total_correct_fields / total_evaluated_fields
            if total_evaluated_fields
            else 0.0
        ),
        "correct_fields": total_correct_fields,
        "evaluated_fields": total_evaluated_fields,
        "mean_processing_and_extraction_time_seconds": statistics.mean(
            durations
        ),
        "median_processing_and_extraction_time_seconds": statistics.median(
            durations
        ),
        "timing_scope": "PDF creation excluded; document processing and invoice extraction included",
        "input_scope": "Three generated digital-text PDFs; OCR, images, spreadsheets, and real-world documents are not evaluated",
        "extractor_type": "rule-based regular-expression extraction",
    }

    report = {
        "summary": summary,
        "documents": results,
    }

    REPORT_JSON.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    lines = [
        "# Synthetic Invoice Extraction Evaluation",
        "",
        "> This is a controlled synthetic benchmark, not a real-world accuracy study. The dataset contains generated digital-text PDFs only. It does not measure OCR, image processing, spreadsheet extraction, or generalization to real invoices.",
        "",
        "## Summary",
        "",
        "| Metric | Measured result |",
        "|---|---:|",
        f"| Documents | {total_documents} |",
        f"| Document processing success rate | {summary['document_processing_success_rate']:.2%} |",
        f"| Document processing failure rate | {summary['document_processing_failure_rate']:.2%} |",
        f"| Fully correct document rate (all 9 expected fields) | {summary['fully_correct_document_rate']:.2%} |",
        f"| Field-level exact-match accuracy | {summary['field_level_exact_match_accuracy']:.2%} ({total_correct_fields}/{total_evaluated_fields}) |",
        f"| Mean processing + extraction time | {summary['mean_processing_and_extraction_time_seconds']:.6f} s |",
        f"| Median processing + extraction time | {summary['median_processing_and_extraction_time_seconds']:.6f} s |",
        "",
        "## Per-document results",
        "",
        "| Document | Processing | Correct fields | Field accuracy | Time (s) |",
        "|---|---|---:|---:|---:|",
    ]

    for result in results:
        lines.append(
            f"| {result['filename']} | "
            f"{'Success' if result['processing_success'] else 'Failed'} | "
            f"{result['correct_fields']}/{result['evaluated_fields']} | "
            f"{result['field_accuracy']:.2%} | "
            f"{result['processing_and_extraction_time_seconds']:.6f} |"
        )

    lines.extend(
        [
            "",
            "## Field-level details",
            "",
        ]
    )

    for result in results:
        lines.extend(
            [
                f"### {result['filename']}",
                "",
                "| Field | Expected | Actual | Correct |",
                "|---|---|---|---|",
            ]
        )
        for field, detail in result["field_results"].items():
            expected = json.dumps(detail["expected"], ensure_ascii=False)
            actual = json.dumps(detail["actual"], ensure_ascii=False)
            lines.append(
                f"| {field} | `{expected}` | `{actual}` | "
                f"{'Yes' if detail['correct'] else 'No'} |"
            )
        if result["missing_fields"]:
            lines.append(
                f"\nMissing fields: {', '.join(result['missing_fields'])}"
            )
        if result["uncertain_fields"]:
            lines.append(
                f"\nUncertain fields: {', '.join(result['uncertain_fields'])}"
            )
        if result["warnings"]:
            lines.append(
                f"\nWarnings: {'; '.join(result['warnings'])}"
            )
        if result["processing_errors"]:
            lines.append(
                f"\nProcessing errors: {'; '.join(result['processing_errors'])}"
            )
        lines.append("")

    lines.extend(
        [
            "## Method and limitations",
            "",
            "- The script generates three invoices as digital-text PDF files using PyMuPDF.",
            "- It sends each generated PDF through the project's `DocumentProcessor` and then the current `InvoiceExtractor`.",
            "- Ground truth is embedded in the benchmark script and compared field by field.",
            "- Monetary values are compared as decimal strings, not floating-point values.",
            "- Timing includes document processing and extraction, but excludes PDF generation.",
            "- The current extractor is rule-based. This benchmark does not evaluate an LLM.",
            "- The sample is intentionally small and synthetic. Do not present these metrics as expected production or real-world performance.",
            "",
            "## Reproduce",
            "",
            "From the project root in PowerShell:",
            "",
            "```powershell",
            "$env:PYTHONPATH = \"$PWD\\backend\"",
            ".\\.venv\\Scripts\\python.exe .\\evaluation\\run_synthetic_evaluation.py",
            "```",
            "",
            "The command regenerates the PDFs in `evaluation/synthetic_dataset/` and overwrites this report and `synthetic_evaluation_report.json`.",
            "",
        ]
    )

    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")

    print("Synthetic evaluation completed.")
    print(f"Documents: {total_documents}")
    print(
        "Processing success rate: "
        f"{summary['document_processing_success_rate']:.2%}"
    )
    print(
        "Field-level exact-match accuracy: "
        f"{summary['field_level_exact_match_accuracy']:.2%} "
        f"({total_correct_fields}/{total_evaluated_fields})"
    )
    print(
        "Fully correct document rate: "
        f"{summary['fully_correct_document_rate']:.2%}"
    )
    print(
        "Mean processing + extraction time: "
        f"{summary['mean_processing_and_extraction_time_seconds']:.6f} s"
    )
    print(f"Markdown report: {REPORT_MD}")
    print(f"JSON report: {REPORT_JSON}")


if __name__ == "__main__":
    main()
