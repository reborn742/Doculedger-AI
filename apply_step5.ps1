# Run from the repo root:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
#   .\apply_step5.ps1
[Environment]::CurrentDirectory = $PWD.Path
$ErrorActionPreference = "Stop"
$py = ".\.venv\Scripts\python.exe"

# 1. .env.example (download tools sometimes name it _.env.example)
if (Test-Path ".\_.env.example") { Move-Item ".\_.env.example" ".\.env.example" -Force }

# 2. remove stray folders / old helper scripts from the submission
if (Test-Path ".\backend\backend") { Remove-Item ".\backend\backend" -Recurse -Force }
New-Item -ItemType Directory -Force -Path ".\tools" | Out-Null

# 3. tests (clear env vars so results are reproducible)
Remove-Item Env:API_KEY -ErrorAction SilentlyContinue
Remove-Item Env:GEMINI_API_KEY -ErrorAction SilentlyContinue
$env:PYTHONPATH = "$PWD\backend"
& $py -m pytest .\backend\tests -q 2>&1 | Tee-Object -FilePath ".\docs\test-results.txt"

# 4. frontend lint + build
Push-Location .\frontend
npm.cmd install
npm.cmd run lint
npm.cmd run build
Pop-Location

# 5. git
if (-not (Test-Path ".\.git")) { git init -b main }
git add .
git status --short | Select-Object -First 40
git commit -m "DocuLedger AI: document intelligence system (processing, extraction, validation, API, search, frontend, tests, evaluation)"

Write-Host "`nDone. Check that .venv, node_modules, *.db and storage are NOT listed above."
Write-Host "Next: git remote add origin <your-repo-url>; git push -u origin main"
