"""Explain duplicate-invoice review status in the save message. Idempotent.
Run from repo root: python tools/patch_step8.py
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


patch(
    "frontend/src/App.tsx",
    [
        (
            "        validation?: { requires_review?: boolean; issues?: { message: string }[] };\n",
            "        duplicate_invoice_detected?: boolean;\n"
            "        validation?: { requires_review?: boolean; issues?: { message: string }[] };\n",
        ),
        (
            '        : "Saved. All validation checks passed.";\n',
            "        : saved.duplicate_invoice_detected\n"
            '          ? "Saved. Validation checks passed, but another document has the same supplier and " +\n'
            '            "invoice number (duplicate), so this one stays in review. Delete the duplicate " +\n'
            '            "document, or change the invoice number if they are different invoices."\n'
            '          : "Saved. All validation checks passed.";\n',
        ),
    ],
    "duplicate_invoice_detected",
)
