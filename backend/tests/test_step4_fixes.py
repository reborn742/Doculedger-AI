"""Regression tests for bugs found by the labeled-dataset evaluation."""

import io

import openpyxl
import pymupdf
import pytest

from app.services.document_service import DocumentService


@pytest.fixture(scope="module")
def service():
    return DocumentService()


def pdf(lines):
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontsize=12)
        y += 22
    data = doc.tobytes()
    doc.close()
    return data


def run(service, name, data):
    *_, extraction, validation = service._process_file(name, data)
    return extraction.invoice, validation


def test_ragged_key_value_csv_is_processed(service):
    csv = (
        "Invoice Number,INV-1\nInvoice Date,2026-05-13\nSupplier,Apex Electronics\n"
        "Customer,Globex Limited\nCurrency,EUR\n\nDescription,Quantity,Unit Price,Amount\n"
        "Keyboard,5,401.0,2005.0\n\nSubtotal,2005.0\nTax,100.25\nTotal,2105.25"
    )
    invoice, _ = run(service, "a.csv", csv.encode())
    assert invoice.invoice_number == "INV-1"
    assert invoice.supplier_name == "Apex Electronics"
    assert str(invoice.total) in {"2105.25", "2105.250"}


def test_key_value_xlsx_keeps_first_row(service):
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in [["Invoice Number", "INV-77"], ["Supplier", "Acme Co"], ["Customer", "Beta Ltd"],
                ["Subtotal", 100.0], ["Tax", 10.0], ["Total", 110.0]]:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    invoice, _ = run(service, "a.xlsx", buf.getvalue())
    assert invoice.invoice_number == "INV-77"


def test_tabular_xlsx_builds_line_items(service):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Invoice Number", "Supplier", "Customer", "Description", "Quantity", "Unit Price", "Amount", "Total"])
    ws.append(["INV-9", "Acme Co", "Beta Ltd", "Paper A4", 10, 100.0, 1000.0, 1150.0])
    buf = io.BytesIO()
    wb.save(buf)
    invoice, _ = run(service, "a.xlsx", buf.getvalue())
    assert len(invoice.line_items) == 1


@pytest.mark.parametrize(
    "lines,supplier",
    [
        (["Silverline Foods", "INVOICE", "Invoice Number: INV-1", "Customer: XYZ Corporation"], "Silverline Foods"),
        (["INVOICE", "From: Bright Stationers", "Invoice No: INV-2", "Bill To: XYZ Corporation"], "Bright Stationers"),
    ],
)
def test_supplier_not_confused_with_customer(service, lines, supplier):
    invoice, _ = run(service, "a.pdf", pdf(lines + ["Total: USD 10.00"]))
    assert invoice.supplier_name == supplier


def test_missing_supplier_stays_missing_and_is_flagged(service):
    invoice, validation = run(service, "a.pdf", pdf(["Invoice Number: INV-3", "Customer: Foo Ltd", "Total: USD 10.00"]))
    assert invoice.supplier_name in (None, "")
    assert validation.requires_review
