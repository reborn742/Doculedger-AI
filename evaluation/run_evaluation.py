"""Labeled-dataset evaluation of the full document pipeline.

Generates a deterministic labeled dataset (seed 42) covering digital PDFs,
scanned PDFs, PNG/JPG/TIFF images (clean and poor quality), XLSX (single and
multi-sheet), CSV and corrupted files, plus a 1000-page PDF performance test.
Runs every file through DocumentService._process_file (processing + extraction
+ validation) and writes evaluation/evaluation_report.{md,json}.

Run from repo root:
    $env:PYTHONPATH = "$PWD\\backend"
    .\\.venv\\Scripts\\python.exe .\\evaluation\\run_evaluation.py
Set GEMINI_API_KEY first to measure the LLM+rules path (mode is recorded).
"""

from __future__ import annotations

import io
import json
import os
import random
import statistics
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import openpyxl
import pymupdf
from PIL import Image, ImageFilter

from app.services.document_service import DocumentService

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "evaluation" / "dataset"
FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name",
          "subtotal", "tax", "total", "currency", "line_items"]

SUPPLIERS = ["ABC Traders", "Northwind Supplies", "Delta Office Mart", "Orion Logistics",
             "Bright Stationers", "Metro Hardware", "Silverline Foods", "Apex Electronics"]
CUSTOMERS = ["XYZ Corporation", "Contoso Ltd", "Example Services", "Globex Limited",
             "Initech Bangladesh", "Umbrella Trading", "Hooli Systems", "Stark Retail"]
ITEMS = ["Paper A4", "Printer Ink", "Notebook", "Pen Set", "Stapler", "USB Cable",
         "Desk Lamp", "Whiteboard", "File Folder", "Keyboard"]
DATE_FORMATS = ["%Y-%m-%d", "%d-%b-%Y", "%B %d, %Y"]
TAX_LABELS = ["VAT", "Tax", "GST"]
TOTAL_LABELS = ["Grand Total", "Total Due", "Total"]
CURRENCIES = ["BDT", "USD", "EUR"]


def make_invoice(rng: random.Random, n: int) -> dict:
    items = []
    for _ in range(rng.randint(1, 3)):
        qty = rng.randint(1, 20)
        price = Decimal(rng.randint(20, 500))
        items.append({"description": rng.choice(ITEMS), "quantity": str(qty),
                      "unit_price": f"{price:.2f}", "amount": f"{price * qty:.2f}"})
    sub = sum(Decimal(i["amount"]) for i in items)
    rate = Decimal(rng.choice([5, 10, 15]))
    tax = (sub * rate / 100).quantize(Decimal("0.01"))
    d = date(2026, 1, 1) + timedelta(days=rng.randint(0, 330))
    return {
        "invoice_number": f"INV-2026-{1000 + n}", "d": d,
        "supplier_name": rng.choice(SUPPLIERS), "customer_name": rng.choice(CUSTOMERS),
        "subtotal": f"{sub:.2f}", "tax": f"{tax:.2f}", "total": f"{sub + tax:.2f}",
        "currency": rng.choice(CURRENCIES), "line_items": items,
        "date_fmt": rng.choice(DATE_FORMATS), "tax_label": rng.choice(TAX_LABELS),
        "total_label": rng.choice(TOTAL_LABELS), "layout": rng.randint(1, 3),
    }


def expected(inv: dict) -> dict:
    return {**{k: inv[k] for k in FIELDS if k != "invoice_date"},
            "invoice_date": inv["d"].isoformat()}


def lines(inv: dict) -> list[str]:
    c, ds = inv["currency"], inv["d"].strftime(inv["date_fmt"])
    sup = {1: f"Supplier: {inv['supplier_name']}", 2: f"From: {inv['supplier_name']}",
           3: inv["supplier_name"]}[inv["layout"]]
    cus = {1: f"Customer: {inv['customer_name']}", 2: f"Bill To: {inv['customer_name']}",
           3: f"Customer: {inv['customer_name']}"}[inv["layout"]]
    no = {1: "Invoice Number", 2: "Invoice No", 3: "Invoice Number"}[inv["layout"]]
    out = ([sup, "INVOICE"] if inv["layout"] == 3 else ["INVOICE", sup])
    out += [f"{no}: {inv['invoice_number']}", f"Invoice Date: {ds}", cus,
            "Description Qty Unit Price Amount"]
    out += [f"{i['description']} {i['quantity']} {i['unit_price']} {i['amount']}"
            for i in inv["line_items"]]
    out += [f"Subtotal: {c} {inv['subtotal']}", f"{inv['tax_label']}: {c} {inv['tax']}",
            f"{inv['total_label']}: {c} {inv['total']}"]
    return out


def pdf_bytes(inv: dict) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in lines(inv):
        page.insert_text((72, y), line, fontsize=12)
        y += 22
    data = doc.tobytes()
    doc.close()
    return data


