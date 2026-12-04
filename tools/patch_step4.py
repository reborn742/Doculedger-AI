"""Step 4 patches (idempotent). Run from repo root: python tools/patch_step4.py

1. spreadsheet_processor.py : CSV files with uneven row widths no longer fail.
2. document_service.py      : key/value and headerless spreadsheets keep their first row.
3. invoice_extractor.py     : 'From:' supplier label; labelled lines such as
                              'Customer: X' are never mistaken for the supplier;
                              plain company-name header line fallback.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def patch(rel, edits, marker):
    path = ROOT / rel
    raw = path.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    if marker in text:
        print(rel + ": already patched")
        return
    for old, new in edits:
        if text.count(old) != 1:
            sys.exit(rel + ": anchor not found exactly once:\n" + old[:90] + "\nSend me this file.")
        text = text.replace(old, new)
    if crlf:
        text = text.replace("\n", "\r\n")
    path.write_bytes(text.encode("utf-8"))
    print(rel + ": patched")


# ------------------------------------------------------------------ 1. CSV
CSV_OLD_1 = '''            except UnicodeDecodeError as exc:
                last_error = exc

        if last_error is not None:
'''
CSV_NEW_1 = '''            except pd.errors.ParserError:
                return SpreadsheetProcessor._read_ragged_csv(path, encoding)

            except UnicodeDecodeError as exc:
                last_error = exc

        if last_error is not None:
'''
CSV_OLD_2 = '''    @staticmethod
    def _read_excel(path: Path)'''
CSV_NEW_2 = '''    @staticmethod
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
    def _read_excel(path: Path)'''
patch(
    "backend/app/processors/spreadsheet_processor.py",
    [(CSV_OLD_1, CSV_NEW_1), (CSV_OLD_2, CSV_NEW_2)],
    "_read_ragged_csv",
)

# ------------------------------------------------- 2. key/value sheets
KV_OLD_1 = '''    @classmethod
    def _spreadsheet_to_extraction_text('''
KV_NEW_1 = '''    @staticmethod
    def _normalize_label(value: Any) -> str:
        return " ".join(str(value).strip().lower().split())

    @classmethod
    def _is_key_value_header(
        cls,
        columns: list[str],
        aliases: dict[str, str],
    ) -> bool:
        """True when the 'header' row is really the first label/value pair."""

        if len(columns) < 2:
            return False

        first = cls._normalize_label(columns[0])
        second = str(columns[1]).strip()

        return (
            first in aliases
            and cls._normalize_label(second) not in aliases
            and any(char.isdigit() for char in second)
        )

    @classmethod
    def _grid_to_lines(
        cls,
        sheet: Any,
        columns: list[str],
        aliases: dict[str, str],
        include_header_pair: bool,
    ) -> list[str]:
        """Turn label/value grids into invoice-like text lines."""

        lines: list[str] = []

        if include_header_pair:
            key = aliases.get(cls._normalize_label(columns[0]), str(columns[0]))
            lines.append(f"{key}: {columns[1]}")

        for row in getattr(sheet, "rows", []):
            values = cls._get_row_values(row, columns)
            cells = [
                str(values.get(column, "")).strip()
                for column in columns
            ]
            cells = [cell for cell in cells if cell]

            if len(cells) == 2:
                key = aliases.get(cls._normalize_label(cells[0]), cells[0])
                lines.append(f"{key}: {cells[1]}")
            elif len(cells) >= 3:
                lines.append(" ".join(cells))

        return lines

    @classmethod
    def _spreadsheet_to_extraction_text('''
KV_OLD_2 = '''            for row in getattr(sheet, "rows", []):
                values = cls._get_row_values(
                    row,
                    columns,
                )

                for column in columns:
'''
KV_NEW_2 = '''            generic_grid = bool(columns) and all(
                str(column).startswith("column_")
                and str(column)[7:].isdigit()
                for column in columns
            )
            key_value = cls._is_key_value_header(columns, label_aliases)

            if generic_grid or key_value:
                output.extend(
                    cls._grid_to_lines(
                        sheet,
                        columns,
                        label_aliases,
                        include_header_pair=key_value,
                    )
                )
                continue

            for row in getattr(sheet, "rows", []):
                values = cls._get_row_values(
                    row,
                    columns,
                )

                for column in columns:
'''
patch(
    "backend/app/services/document_service.py",
    [(KV_OLD_1, KV_NEW_1), (KV_OLD_2, KV_NEW_2)],
    "_grid_to_lines",
)

# --------------------------------------------------------- 3. supplier
S_OLD_1 = '''            r"^\\s*(?:vendedor|vendeur)\\s*[:：-]\\s*(.+?)\\s*$",
'''
S_NEW_1 = '''            r"^\\s*from\\s*[:：]\\s*(?!\\d)(.+?)\\s*$",
            r"^\\s*(?:vendedor|vendeur)\\s*[:：-]\\s*(.+?)\\s*$",
'''
S_OLD_2 = '''            if cls.SUPPLIER_SUFFIX_PATTERN.search(candidate):
                if re.search(r"\\d{4,}", candidate):
'''
S_NEW_2 = '''            # Lines such as 'Customer: X' or 'Bill To: X' belong to other fields.
            if re.match(r"^[A-Za-z][A-Za-z .#/]{0,30}\\s*[:：]\\s*\\S", candidate):
                continue

            if cls.SUPPLIER_SUFFIX_PATTERN.search(candidate):
                if re.search(r"\\d{4,}", candidate):
'''
S_OLD_3 = '''                return candidate, line

        return None

    @staticmethod
    def _extract_tax_id('''
S_NEW_3 = '''                return candidate, line

        # Fallback: a short plain company name printed as the first header line.
        not_a_name = re.compile(
            r"\\b(?:receipt|bill|statement|page|quotation|quote|order|"
            r"delivery|credit|debit|copy|duplicate)\\b",
            re.IGNORECASE,
        )

        for line in lines[:2]:
            candidate = line.strip(" \\t,;:-")
            words = candidate.split()

            if (
                3 < len(candidate) <= 60
                and 1 <= len(words) <= 5
                and not re.search(r"\\d", candidate)
                and ":" not in candidate
                and not excluded.search(candidate)
                and not not_a_name.search(candidate)
            ):
                return candidate, line

        return None

    @staticmethod
    def _extract_tax_id('''
patch(
    "backend/app/extraction/invoice_extractor.py",
    [(S_OLD_1, S_NEW_1), (S_OLD_2, S_NEW_2), (S_OLD_3, S_NEW_3)],
    "plain company name printed as the first header line",
)

# ----------------------------------- 4. line items from tabular sheets
T_OLD = '''                    output.append(
                        f"{label}: {value}"
                    )

        return "\\n".join(output)'''
T_NEW = '''                    output.append(
                        f"{label}: {value}"
                    )

                # _tabular_line_item: one text line per item row so the
                # extractor can build line items from spreadsheet exports.
                row_text = {
                    cls._normalize_label(column): str(values.get(column, "")).strip()
                    for column in columns
                }
                description = next(
                    (
                        row_text[key]
                        for key in ("description", "item", "item description", "product", "product description")
                        if row_text.get(key)
                    ),
                    "",
                )
                amount = next(
                    (
                        row_text[key]
                        for key in ("amount", "line total", "line amount", "total price")
                        if row_text.get(key)
                    ),
                    "",
                )

                if description and amount:
                    if not any(
                        line == "Description Qty Unit Price Amount" for line in output
                    ):
                        output.append("Description Qty Unit Price Amount")

                    parts = [description]
                    for key in ("quantity", "qty"):
                        if row_text.get(key):
                            parts.append(row_text[key])
                            break
                    for key in ("unit price", "price", "rate"):
                        if row_text.get(key):
                            parts.append(row_text[key])
                            break
                    parts.append(amount)
                    output.append(" ".join(parts))

        return "\\n".join(output)'''
patch(
    "backend/app/services/document_service.py",
    [(T_OLD, T_NEW)],
    "_tabular_line_item",
)
