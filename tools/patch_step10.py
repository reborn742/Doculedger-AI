"""Remove stray foreign-script characters from extracted text, and add an
optional switch to ignore a PDF's embedded text layer and run OCR instead.

 - Characters from scripts that were not requested (Bengali, Arabic, Chinese)
   are removed when they are a small minority (<5%) of a page's letters.
   Pages that are mostly foreign script are left untouched.
 - DOCULEDGER_FORCE_OCR=true  ->  always OCR PDF pages, never trust the text layer.

Idempotent. Run from repo root: python tools/patch_step10.py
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


HELPER = '''# Scripts that need their own OCR language pack (used to spot stray characters).
_SCRIPT_RANGES = {
    "ben": ("\\u0980", "\\u09ff"),
    "ara": ("\\u0600", "\\u06ff"),
    "chi_sim": ("\\u4e00", "\\u9fff"),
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
    cleaned = re.sub(r"[ \\t]{2,}", " ", cleaned)

    return "\\n".join(line.rstrip() for line in cleaned.split("\\n"))


ExtractionMethod = Literal["digital_text", "ocr"]'''

patch(
    "backend/app/processors/document_processor.py",
    [
        ("import os\nimport shutil\n", "import os\nimport re\nimport shutil\n"),
        ('ExtractionMethod = Literal["digital_text", "ocr"]', HELPER),
        (
            "        return pytesseract.image_to_string(\n"
            "            processed_image,\n"
            "            lang=self.ocr_language,\n"
            '            config="--psm 6",\n'
            "        ).strip()\n",
            "        recognized = pytesseract.image_to_string(\n"
            "            processed_image,\n"
            "            lang=self.ocr_language,\n"
            '            config="--psm 6",\n'
            "        ).strip()\n\n"
            "        return strip_stray_scripts(recognized, self.ocr_language.split(\"+\"))\n",
        ),
        (
            "                    if (\n"
            "                        len(extracted_text)\n"
            "                        >= self.min_digital_text_chars\n"
            "                    ):\n"
            "                        result.pages.append(\n"
            "                            PageResult(\n"
            "                                page_number=page_number,\n"
            "                                text=extracted_text,\n",
            "                    force_ocr = os.environ.get(\n"
            '                        "DOCULEDGER_FORCE_OCR", "false"\n'
            '                    ).lower() in {"1", "true", "yes"}\n\n'
            "                    if (\n"
            "                        len(extracted_text)\n"
            "                        >= self.min_digital_text_chars\n"
            "                        and not force_ocr\n"
            "                    ):\n"
            "                        extracted_text = strip_stray_scripts(\n"
            "                            extracted_text,\n"
            '                            self.ocr_language.split("+"),\n'
            "                        )\n\n"
            "                        result.pages.append(\n"
            "                            PageResult(\n"
            "                                page_number=page_number,\n"
            "                                text=extracted_text,\n",
        ),
    ],
    "def strip_stray_scripts",
)
