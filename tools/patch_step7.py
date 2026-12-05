"""Show save-corrections feedback next to the Save button. Idempotent.
Run from repo root: python tools/patch_step7.py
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
            '  const [notice, setNotice] = useState("");\n',
            '  const [notice, setNotice] = useState("");\n'
            "  const [saveResult, setSaveResult] = useState<{ ok: boolean; text: string } | null>(null);\n",
        ),
        (
            "    try {\n      const payload: Record<string, unknown> = {};\n",
            "    setSaveResult(null);\n\n"
            "    try {\n      const payload: Record<string, unknown> = {};\n",
        ),
        (
            "      await apiRequest(`/api/documents/${selectedId}/corrections`, {\n"
            '        method: "PATCH",\n'
            '        headers: { "Content-Type": "application/json" },\n'
            "        body: JSON.stringify(payload),\n"
            "      });\n\n"
            '      setNotice("Corrections saved and validation rerun.");\n',
            "      const saved = await apiRequest<{\n"
            "        validation?: { requires_review?: boolean; issues?: { message: string }[] };\n"
            "      }>(`/api/documents/${selectedId}/corrections`, {\n"
            '        method: "PATCH",\n'
            '        headers: { "Content-Type": "application/json" },\n'
            "        body: JSON.stringify(payload),\n"
            "      });\n\n"
            "      const remaining = saved.validation?.issues ?? [];\n"
            "      const resultText = saved.validation?.requires_review\n"
            "        ? `Saved. Still needs review: ${remaining.length} issue(s) remaining - ` +\n"
            '          remaining.map((issue) => issue.message).join(" | ")\n'
            '        : "Saved. All validation checks passed.";\n\n'
            "      setSaveResult({ ok: true, text: resultText });\n"
            '      setNotice("Corrections saved and validation rerun.");\n',
        ),
        (
            '      setError(err instanceof Error ? err.message : "Could not save corrections.");\n',
            '      const message = err instanceof Error ? err.message : "Could not save corrections.";\n'
            "      setSaveResult({ ok: false, text: message });\n"
            "      setError(message);\n",
        ),
        (
            '                      <div className="form-footer">\n',
            "                      {saveResult && (\n"
            '                        <div className={`alert ${saveResult.ok ? "alert-success" : "alert-error"}`}>\n'
            "                          {saveResult.text}\n"
            "                        </div>\n"
            "                      )}\n\n"
            '                      <div className="form-footer">\n',
        ),
    ],
    "setSaveResult",
)
