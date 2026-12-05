# Run from repo root.
[Environment]::CurrentDirectory = $PWD.Path
$ErrorActionPreference = "Stop"
& .\.venv\Scripts\python.exe .\tools\patch_step7.py
if ($LASTEXITCODE -ne 0) { throw "patch failed - send me the message above" }
Write-Host "Done. Restart the frontend (npm.cmd run dev) and press Ctrl+F5 in the browser."
