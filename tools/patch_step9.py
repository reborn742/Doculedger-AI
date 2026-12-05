"""Default OCR language: English only (fewer garbage characters, faster OCR).
Other languages stay supported through DOCULEDGER_OCR_LANGUAGES, e.g. "eng+ben".
Idempotent. Run from repo root: python tools/patch_step9.py
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def patch(rel, edits, marker, required=True):
    path = ROOT / rel
    if not path.exists():
        if required:
            sys.exit(rel + ": file not found")
        print(rel + ": not found, skipped")
        return
    raw = path.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    if marker in text:
        print(rel + ": already patched")
        return
    for old, new in edits:
        if text.count(old) != 1:
            if not required:
                print(rel + ": anchor not found, skipped (not essential)")
                return
            sys.exit(rel + ": anchor not found exactly once:\n" + old[:90] + "\nSend me this file.")
        text = text.replace(old, new)
    if crlf:
        text = text.replace("\n", "\r\n")
    path.write_bytes(text.encode("utf-8"))
    print(rel + ": patched")


patch(
    "backend/app/processors/document_processor.py",
    [
        (
            'DEFAULT_OCR_LANGUAGE = "+".join(SUPPORTED_OCR_LANGUAGES)\n',
            "# English only by default: every extra language lets Tesseract misread logos and\n"
            "# icons as foreign characters and makes OCR slower. For other languages set\n"
            '# DOCULEDGER_OCR_LANGUAGES, for example "eng+ben" (combine with +).\n'
            'DEFAULT_OCR_LANGUAGE = "eng"\n',
        )
    ],
    'DEFAULT_OCR_LANGUAGE = "eng"',
)

patch(
    "README.md",
    [
        (
            "| `STRICT_FILE_SIGNATURES` | true | File content must match its extension |\n",
            "| `STRICT_FILE_SIGNATURES` | true | File content must match its extension |\n"
            "| `DOCULEDGER_OCR_LANGUAGES` | `eng` | OCR languages joined with `+`, e.g. `eng+ben`. "
            "Supported: eng, spa, fra, por, deu, ita, nld, ara, ben, chi_sim (matching Tesseract language packs must be installed) |\n",
        )
    ],
    "DOCULEDGER_OCR_LANGUAGES",
    required=False,
)

patch(
    "backend/tests/test_multilingual_invoice_extractor.py",
    [
        (
            '    assert len(DEFAULT_OCR_LANGUAGE.split("+")) == 10\n',
            "    # English only by default; the other nine languages are opt-in through\n"
            "    # DOCULEDGER_OCR_LANGUAGES.\n"
            '    assert DEFAULT_OCR_LANGUAGE == "eng"\n'
            '    assert set(DEFAULT_OCR_LANGUAGE.split("+")) <= set(SUPPORTED_OCR_LANGUAGES)\n',
        )
    ],
    'assert DEFAULT_OCR_LANGUAGE == "eng"',
)
