import asyncio
import zipfile

import pytest

from app.core import limits


def test_filename_directories_and_control_chars_are_removed() -> None:
    assert limits.sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert limits.sanitize_filename("C:\\temp\\inv.pdf") == "inv.pdf"
    assert limits.sanitize_filename("in\x00v\x1foice.pdf") == "invoice.pdf"
    assert limits.sanitize_filename(None) == ""


def test_long_filename_keeps_extension() -> None:
    name = limits.sanitize_filename("a" * 400 + ".pdf")

    assert len(name) <= 180
    assert name.endswith(".pdf")


class _FakeUpload:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.position = 0

    async def read(self, size: int = -1) -> bytes:
        chunk = self.data[self.position : self.position + size]
        self.position += len(chunk)
        return chunk


def test_oversized_upload_is_rejected_while_reading(monkeypatch) -> None:
    monkeypatch.setattr(limits, "MAX_FILE_BYTES", 1000)

    with pytest.raises(ValueError, match="exceeds"):
        asyncio.run(limits.read_upload_limited(_FakeUpload(b"x" * 5000), "big.pdf"))


def test_upload_within_limit_is_returned_intact(monkeypatch) -> None:
    monkeypatch.setattr(limits, "MAX_FILE_BYTES", 10_000)

    data = asyncio.run(limits.read_upload_limited(_FakeUpload(b"abc" * 100), "a.pdf"))

    assert data == b"abc" * 100


def test_zip_bomb_is_rejected(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(limits, "MAX_XLSX_UNCOMPRESSED_BYTES", 1000)
    path = tmp_path / "bomb.xlsx"

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/sheet.xml", b"0" * 50_000)

    with pytest.raises(ValueError, match="unsafe size"):
        limits.check_xlsx_zip_safety(path)


def test_normal_and_corrupt_zip_do_not_raise(tmp_path) -> None:
    good = tmp_path / "ok.xlsx"

    with zipfile.ZipFile(good, "w") as archive:
        archive.writestr("a.xml", b"<a/>")

    limits.check_xlsx_zip_safety(good)

    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"not a zip at all")
    limits.check_xlsx_zip_safety(bad)
