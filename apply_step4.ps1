# Run from repo root.
[Environment]::CurrentDirectory = $PWD.Path
$ErrorActionPreference = "Stop"
$py = ".\.venv\Scripts\python.exe"

& $py .\tools\patch_step4.py
if ($LASTEXITCODE -ne 0) { throw "patch failed - send me the message above" }

$env:PYTHONPATH = "$PWD\backend"
& $py -m pytest .\backend\tests -q
& $py .\evaluation\run_evaluation.py
Write-Host "`nReport: evaluation\evaluation_report.md"
