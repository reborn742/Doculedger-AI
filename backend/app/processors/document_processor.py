
from __future__ import annotations

import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

import pymupdf
import pytesseract
from PIL import Image, ImageOps
from pytesseract import TesseractNotFoundError


SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".tif",
    ".tiff",
}

ExtractionMethod = Literal["digital_text", "ocr"]


@dataclass
class PageResult:
    page_number: int
    text: str
    extraction_method: ExtractionMethod
    success: bool = True
    error: str | None = None


@dataclass
class DocumentProcessingResult:
    filename: str
    document_type: str
    success: bool
    pages: list[PageResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def extracted_text(self) -> str:
        return "\n\n".join(
            page.text
            for page in self.pages
            if page.text.strip()
        )

    def to_dict(self) -> dict:
        return {
            "filename": self.filename,
            "document_type": self.document_type,
            "success": self.success,
            "page_count": self.page_count,
            "extracted_text": self.extracted_text,
            "pages": [
                asdict(page)
                for page in self.pages
            ],
            "errors": self.errors,
        }


class DocumentProcessor:
    """Extract text from digital PDFs and OCR-supported image documents."""

    def __init__(
        self,
        ocr_language: str = "eng",
        dpi: int = 250,
        min_digital_text_chars: int = 20,
    ) -> None:
        if not isinstance(dpi, int) or isinstance(dpi, bool):
            raise TypeError("DPI must be an integer.")

        if not 72 <= dpi <= 600:
            raise ValueError("DPI must be between 72 and 600.")

        if (
            not isinstance(min_digital_text_chars, int)
            or isinstance(min_digital_text_chars, bool)
        ):
            raise TypeError(
                "Minimum digital text character count must be an integer."
            )

        if min_digital_text_chars < 0:
            raise ValueError(
                "Minimum digital text character count cannot be negative."
            )

        if not isinstance(ocr_language, str) or not ocr_language.strip():
            raise ValueError("OCR language must be a non-empty string.")

        self.ocr_language = ocr_language.strip()
        self.dpi = dpi
        self.min_digital_text_chars = min_digital_text_chars

        self._configure_tesseract()

    @staticmethod
    def _configure_tesseract() -> None:
        """Locate the Tesseract executable on the current system."""

        configured_path = os.environ.get("TESSERACT_CMD")

        if configured_path:
            executable = Path(configured_path)

            if not executable.is_file():
                raise TesseractNotFoundError(
                    f"Tesseract executable was not found: {configured_path}"
                )

            pytesseract.pytesseract.tesseract_cmd = str(executable)
            return

        discovered_path = shutil.which("tesseract")

        if discovered_path:
            pytesseract.pytesseract.tesseract_cmd = discovered_path
            return

        windows_path = Path(
            r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        )

        if windows_path.is_file():
            pytesseract.pytesseract.tesseract_cmd = str(windows_path)
            return

        raise TesseractNotFoundError(
            "Tesseract OCR was not found. Install Tesseract or set "
            "the TESSERACT_CMD environment variable."
        )

    def process(
        self,
        file_path: str | Path,
    ) -> DocumentProcessingResult:
        """Process one supported document and return its extracted text."""

        path = Path(file_path)

        result = DocumentProcessingResult(
            filename=path.name,
            document_type=path.suffix.lower().lstrip("."),
            success=False,
        )

        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            result.errors.append(
                f"Unsupported file format: {path.suffix or 'no extension'}"
            )
            return result

        if not path.exists():
            result.errors.append("File does not exist.")
            return result

        if not path.is_file():
            result.errors.append("Provided path is not a file.")
            return result

        try:
            if path.stat().st_size == 0:
                result.errors.append("File is empty.")
                return result

            if path.suffix.lower() == ".pdf":
                self._process_pdf(path, result)
            else:
                self._process_image(path, result)

            result.success = any(
                page.success for page in result.pages
            )

            if not result.success and not result.errors:
                result.errors.append(
                    "No text could be extracted from the document."
                )

        except TesseractNotFoundError:
            raise

        except Exception as exc:
            result.errors.append(
                f"Document processing failed: "
                f"{type(exc).__name__}: {exc}"
            )

        return result

    def _ocr_image(self, image: Image.Image) -> str:
        """Prepare an image and extract text using Tesseract."""

        processed_image = ImageOps.grayscale(image)
        processed_image = ImageOps.autocontrast(processed_image)

        return pytesseract.image_to_string(
            processed_image,
            lang=self.ocr_language,
            config="--psm 6",
        ).strip()

    def _process_pdf(
        self,
        path: Path,
        result: DocumentProcessingResult,
    ) -> None:
        """Extract digital PDF text or use OCR when necessary."""

        with pymupdf.open(path) as pdf:

            if pdf.is_encrypted:
                result.errors.append(
                    "Password-protected PDFs are not supported."
                )
                return

            if len(pdf) == 0:
                result.errors.append("PDF contains no pages.")
                return

            for page_index, page in enumerate(pdf):
                page_number = page_index + 1

                try:
                    extracted_text = page.get_text("text").strip()

                    if (
                        len(extracted_text)
                        >= self.min_digital_text_chars
                    ):
                        result.pages.append(
                            PageResult(
                                page_number=page_number,
                                text=extracted_text,
                                extraction_method="digital_text",
                            )
                        )
                        continue

                    zoom = self.dpi / 72
                    matrix = pymupdf.Matrix(zoom, zoom)

                    pixmap = page.get_pixmap(
                        matrix=matrix,
                        colorspace=pymupdf.csRGB,
                        alpha=False,
                    )

                    image = Image.frombytes(
                        "RGB",
                        (pixmap.width, pixmap.height),
                        pixmap.samples,
                    )

                    recognized_text = self._ocr_image(image)

                    result.pages.append(
                        PageResult(
                            page_number=page_number,
                            text=recognized_text,
                            extraction_method="ocr",
                        )
                    )

                except TesseractNotFoundError:
                    raise

                except Exception as exc:
                    result.pages.append(
                        PageResult(
                            page_number=page_number,
                            text="",
                            extraction_method="ocr",
                            success=False,
                            error=(
                                f"Page {page_number} processing failed: "
                                f"{type(exc).__name__}: {exc}"
                            ),
                        )
                    )

                    result.errors.append(
                        f"Page {page_number}: {type(exc).__name__}: {exc}"
                    )

    def _process_image(
        self,
        path: Path,
        result: DocumentProcessingResult,
    ) -> None:
        """OCR an image or every frame of a multipage TIFF."""

        with Image.open(path) as source_image:

            frame_count = getattr(source_image, "n_frames", 1)

            for frame_index in range(frame_count):
                page_number = frame_index + 1

                try:
                    source_image.seek(frame_index)

                    image = source_image.convert("RGB")
                    recognized_text = self._ocr_image(image)

                    result.pages.append(
                        PageResult(
                            page_number=page_number,
                            text=recognized_text,
                            extraction_method="ocr",
                        )
                    )

                except TesseractNotFoundError:
                    raise

                except Exception as exc:
                    result.pages.append(
                        PageResult(
                            page_number=page_number,
                            text="",
                            extraction_method="ocr",
                            success=False,
                            error=(
                                f"Frame {page_number} processing failed: "
                                f"{type(exc).__name__}: {exc}"
                            ),
                        )
                    )

                    result.errors.append(
                        f"Frame {page_number}: {type(exc).__name__}: {exc}"
                    )
