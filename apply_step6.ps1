# Run from repo root.
[Environment]::CurrentDirectory = $PWD.Path
$ErrorActionPreference = "Stop"
$py = ".\.venv\Scripts\python.exe"
& $py .\tools\patch_step6.py
if ($LASTEXITCODE -ne 0) { throw "patch failed - send me the message above" }
Write-Host "Done. Restart the backend and the frontend (npm.cmd run dev), then hard-refresh the browser (Ctrl+F5)."
