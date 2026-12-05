
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from numbers import Real
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.limits import MAX_SHEETS, check_xlsx_zip_safety


SUPPORTED_SPREADSHEET_EXTENSIONS = {
    ".xlsx",
    ".xls",
    ".csv",
}


@dataclass
class SpreadsheetRow:
    """A spreadsheet record with its original data-row number."""

    row_number: int
    values: dict[str, Any]


@dataclass
class SpreadsheetSheetResult:
    """Extracted records and metadata for one worksheet or CSV table."""

    sheet_name: str
    columns: list[str] = field(default_factory=list)
    rows: list[SpreadsheetRow] = field(default_factory=list)
    blank_rows_skipped: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def row_count(self) -> int:
        return len(self.rows)


@dataclass
class SpreadsheetProcessingResult:
    """Complete result of processing a spreadsheet document."""

    filename: str
    document_type: str
    success: bool
    sheets: list[SpreadsheetSheetResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def sheet_count(self) -> int:
        return len(self.sheets)

    @property
    def total_rows(self) -> int:
        return sum(sheet.row_count for sheet in self.sheets)

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "document_type": self.document_type,
            "success": self.success,
            "sheet_count": self.sheet_count,
            "total_rows": self.total_rows,
            "sheets": [
                {
                    **asdict(sheet),
                    "row_count": sheet.row_count,
                }
                for sheet in self.sheets
            ],
            "errors": self.errors,
        }


class SpreadsheetProcessor:
    """Read CSV and Excel files into structured, JSON-friendly records."""

    def process(
        self,
        file_path: str | Path,
    ) -> SpreadsheetProcessingResult:
        """Process a spreadsheet and return its extracted records."""

        path = Path(file_path)

        result = SpreadsheetProcessingResult(
            filename=path.name,
            document_type=path.suffix.lower().lstrip("."),
            success=False,
        )

        # Validate the path before checking its extension.
        if not path.exists():
            result.errors.append("File does not exist.")
            return result

        if not path.is_file():
            result.errors.append("Provided path is not a file.")
            return result

        extension = path.suffix.lower()

        if extension not in SUPPORTED_SPREADSHEET_EXTENSIONS:
            result.errors.append(
                f"Unsupported spreadsheet format: "
                f"{extension or 'no extension'}"
            )
            return result

        try:
            if path.stat().st_size == 0:
                result.errors.append("File is empty.")
                return result

            if extension == ".csv":
                tables = {"CSV": self._read_csv(path)}
            else:
                if extension == ".xlsx":
                    check_xlsx_zip_safety(path)

                tables = self._read_excel(path)

                if len(tables) > MAX_SHEETS:
                    raise ValueError(
                        f"Workbook has {len(tables)} sheets; the limit is {MAX_SHEETS}."
                    )

            if not tables:
                result.errors.append(
                    "The spreadsheet contains no worksheets."
                )
                return result

            for sheet_name, frame in tables.items():
                try:
                    sheet_result = self._convert_dataframe(
                        sheet_name=str(sheet_name),
                        frame=frame,
                    )
                    result.sheets.append(sheet_result)

                except Exception as exc:
                    result.errors.append(
                        f"Could not process sheet '{sheet_name}': "
                        f"{type(exc).__name__}: {exc}"
                    )

            result.success = (
                len(result.sheets) == len(tables)
                and not result.errors
            )

            if not result.success and not result.errors:
                result.errors.append(
                    "No spreadsheet data could be processed."
                )

        except Exception as exc:
            result.errors.append(
                f"Spreadsheet processing failed: "
                f"{type(exc).__name__}: {exc}"
            )

        return result

    @staticmethod
    def _read_csv(path: Path) -> pd.DataFrame:
        """Read CSV files with support for common Windows encodings."""

        encodings = ("utf-8-sig", "cp1252")
        last_error: UnicodeDecodeError | None = None

        for encoding in encodings:
            try:
                return pd.read_csv(
                    path,
                    dtype=object,
                    keep_default_na=False,
                    skip_blank_lines=False,
                    sep=None,
                    engine="python",
                    encoding=encoding,
                )

            except pd.errors.ParserError:
                return SpreadsheetProcessor._read_ragged_csv(path, encoding)

            except UnicodeDecodeError as exc:
                last_error = exc

        if last_error is not None:
            raise last_error

        raise ValueError("Unable to read the CSV file.")

    @staticmethod
    def _read_ragged_csv(path: Path, encoding: str) -> pd.DataFrame:
        """Read CSV files whose rows have different numbers of fields.

        Every row is kept as data (no header assumed) so nothing is lost.
        """

        import csv

        with open(path, newline="", encoding=encoding) as handle:
            rows = list(csv.reader(handle))

        width = max((len(row) for row in rows), default=0)

        if width == 0:
            raise ValueError("The CSV file contains no data.")

        padded = [row + [""] * (width - len(row)) for row in rows]

        return pd.DataFrame(
            padded,
            columns=[f"column_{index + 1}" for index in range(width)],
            dtype=object,
        )

    @staticmethod
    def _read_excel(path: Path) -> dict[str, pd.DataFrame]:
        """Read every worksheet in an Excel workbook."""

        workbook = pd.read_excel(
            path,
            sheet_name=None,
            dtype=object,
            keep_default_na=False,
        )

        if not isinstance(workbook, dict):
            raise ValueError(
                "The Excel workbook did not return worksheet data."
            )

        return workbook

    @staticmethod
    def _normalise_columns(columns: list[Any]) -> list[str]:
        """Create usable and unique column names."""

        normalised: list[str] = []
        used_names: set[str] = set()

        for index, column in enumerate(columns, start=1):
            name = str(column).strip()

            if not name or name.lower().startswith("unnamed:"):
                name = f"column_{index}"

            original_name = name
            suffix = 2

            while name.casefold() in used_names:
                name = f"{original_name}_{suffix}"
                suffix += 1

            used_names.add(name.casefold())
            normalised.append(name)

        return normalised

    @staticmethod
    def _normalise_value(value: Any) -> Any:
        """Convert pandas and Python values into JSON-friendly values."""

        if value is None:
            return None

        if isinstance(value, pd.Timestamp):
            return value.isoformat()

        if isinstance(value, (datetime, date)):
            return value.isoformat()

        if isinstance(value, (bool, str, int)):
            return value

        if isinstance(value, Real):
            if not math.isfinite(float(value)):
                return str(value)

            return value.item() if hasattr(value, "item") else value

        if hasattr(value, "item"):
            value = value.item()

            if value is None or isinstance(
                value,
                (bool, str, int, float),
            ):
                return value

        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError):
            pass

        return str(value)

    def _convert_dataframe(
        self,
        sheet_name: str,
        frame: pd.DataFrame,
    ) -> SpreadsheetSheetResult:
        """Convert a DataFrame into structured records."""

        columns = self._normalise_columns(
            list(frame.columns)
        )

        sheet_result = SpreadsheetSheetResult(
            sheet_name=sheet_name,
            columns=columns,
        )

        for row_number, values in enumerate(
            frame.itertuples(index=False, name=None),
            start=2,
        ):
            normalised_values = {
                column: self._normalise_value(value)
                for column, value in zip(columns, values)
            }

            is_blank = all(
                value is None
                or (
                    isinstance(value, str)
                    and not value.strip()
                )
                for value in normalised_values.values()
            )

            if is_blank:
                sheet_result.blank_rows_skipped += 1
                continue

            sheet_result.rows.append(
                SpreadsheetRow(
                    row_number=row_number,
                    values=normalised_values,
                )
            )

        return sheet_result
