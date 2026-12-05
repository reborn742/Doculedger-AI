"""Apply the security hardening to the files in your repo.

Run from the repository root:   python tools/apply_security_patch.py

Safe by design: every edit must match your file's current text exactly. If any
anchor is not found, NOTHING is written and the script says which one failed.
Originals are copied to .security_backup/ first. Running it twice is harmless.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path.cwd()
BACKUP = ROOT / ".security_backup"

EDITS: dict[str, list[tuple[str, str]]] = {
    "backend/app/api/main.py": [
        (
            "from app.core.security import install_security, validate_file_signature\n",
            "from app.core.limits import (\n"
            "    MAX_FILES_PER_REQUEST,\n"
            "    MAX_SEARCH_QUERY_CHARS,\n"
            "    read_upload_limited,\n"
            "    sanitize_filename,\n"
            ")\n"
            "from app.core.security import install_security, validate_file_signature\n",
        ),
        (
            "    results = []\n\n    for uploaded_file in files:\n"
            '        filename = uploaded_file.filename or ""\n',
            "    if len(files) > MAX_FILES_PER_REQUEST:\n"
            "        raise HTTPException(\n"
            "            status_code=400,\n"
            '            detail=f"At most {MAX_FILES_PER_REQUEST} files per request.",\n'
            "        )\n\n"
            "    results = []\n\n    for uploaded_file in files:\n"
            "        filename = sanitize_filename(uploaded_file.filename)\n",
        ),
        (
            "            file_bytes = await uploaded_file.read()\n",
            "            file_bytes = await read_upload_limited(uploaded_file, filename)\n",
        ),
        (
            "    if offset < 0:\n        raise HTTPException(\n            status_code=400,\n"
            '            detail="Offset cannot be negative.",\n        )\n',
            "    if offset < 0:\n        raise HTTPException(\n            status_code=400,\n"
            '            detail="Offset cannot be negative.",\n        )\n\n'
            "    if q is not None and len(q) > MAX_SEARCH_QUERY_CHARS:\n"
            "        raise HTTPException(\n            status_code=400,\n"
            '            detail=f"Query is limited to {MAX_SEARCH_QUERY_CHARS} characters.",\n'
            "        )\n",
        ),
    ],
    "backend/app/core/security.py": [
        ("import hmac\nimport os\n", "import hmac\nimport logging\nimport os\n"),
        (
            'OPEN_PATHS = {"/health", "/docs", "/openapi.json", "/redoc"}\n',
            'OPEN_PATHS = {"/health", "/docs", "/openapi.json", "/redoc"}\n'
            "DOC_PATHS = {\"/docs\", \"/openapi.json\", \"/redoc\"}\n\n"
            "logger = logging.getLogger(__name__)\n",
        ),
        (
            "            q = self.hits[client]\n            while q and now - q[0] > 60:\n"
            "                q.popleft()\n",
            "            q = self.hits[client]\n            while q and now - q[0] > 60:\n"
            "                q.popleft()\n"
            "            if len(self.hits) > 10_000:\n"
            "                stale = [k for k, v in self.hits.items() if not v]\n"
            "                for key in stale:\n"
            "                    del self.hits[key]\n",
        ),
        (
            '        path = request.url.path\n'
            '        if request.method != "OPTIONS" and path not in OPEN_PATHS:\n',
            '        path = request.url.path\n'
            '        if path in DOC_PATHS and os.getenv("DISABLE_DOCS", "").lower() in {"1", "true", "yes"}:\n'
            '            return JSONResponse({"detail": "Not found."}, status_code=404)\n'
            '        if request.method != "OPTIONS" and path not in OPEN_PATHS:\n',
        ),
        (
            '            length = request.headers.get("content-length")\n'
            '            if request.method in {"POST", "PUT", "PATCH"} and length:\n'
            "                if length.isdigit() and int(length) > self.max_upload_bytes:\n"
            '                    return JSONResponse({"detail": "Request body too large."}, status_code=413)\n',
            '            length = request.headers.get("content-length")\n'
            '            if request.method in {"POST", "PUT", "PATCH"}:\n'
            "                if length is None and request.headers.get(\"transfer-encoding\"):\n"
            '                    return JSONResponse({"detail": "Content-Length is required."}, status_code=411)\n'
            "                if length is not None and not length.isdigit():\n"
            '                    return JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)\n'
            "                if length and int(length) > self.max_upload_bytes:\n"
            '                    return JSONResponse({"detail": "Request body too large."}, status_code=413)\n',
        ),
        (
            '        response.headers["Cache-Control"] = "no-store"\n',
            '        response.headers["Cache-Control"] = "no-store"\n'
            '        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"\n'
            '        if path not in {"/docs", "/redoc"}:\n'
            '            response.headers["Content-Security-Policy"] = (\n'
            '                "default-src \'none\'; frame-ancestors \'none\'"\n'
            "            )\n",
        ),
        (
            "    app.add_middleware(\n        SecurityMiddleware,\n",
            '    if not os.getenv("API_KEY"):\n'
            "        logger.warning(\n"
            '            "API_KEY is not set: the API is open to anyone who can reach it. "\n'
            '            "Set API_KEY before exposing this service beyond localhost."\n'
            "        )\n"
            "    app.add_middleware(\n        SecurityMiddleware,\n",
        ),
    ],
    "backend/app/processors/document_processor.py": [
        (
            "from PIL import Image\n",
            "from PIL import Image\n\n"
            "from app.core.limits import MAX_IMAGE_PIXELS, MAX_PDF_PAGES, MAX_TIFF_FRAMES\n\n"
            "Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS\n",
        ),
        (
            "            if len(pdf) == 0:\n"
            '                result.errors.append("PDF contains no pages.")\n'
            "                return\n",
            "            if len(pdf) == 0:\n"
            '                result.errors.append("PDF contains no pages.")\n'
            "                return\n\n"
            "            if len(pdf) > MAX_PDF_PAGES:\n"
            "                result.errors.append(\n"
            '                    f"PDF has {len(pdf)} pages; the limit is {MAX_PDF_PAGES}."\n'
            "                )\n"
            "                return\n",
        ),
        (
            '            frame_count = getattr(source_image, "n_frames", 1)\n',
            '            frame_count = getattr(source_image, "n_frames", 1)\n\n'
            "            if frame_count > MAX_TIFF_FRAMES:\n"
            "                result.errors.append(\n"
            '                    f"Image has {frame_count} frames; the limit is {MAX_TIFF_FRAMES}."\n'
            "                )\n"
            "                return\n",
        ),
    ],
    "backend/app/processors/spreadsheet_processor.py": [
        (
            "import pandas as pd\n",
            "import pandas as pd\n\n"
            "from app.core.limits import MAX_SHEETS, check_xlsx_zip_safety\n",
        ),
        (
            "            else:\n                tables = self._read_excel(path)\n",
            "            else:\n"
            '                if extension == ".xlsx":\n'
            "                    check_xlsx_zip_safety(path)\n\n"
            "                tables = self._read_excel(path)\n\n"
            "                if len(tables) > MAX_SHEETS:\n"
            "                    raise ValueError(\n"
            '                        f"Workbook has {len(tables)} sheets; the limit is {MAX_SHEETS}."\n'
            "                    )\n",
        ),
    ],
}


def read(path: Path) -> tuple[str, str, bool]:
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), newline, bom


def write(path: Path, text: str, newline: str, bom: bool) -> None:
    data = text.replace("\n", newline).encode("utf-8")
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)


def main() -> int:
    if not (ROOT / "backend" / "app").is_dir():
        print("Run this from the repository root (the folder that contains 'backend').")
        return 1

    if not (ROOT / "backend/app/core/limits.py").is_file():
        print("Missing backend/app/core/limits.py - copy it in first.")
        return 1

    planned: list[tuple[Path, str, str, bool]] = []
    failures: list[str] = []

    for rel, edits in EDITS.items():
        path = ROOT / rel
        if not path.is_file():
            failures.append(f"{rel}: file not found")
            continue

        text, newline, bom = read(path)
        changed = False

        for old, new in edits:
            if new in text:
                continue  # already applied
            if text.count(old) != 1:
                failures.append(f"{rel}: anchor not found exactly once:\n    {old.strip().splitlines()[0]}")
                break
            text = text.replace(old, new)
            changed = True

        if changed:
            planned.append((path, text, newline, bom))

    readme = ROOT / "README.md"
    if readme.is_file():
        text, newline, bom = read(readme)
        anchor = "- [Architecture](docs/architecture.md)\n"
        line = "- [Security](docs/security.md)\n"
        if line not in text and text.count(anchor) == 1:
            planned.append((readme, text.replace(anchor, anchor + line), newline, bom))

    req = ROOT / "backend/requirements.txt"
    if req.is_file():
        text, newline, bom = read(req)
        if "defusedxml" not in text:
            planned.append((req, text.rstrip("\n") + "\ndefusedxml\n", newline, bom))

    if failures:
        print("NOTHING WAS CHANGED. Problems found:")
        for item in failures:
            print(" -", item)
        print("Send me the current version of the file(s) above and I will adapt the patch.")
        return 1

    if not planned:
        print("Already applied. Nothing to do.")
        return 0

    BACKUP.mkdir(exist_ok=True)
    for path, text, newline, bom in planned:
        target = BACKUP / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        write(path, text, newline, bom)
        print("patched", path.relative_to(ROOT))

    print("\nDone. Backups are in .security_backup/. Now run the tests.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
