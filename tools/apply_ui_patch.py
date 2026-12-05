"""Hook the new VerificationResult component into App.tsx.

Run from the repository root:   python tools/apply_ui_patch.py
Needs frontend/src/VerificationResult.tsx and .css to be copied in first.
If App.tsx does not match exactly, nothing is changed.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path.cwd()
APP = ROOT / "frontend" / "src" / "App.tsx"

EDITS = [
    (
        'import "./App.css";\n',
        'import "./App.css";\nimport VerificationResult from "./VerificationResult";\n',
    ),
    (
        "<pre>{JSON.stringify(verification, null, 2)}</pre>",
        "<VerificationResult result={verification} />",
    ),
]


def main() -> int:
    for name in ("VerificationResult.tsx", "VerificationResult.css"):
        if not (APP.parent / name).is_file():
            print(f"Copy frontend/src/{name} into place first.")
            return 1

    if not APP.is_file():
        print("Run from the repository root; frontend/src/App.tsx not found.")
        return 1

    raw = APP.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    text = text.replace("\r\n", "\n")
    changed = False

    for old, new in EDITS:
        if new in text:
            continue
        if text.count(old) != 1:
            print("NOTHING CHANGED. Anchor not found exactly once:\n  ", old.strip())
            print("Send me your current App.tsx and I will adapt the patch.")
            return 1
        text = text.replace(old, new)
        changed = True

    if not changed:
        print("Already applied.")
        return 0

    backup = ROOT / ".ui_backup"
    backup.mkdir(exist_ok=True)
    shutil.copy2(APP, backup / "App.tsx")
    APP.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.replace("\n", newline).encode("utf-8"))
    print("patched frontend/src/App.tsx (backup in .ui_backup/)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
