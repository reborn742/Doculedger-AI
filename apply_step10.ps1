# Run from repo root.
[Environment]::CurrentDirectory = $PWD.Path
$ErrorActionPreference = "Stop"
& .\.venv\Scripts\python.exe .\tools\patch_step10.py
if ($LASTEXITCODE -ne 0) { throw "patch failed - send me the message above" }
Remove-Item Env:API_KEY -ErrorAction SilentlyContinue
$env:PYTHONPATH = "$PWD\backend"
& .\.venv\Scripts\python.exe -m pytest .\backend\tests -q
Write-Host "Done. Restart the backend (Ctrl+C, then start it again), then click Reprocess on the Acme document."
