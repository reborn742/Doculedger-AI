# Run from repo root.
[Environment]::CurrentDirectory = $PWD.Path
$ErrorActionPreference = "Stop"
& .\.venv\Scripts\python.exe .\tools\patch_step9.py
if ($LASTEXITCODE -ne 0) { throw "patch failed - send me the message above" }
Remove-Item Env:API_KEY -ErrorAction SilentlyContinue
Remove-Item Env:DOCULEDGER_OCR_LANGUAGES -ErrorAction SilentlyContinue
$env:PYTHONPATH = "$PWD\backend"
& .\.venv\Scripts\python.exe -m pytest .\backend\tests -q
Write-Host "Done. Restart the backend, then click Reprocess on a scanned document."
