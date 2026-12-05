"""Resource limits and input hygiene (denial-of-service and abuse protection).

All limits can be changed with environment variables:
    MAX_FILE_MB              largest single upload, default 100
    MAX_FILES_PER_REQUEST    files per upload request, default 50
    MAX_PDF_PAGES            pages per PDF, default 2000
    MAX_TIFF_FRAMES          frames per TIFF, default 200
    MAX_IMAGE_PIXELS         pixels per image (decompression-bomb guard), default 100000000
    MAX_SHEETS               worksheets per workbook, default 50
    MAX_XLSX_UNCOMPRESSED_MB total unpacked size of an .xlsx, default 500
    MAX_SEARCH_QUERY_CHARS   length of a search query, default 200
"""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path
from typing import Any


def _int_env(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default

    return value if value > 0 else default


MAX_FILE_MB = _int_env("MAX_FILE_MB", 100)
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
MAX_FILES_PER_REQUEST = _int_env("MAX_FILES_PER_REQUEST", 50)
MAX_PDF_PAGES = _int_env("MAX_PDF_PAGES", 2000)
MAX_TIFF_FRAMES = _int_env("MAX_TIFF_FRAMES", 200)
MAX_IMAGE_PIXELS = _int_env("MAX_IMAGE_PIXELS", 100_000_000)
MAX_SHEETS = _int_env("MAX_SHEETS", 50)
MAX_XLSX_UNCOMPRESSED_BYTES = _int_env("MAX_XLSX_UNCOMPRESSED_MB", 500) * 1024 * 1024
MAX_XLSX_ENTRIES = 10_000
MAX_XLSX_RATIO = 200
MAX_SEARCH_QUERY_CHARS = _int_env("MAX_SEARCH_QUERY_CHARS", 200)

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def sanitize_filename(name: str | None) -> str:
    """Keep only a safe display name: no directories, control chars, huge length."""

    base = (name or "").replace("\\", "/").split("/")[-1]
    base = _CONTROL_CHARS.sub("", base).strip().rstrip(" .")

    if len(base) > 180:
        stem, dot, extension = base.rpartition(".")

        if dot and len(extension) <= 8:
            base = stem[: 180 - len(extension) - 1] + "." + extension
        else:
            base = base[:180]

    return base


async def read_upload_limited(uploaded_file: Any, filename: str) -> bytes:
    """Read an upload in chunks and stop as soon as it exceeds the size limit."""

    chunks: list[bytes] = []
    total = 0

    while True:
        chunk = await uploaded_file.read(1024 * 1024)

        if not chunk:
            break

        total += len(chunk)

        if total > MAX_FILE_BYTES:
            raise ValueError(
                f"{filename}: file exceeds the {MAX_FILE_MB} MB limit."
            )

        chunks.append(chunk)

    return b"".join(chunks)


def check_xlsx_zip_safety(path: Path) -> None:
    """Reject zip bombs before a workbook is parsed (.xlsx is a zip archive)."""

    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        return  # the spreadsheet reader reports corrupt files itself

    with archive:
        entries = archive.infolist()

        if len(entries) > MAX_XLSX_ENTRIES:
            raise ValueError("Workbook contains too many internal files.")

        total = sum(entry.file_size for entry in entries)

        if total > MAX_XLSX_UNCOMPRESSED_BYTES:
            raise ValueError("Workbook expands to an unsafe size.")

        for entry in entries:
            if (
                entry.file_size > 10 * 1024 * 1024
                and entry.compress_size > 0
                and entry.file_size / entry.compress_size > MAX_XLSX_RATIO
            ):
                raise ValueError("Workbook has a suspicious compression ratio.")