def render_png(inv: dict, poor: bool, rng: random.Random) -> Image.Image:
    doc = pymupdf.open(stream=pdf_bytes(inv), filetype="pdf")
    pix = doc[0].get_pixmap(dpi=200)
    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
    doc.close()
    if poor:
        w, h = img.size
        img = img.resize((int(w * 0.55), int(h * 0.55))).filter(ImageFilter.GaussianBlur(0.8))
        img = img.rotate(rng.choice([-2, -1, 1, 2]), fillcolor=255)
        px = img.load()
        for _ in range(img.size[0] * img.size[1] // 40):
            px[rng.randrange(img.size[0]), rng.randrange(img.size[1])] = rng.choice([0, 255])
    return img.convert("RGB")


def img_bytes(img: Image.Image, fmt: str) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **({"quality": 85} if fmt == "JPEG" else {}))
    return buf.getvalue()


def scanned_pdf(inv: dict, rng: random.Random) -> bytes:
    png = img_bytes(render_png(inv, False, rng), "PNG")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=png)
    data = doc.tobytes()
    doc.close()
    return data


def sheet_rows(inv: dict) -> list[list]:
    rows = [["Invoice Number", inv["invoice_number"]], ["Invoice Date", inv["d"].isoformat()],
            ["Supplier", inv["supplier_name"]], ["Customer", inv["customer_name"]],
            ["Currency", inv["currency"]], [],
            ["Description", "Quantity", "Unit Price", "Amount"]]
    rows += [[i["description"], int(i["quantity"]), float(i["unit_price"]), float(i["amount"])]
             for i in inv["line_items"]]
    rows += [[], ["Subtotal", float(inv["subtotal"])], [inv["tax_label"], float(inv["tax"])],
             [inv["total_label"], float(inv["total"])]]
    return rows


def xlsx_bytes(inv: dict, multi: bool = False) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    rows = sheet_rows(inv)
    if multi:
        ws.title = "Summary"
        for r in rows[:5] + rows[-3:]:
            ws.append(r)
        ws2 = wb.create_sheet("Items")
        for r in rows[6:6 + 1 + len(inv["line_items"])]:
            ws2.append(r)
    else:
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv_bytes(inv: dict) -> bytes:
    out = []
    for r in sheet_rows(inv):
        out.append(",".join(str(v) for v in r))
    return "\n".join(out).encode()


TABULAR_HEADER = ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Currency",
                  "Description", "Quantity", "Unit Price", "Amount", "Subtotal", "Tax", "Total"]


def tabular_rows(inv: dict) -> list[list]:
    """One row per line item, invoice-level columns repeated (typical ERP export)."""
    return [[inv["invoice_number"], inv["d"].isoformat(), inv["supplier_name"],
             inv["customer_name"], inv["currency"], i["description"], int(i["quantity"]),
             float(i["unit_price"]), float(i["amount"]), float(inv["subtotal"]),
             float(inv["tax"]), float(inv["total"])] for i in inv["line_items"]]


def xlsx_tabular_bytes(inv: dict) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(TABULAR_HEADER)
    for r in tabular_rows(inv):
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv_tabular_bytes(inv: dict) -> bytes:
    rows = [TABULAR_HEADER] + tabular_rows(inv)
    return "\n".join(",".join(str(v) for v in r) for r in rows).encode()


def build_dataset() -> list[dict]:
    rng = random.Random(42)
    DATA.mkdir(parents=True, exist_ok=True)
    plan = [("digital_pdf", ".pdf", 20), ("scanned_pdf", ".pdf", 6), ("png", ".png", 6),
            ("jpg", ".jpg", 6), ("tiff", ".tiff", 4), ("poor_quality_image", ".png", 6),
            ("xlsx_keyvalue", ".xlsx", 8), ("xlsx_multi_sheet", ".xlsx", 4),
            ("xlsx_tabular", ".xlsx", 6), ("csv_keyvalue", ".csv", 4), ("csv_tabular", ".csv", 4)]
    cases, n = [], 0
    for kind, ext, count in plan:
        for k in range(count):
            n += 1
            inv = make_invoice(rng, n)
            if kind == "digital_pdf":
                data = pdf_bytes(inv)
            elif kind == "scanned_pdf":
                data = scanned_pdf(inv, rng)
            elif kind in {"png", "poor_quality_image"}:
                data = img_bytes(render_png(inv, kind == "poor_quality_image", rng), "PNG")
            elif kind == "jpg":
                data = img_bytes(render_png(inv, False, rng), "JPEG")
            elif kind == "tiff":
                data = img_bytes(render_png(inv, False, rng), "TIFF")
            elif kind == "xlsx_keyvalue":
                data = xlsx_bytes(inv)
            elif kind == "xlsx_tabular":
                data = xlsx_tabular_bytes(inv)
            elif kind == "csv_tabular":
                data = csv_tabular_bytes(inv)
            elif kind == "xlsx_multi_sheet":
                data = xlsx_bytes(inv, True)
            else:
                data = csv_bytes(inv)
            name = f"{kind}_{k + 1:02d}{ext}"
            (DATA / name).write_bytes(data)
            cases.append({"file": name, "kind": kind, "expected": expected(inv), "corrupt": False})
    good = pdf_bytes(make_invoice(rng, 999))
    corrupt = {"corrupt_truncated.pdf": good[:150], "corrupt_garbage.png": b"\x89PNG\r\n\x1a\n" + os.urandom(500),
               "corrupt_zip.xlsx": b"PK\x03\x04" + os.urandom(300), "corrupt_binary.csv": os.urandom(400),
               "corrupt_empty_text.pdf": pymupdf.open().tobytes() if False else good[:40]}
    for name, data in corrupt.items():
        (DATA / name).write_bytes(data)
        cases.append({"file": name, "kind": "corrupt", "expected": None, "corrupt": True})
    return cases


