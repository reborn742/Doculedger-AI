
from __future__ import annotations

import os
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
import pymupdf
import pytesseract
from PIL import Image

from app.core.limits import MAX_IMAGE_PIXELS, MAX_PDF_PAGES, MAX_TIFF_FRAMES

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
from pytesseract import TesseractNotFoundError


SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".tif",
    ".tiff",
}

SUPPORTED_OCR_LANGUAGES = (
    "eng",
    "spa",
    "fra",
    "por",
    "deu",
    "ita",
    "nld",
    "ara",
    "ben",
    "chi_sim",
)

# English only by default: every extra language lets Tesseract misread logos and
# icons as foreign characters and makes OCR slower. For other languages set
# DOCULEDGER_OCR_LANGUAGES, for example "eng+ben" (combine with +).
DEFAULT_OCR_LANGUAGE = "eng"

# Scripts that need their own OCR language pack (used to spot stray characters).
_SCRIPT_RANGES = {
    "ben": ("\u0980", "\u09ff"),
    "ara": ("\u0600", "\u06ff"),
    "chi_sim": ("\u4e00", "\u9fff"),
}


def strip_stray_scripts(text: str, languages: list[str]) -> str:
    """Remove stray characters from scripts that were not requested.

    Logos, icons and bad hidden OCR layers often produce a few Bengali, Arabic
    or Chinese characters inside English text. They are removed only when they
    are a small minority (under 5%) of the letters, so genuinely foreign pages
    are left unchanged.
    """

    letters = [char for char in text if char.isalpha()]

    if not letters:
        return text

    unwanted = [
        (low, high)
        for language, (low, high) in _SCRIPT_RANGES.items()
        if language not in languages
    ]

    def is_stray(char: str) -> bool:
        return any(low <= char <= high for low, high in unwanted)

    stray_count = sum(1 for char in letters if is_stray(char))

    if stray_count == 0 or stray_count / len(letters) >= 0.05:
        return text

    cleaned = "".join(char for char in text if not is_stray(char))
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)

    return "\n".join(line.rstrip() for line in cleaned.split("\n"))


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
        ocr_language: str | None = None,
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

        if ocr_language is None:
            ocr_language = os.environ.get(
                "DOCULEDGER_OCR_LANGUAGES",
                DEFAULT_OCR_LANGUAGE,
            )

        if not isinstance(ocr_language, str) or not ocr_language.strip():
            raise ValueError("OCR language must be a non-empty string.")

        selected_languages = [
            language.strip()
            for language in ocr_language.split("+")
        ]

        if (
            not selected_languages
            or any(not language for language in selected_languages)
        ):
            raise ValueError("OCR language configuration is invalid.")

        unsupported = (
            set(selected_languages) - set(SUPPORTED_OCR_LANGUAGES)
        )

        if unsupported:
            raise ValueError(
                "Unsupported OCR language(s): "
                + ", ".join(sorted(unsupported))
            )

        if len(selected_languages) != len(set(selected_languages)):
            raise ValueError("Duplicate OCR languages are not allowed.")

        self.ocr_language = "+".join(selected_languages)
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

    @staticmethod
    def _preprocess_ocr_image(image: Image.Image) -> Image.Image:
        """Apply grayscale and CLAHE contrast enhancement before OCR."""

        rgb_image = image.convert("RGB")
        image_array = np.asarray(rgb_image)

        grayscale = cv2.cvtColor(
            image_array,
            cv2.COLOR_RGB2GRAY,
        )

        clahe = cv2.createCLAHE(
            clipLimit=2.0,
            tileGridSize=(8, 8),
        )

        enhanced = clahe.apply(grayscale)

        return Image.fromarray(enhanced)

    def _ocr_image(self, image: Image.Image) -> str:
        """Preprocess an image and extract text using configured languages."""

        processed_image = self._preprocess_ocr_image(image)

        recognized = pytesseract.image_to_string(
            processed_image,
            lang=self.ocr_language,
            config="--psm 6",
        ).strip()

        return strip_stray_scripts(recognized, self.ocr_language.split("+"))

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

            if len(pdf) > MAX_PDF_PAGES:
                result.errors.append(
                    f"PDF has {len(pdf)} pages; the limit is {MAX_PDF_PAGES}."
                )
                return

            for page_index, page in enumerate(pdf):
                page_number = page_index + 1

                try:
                    extracted_text = page.get_text("text").strip()

                    force_ocr = os.environ.get(
                        "DOCULEDGER_FORCE_OCR", "false"
                    ).lower() in {"1", "true", "yes"}

                    if (
                        len(extracted_text)
                        >= self.min_digital_text_chars
                        and not force_ocr
                    ):
                        extracted_text = strip_stray_scripts(
                            extracted_text,
                            self.ocr_language.split("+"),
                        )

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

            if frame_count > MAX_TIFF_FRAMES:
                result.errors.append(
                    f"Image has {frame_count} frames; the limit is {MAX_TIFF_FRAMES}."
                )
                return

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
