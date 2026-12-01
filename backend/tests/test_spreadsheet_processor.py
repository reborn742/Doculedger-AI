
from datetime import datetime

import pandas as pd
import pytest

from app.processors.spreadsheet_processor import SpreadsheetProcessor


@pytest.fixture
def processor():
    return SpreadsheetProcessor()


def test_csv_processing(tmp_path, processor):
    csv_path = tmp_path / "invoices.csv"

    csv_path.write_text(
        "invoice_number,supplier,total\n"
        "INV-001,ABC Traders,1500.50\n"
        "INV-002,XYZ Supplies,2750.00\n",
        encoding="utf-8",
    )

    result = processor.process(csv_path)

    assert result.success is True
    assert result.sheet_count == 1
    assert result.total_rows == 2

    sheet = result.sheets[0]

    assert sheet.sheet_name == "CSV"
    assert sheet.columns == [
        "invoice_number",
        "supplier",
        "total",
    ]
    assert sheet.rows[0].values["invoice_number"] == "INV-001"
    assert sheet.rows[0].values["supplier"] == "ABC Traders"
    assert sheet.rows[0].values["total"] == "1500.50"


def test_csv_delimiter_detection(tmp_path, processor):
    csv_path = tmp_path / "semicolon.csv"

    csv_path.write_text(
        "invoice_number;supplier;total\n"
        "INV-003;ABC Traders;1200\n",
        encoding="utf-8",
    )

    result = processor.process(csv_path)

    assert result.success is True
    assert result.sheets[0].columns == [
        "invoice_number",
        "supplier",
        "total",
    ]
    assert result.sheets[0].rows[0].values["total"] == "1200"


def test_csv_utf8_bom(tmp_path, processor):
    csv_path = tmp_path / "unicode.csv"

    csv_path.write_text(
        "invoice_number,supplier\n"
        "INV-004,বাংলা প্রতিষ্ঠান\n",
        encoding="utf-8-sig",
    )

    result = processor.process(csv_path)

    assert result.success is True
    assert (
        result.sheets[0].rows[0].values["supplier"]
        == "বাংলা প্রতিষ্ঠান"
    )


def test_xlsx_multiple_worksheets(tmp_path, processor):
    xlsx_path = tmp_path / "invoices.xlsx"

    invoices = pd.DataFrame(
        {
            "invoice_number": ["INV-101", "INV-102"],
            "supplier": ["ABC Traders", "XYZ Supplies"],
            "total": [1500.50, 2750.00],
        }
    )

    summary = pd.DataFrame(
        {
            "category": ["Office", "Equipment"],
            "amount": [500, 1000],
        }
    )

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        invoices.to_excel(
            writer,
            sheet_name="Invoices",
            index=False,
        )
        summary.to_excel(
            writer,
            sheet_name="Summary",
            index=False,
        )

    result = processor.process(xlsx_path)

    assert result.success is True
    assert result.sheet_count == 2
    assert result.total_rows == 4

    sheet_names = [
        sheet.sheet_name
        for sheet in result.sheets
    ]

    assert sheet_names == ["Invoices", "Summary"]

    assert (
        result.sheets[0].rows[0].values["invoice_number"]
        == "INV-101"
    )


def test_blank_rows_are_skipped_and_source_positions_preserved(
    tmp_path,
    processor,
):
    csv_path = tmp_path / "blank_rows.csv"

    csv_path.write_text(
        "invoice_number,total\n"
        "INV-201,1000\n"
        ",\n"
        "INV-202,2000\n",
        encoding="utf-8",
    )

    result = processor.process(csv_path)

    assert result.success is True

    sheet = result.sheets[0]

    assert sheet.row_count == 2
    assert sheet.blank_rows_skipped == 1

    assert sheet.rows[0].row_number == 2
    assert sheet.rows[1].row_number == 4


def test_blank_and_duplicate_column_names(tmp_path, processor):
    csv_path = tmp_path / "headers.csv"

    csv_path.write_text(
        "invoice_number,invoice_number,,total\n"
        "INV-301,INV-301-A,extra,1000\n",
        encoding="utf-8",
    )

    result = processor.process(csv_path)

    assert result.success is True

    columns = result.sheets[0].columns

    assert len(columns) == 4
    assert len(set(name.casefold() for name in columns)) == 4

    assert columns[0] == "invoice_number"
    assert columns[1] == "invoice_number.1"
    assert columns[2] == "column_3"
    assert columns[3] == "total"


def test_date_values_are_json_friendly(tmp_path, processor):
    xlsx_path = tmp_path / "dates.xlsx"

    frame = pd.DataFrame(
        {
            "invoice_number": ["INV-401"],
            "invoice_date": [datetime(2026, 12, 1)],
        }
    )

    frame.to_excel(xlsx_path, index=False)

    result = processor.process(xlsx_path)

    assert result.success is True

    invoice_date = (
        result.sheets[0].rows[0].values["invoice_date"]
    )

    assert invoice_date == "2026-12-01T00:00:00"


def test_xls_extension_uses_excel_reader(
    tmp_path,
    processor,
    monkeypatch,
):
    xls_path = tmp_path / "legacy.xls"
    xls_path.write_bytes(b"test workbook placeholder")

    expected_frame = pd.DataFrame(
        {
            "invoice_number": ["INV-501"],
            "total": [500],
        }
    )

    def fake_read_excel(*args, **kwargs):
        assert kwargs["sheet_name"] is None
        return {"Invoices": expected_frame}

    monkeypatch.setattr(
        "app.processors.spreadsheet_processor.pd.read_excel",
        fake_read_excel,
    )

    result = processor.process(xls_path)

    assert result.success is True
    assert result.sheets[0].sheet_name == "Invoices"
    assert (
        result.sheets[0].rows[0].values["invoice_number"]
        == "INV-501"
    )


def test_unsupported_file_format(tmp_path, processor):
    file_path = tmp_path / "invoice.txt"
    file_path.write_text("Not a spreadsheet.")

    result = processor.process(file_path)

    assert result.success is False
    assert result.errors


def test_empty_file(tmp_path, processor):
    file_path = tmp_path / "empty.xlsx"
    file_path.write_bytes(b"")

    result = processor.process(file_path)

    assert result.success is False
    assert "empty" in result.errors[0].lower()


def test_missing_file(tmp_path, processor):
    file_path = tmp_path / "missing.csv"

    result = processor.process(file_path)

    assert result.success is False
    assert "does not exist" in result.errors[0].lower()


def test_corrupted_xlsx(tmp_path, processor):
    file_path = tmp_path / "corrupted.xlsx"
    file_path.write_bytes(b"This is not a valid Excel workbook.")

    result = processor.process(file_path)

    assert result.success is False
    assert result.errors


def test_directory_is_not_accepted(tmp_path, processor):
    result = processor.process(tmp_path)

    assert result.success is False
    assert "not a file" in result.errors[0].lower()


def test_result_to_dict(tmp_path, processor):
    csv_path = tmp_path / "serialisation.csv"

    csv_path.write_text(
        "invoice_number,total\n"
        "INV-601,900\n",
        encoding="utf-8",
    )

    result = processor.process(csv_path)
    output = result.to_dict()

    assert output["success"] is True
    assert output["filename"] == "serialisation.csv"
    assert output["sheet_count"] == 1
    assert output["total_rows"] == 1

    assert output["sheets"][0]["rows"][0]["row_number"] == 2
    assert (
        output["sheets"][0]["rows"][0]["values"]["invoice_number"]
        == "INV-601"
    )