def norm(v):
    return None if v is None else str(v).strip()


def compare(field: str, exp, got) -> str:
    """Return 'correct', 'missing' or 'wrong'."""
    if field == "line_items":
        if not got:
            return "missing"
        e = sorted(Decimal(i["amount"]) for i in exp)
        g = sorted(Decimal(str(i.amount if i.amount is not None else i.line_total)) for i in got
                   if (i.amount is not None or i.line_total is not None))
        return "correct" if e == g else "wrong"
    if got in (None, ""):
        return "missing"
    if field in {"subtotal", "tax", "total"}:
        return "correct" if Decimal(str(got)) == Decimal(exp) else "wrong"
    return "correct" if norm(got).casefold() == norm(exp).casefold() else "wrong"


def percentile(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p * (len(s) - 1))))] if s else 0.0


def main() -> None:
    cases = build_dataset()
    service = DocumentService()
    mode = "LLM + rules" if getattr(service.invoice_extractor, "llm_available", False) else "rules only"
    results = []
    for case in cases:
        data = (DATA / case["file"]).read_bytes()
        start = time.perf_counter()
        error, extraction, validation = None, None, None
        try:
            *_, extraction, validation = service._process_file(case["file"], data)
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"[:200]
        elapsed = time.perf_counter() - start
        row = {"file": case["file"], "kind": case["kind"], "seconds": elapsed,
               "processed": error is None, "error": error, "fields": {}, "flagged": None}
        if extraction is not None and case["expected"]:
            inv = extraction.invoice
            for f in FIELDS:
                row["fields"][f] = compare(f, case["expected"][f], getattr(inv, f))
            row["flagged"] = bool(getattr(validation, "requires_review", False))
        results.append(row)
        print(f"{case['file']:34s} {elapsed:6.2f}s {'ok' if row['processed'] else 'FAIL'}")

    # ---- 1000-page PDF performance test
    big = pymupdf.open()
    first = big.new_page()
    y = 72
    big_inv = make_invoice(random.Random(7), 5000)
    for line in lines(big_inv):
        first.insert_text((72, y), line, fontsize=12)
        y += 22
    for i in range(999):
        p = big.new_page()
        p.insert_text((72, 72), f"Filler page {i + 2}. Terms and conditions text for performance testing.", fontsize=11)
    big_data = big.tobytes()
    big.close()
    start = time.perf_counter()
    big_err, big_fields = None, {}
    try:
        *_, ex, _v = service._process_file("big_1000_pages.pdf", big_data)
        for f in FIELDS:
            big_fields[f] = compare(f, expected(big_inv)[f], getattr(ex.invoice, f))
    except Exception as exc:  # noqa: BLE001
        big_err = f"{type(exc).__name__}: {exc}"[:200]
    big_time = time.perf_counter() - start

    # ---- aggregate
    valid = [r for r in results if r["kind"] != "corrupt"]
    corrupt = [r for r in results if r["kind"] == "corrupt"]
    processed = [r for r in valid if r["processed"]]

    def acc(rows):
        flat = [v for r in rows for v in r["fields"].values()]
        return (sum(v == "correct" for v in flat), sum(v == "missing" for v in flat),
                sum(v == "wrong" for v in flat), len(flat))

    c, m, w, t = acc(processed)
    full = sum(all(v == "correct" for v in r["fields"].values()) for r in processed if r["fields"])
    times = [r["seconds"] for r in valid]
    imperfect = [r for r in processed if any(v != "correct" for v in r["fields"].values())]
    perfect = [r for r in processed if r["fields"] and all(v == "correct" for v in r["fields"].values())]
    review_recall = sum(bool(r["flagged"]) for r in imperfect) / len(imperfect) if imperfect else 1.0
    false_alarm = sum(bool(r["flagged"]) for r in perfect) / len(perfect) if perfect else 0.0
    report = {
        "review_flag_recall": review_recall, "review_false_alarm_rate": false_alarm,
        "mode": mode, "documents_valid": len(valid), "documents_corrupt": len(corrupt),
        "processing_success_rate": len(processed) / len(valid),
        "processing_failure_rate": 1 - len(processed) / len(valid),
        "field_accuracy": c / t if t else 0, "field_missing_rate": m / t if t else 0,
        "field_wrong_rate": w / t if t else 0, "fully_correct_doc_rate": full / len(valid),
        "corrupt_files_handled_gracefully": sum(not r["processed"] for r in corrupt),
        "corrupt_files_total": len(corrupt),
        "time_mean_s": statistics.mean(times), "time_median_s": statistics.median(times),
        "time_p95_s": percentile(times, 0.95),
        "big_pdf": {"pages": 1000, "seconds": big_time, "error": big_err, "fields": big_fields},
        "by_kind": {}, "by_field": {}, "results": results,
    }
    for kind in sorted({r["kind"] for r in results if r["kind"] != "corrupt"}):
        rows = [r for r in valid if r["kind"] == kind]
        ok = [r for r in rows if r["processed"]]
        cc, mm, ww, tt = acc(ok)
        report["by_kind"][kind] = {
            "n": len(rows), "success": len(ok) / len(rows), "field_accuracy": cc / tt if tt else 0,
            "mean_s": statistics.mean(r["seconds"] for r in rows),
        }
    for f in FIELDS:
        vals = [r["fields"][f] for r in processed if f in r["fields"]]
        report["by_field"][f] = sum(v == "correct" for v in vals) / len(vals) if vals else 0

    (ROOT / "evaluation" / "evaluation_report.json").write_text(json.dumps(report, indent=2, default=str))
    L = [f"# Evaluation report ({mode})", "",
         f"Dataset: {len(valid)} labeled valid files + {len(corrupt)} corrupted files + one 1000-page PDF. "
         "Generated deterministically (seed 42) by `run_evaluation.py`. Synthetic invoices: results show "
         "pipeline behavior on controlled data, not real-world invoice accuracy.", "",
         "## Overall", "", "| Metric | Value |", "|---|---:|",
         f"| Processing success rate (valid files) | {report['processing_success_rate']:.1%} |",
         f"| Processing failure rate (valid files) | {report['processing_failure_rate']:.1%} |",
         f"| Field-level accuracy | {report['field_accuracy']:.1%} |",
         f"| Fields missing (abstained) | {report['field_missing_rate']:.1%} |",
         f"| Fields wrong | {report['field_wrong_rate']:.1%} |",
         f"| Fully correct documents | {report['fully_correct_doc_rate']:.1%} |",
         f"| Imperfect documents flagged for manual review | {report['review_flag_recall']:.1%} |",
         f"| Fully correct documents wrongly flagged | {report['review_false_alarm_rate']:.1%} |",
         f"| Corrupt files rejected gracefully | {report['corrupt_files_handled_gracefully']}/{report['corrupt_files_total']} |",
         f"| Time per document mean / median / p95 | {report['time_mean_s']:.2f}s / {report['time_median_s']:.2f}s / {report['time_p95_s']:.2f}s |",
         f"| 1000-page PDF processing time | {big_time:.1f}s ({'error: ' + big_err if big_err else 'completed'}) |",
         "", "## By file type", "", "| Type | Files | Success | Field accuracy | Mean time |", "|---|---:|---:|---:|---:|"]
    for k, v in report["by_kind"].items():
        L.append(f"| {k} | {v['n']} | {v['success']:.0%} | {v['field_accuracy']:.1%} | {v['mean_s']:.2f}s |")
    L += ["", "## By field", "", "| Field | Accuracy |", "|---|---:|"]
    L += [f"| {f} | {a:.1%} |" for f, a in report["by_field"].items()]
    L += ["", "## Failed or incorrect documents", ""]
    bad = [r for r in valid if (not r["processed"]) or any(v != "correct" for v in r["fields"].values())]
    for r in bad:
        wrong = [f for f, v in r["fields"].items() if v != "correct"]
        L.append(f"- `{r['file']}`: " + (r["error"] or "incorrect/missing: " + ", ".join(wrong)))
    if not bad:
        L.append("None.")
    L += ["", "## Reproduce", "", "```powershell", '$env:PYTHONPATH = "$PWD\\backend"',
          ".\\.venv\\Scripts\\python.exe .\\evaluation\\run_evaluation.py", "```"]
    (ROOT / "evaluation" / "evaluation_report.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L[:30]))


if __name__ == "__main__":
    main()
