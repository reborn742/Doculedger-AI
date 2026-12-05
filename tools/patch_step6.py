"""Amounts keep at least 2 decimal places (199.20, not 199.2). Idempotent.
Run from repo root: python tools/patch_step6.py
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
    "backend/app/api/main.py",
    [
        ("from typing import Any\n", "from decimal import Decimal\nfrom typing import Any\n"),
        (
            "        corrected_invoice = InvoiceData.model_validate(\n"
            "            current_invoice\n"
            "        )\n",
            "        corrected_invoice = InvoiceData.model_validate(\n"
            "            current_invoice\n"
            "        )\n\n"
            "        # _min_two_decimals: money values keep at least 2 decimal places.\n"
            "        for amount_field in (\"subtotal\", \"tax\", \"total\"):\n"
            "            amount = getattr(corrected_invoice, amount_field, None)\n\n"
            "            if isinstance(amount, Decimal) and amount.as_tuple().exponent > -2:\n"
            "                setattr(\n"
            "                    corrected_invoice,\n"
            "                    amount_field,\n"
            "                    amount.quantize(Decimal(\"0.01\")),\n"
            "                )\n",
        ),
    ],
    "_min_two_decimals",
)

patch(
    "frontend/src/App.tsx",
    [
        (
            "function formatDocumentId(id: number) {",
            "// _formatAmount: show money with at least 2 decimals (199.20, not 199.2).\n"
            "function formatAmount(value: unknown) {\n"
            "  const text = String(value);\n"
            "  const number = Number(text);\n\n"
            "  if (!Number.isFinite(number)) return text;\n\n"
            "  const decimals = (text.split(\".\")[1] ?? \"\").length;\n\n"
            "  return number.toFixed(Math.max(2, decimals));\n"
            "}\n\n"
            "function formatDocumentId(id: number) {",
        ),
        (
            "      nextDraft[field.key] =\n"
            "        value === null || value === undefined ? \"\" : String(value);\n",
            "      nextDraft[field.key] =\n"
            "        value === null || value === undefined || value === \"\"\n"
            "          ? \"\"\n"
            "          : field.type === \"number\"\n"
            "            ? formatAmount(value)\n"
            "            : String(value);\n",
        ),
    ],
    "_formatAmount",
)
