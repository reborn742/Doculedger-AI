# Cleans the project, checks for secrets, runs tests, and prepares the git repository.
# Run from the repo root:  .\scripts\finalize.ps1
[Environment]::CurrentDirectory = $PWD.Path
$ErrorActionPreference = "Stop"

Write-Host "== 1. Cleanup ==" -ForegroundColor Cyan
Remove-Item -Recurse -Force .\backend\backend -ErrorAction SilentlyContinue
foreach ($root in @(".\backend", ".\evaluation", ".\tools", ".\scripts")) {
  if (Test-Path $root) {
    Get-ChildItem $root -Recurse -Directory -Force -ErrorAction SilentlyContinue |
      Where-Object { $_.Name -in @("__pycache__", ".pytest_cache") } |
      Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
  }
}
Write-Host "done"

Write-Host "`n== 2. Secret scan ==" -ForegroundColor Cyan
$hits = Get-ChildItem -Recurse -File -Include *.py,*.ts,*.tsx,*.md,*.ps1,*.json,*.env* -ErrorAction SilentlyContinue |
  Where-Object { $_.FullName -notmatch "\\(\.venv|node_modules|dist|\.git)\\" -and $_.Name -ne ".env.example" } |
  Select-String -Pattern "AIza[0-9A-Za-z_\-]{30,}" -ErrorAction SilentlyContinue
if ($hits) {
  $hits | ForEach-Object { Write-Host "POSSIBLE API KEY: $($_.Path):$($_.LineNumber)" -ForegroundColor Red }
  throw "Remove the key above before committing."
} else { Write-Host "no API keys found" }

Write-Host "`n== 3. Tests ==" -ForegroundColor Cyan
Remove-Item Env:API_KEY -ErrorAction SilentlyContinue
$env:PYTHONPATH = "$PWD\backend"
& .\.venv\Scripts\python.exe -m pytest .\backend\tests -q
if ($LASTEXITCODE -ne 0) { Write-Host "Some tests failed - check before submitting." -ForegroundColor Yellow }

Write-Host "`n== 4. Git ==" -ForegroundColor Cyan
if (-not (Test-Path .git)) { git init -b main | Out-Null; Write-Host "git repository created" }
git add .
$bad = git ls-files | Select-String -Pattern "\.venv/|node_modules/|\.db$|storage/|\.env$|\.env\.local$"
if ($bad) { $bad | ForEach-Object { Write-Host "SHOULD NOT BE TRACKED: $_" -ForegroundColor Red }; throw "Fix .gitignore first." }
Write-Host ("tracked files: " + (git ls-files | Measure-Object).Count)
git commit -m "DocuLedger AI: document intelligence system" 2>$null
git log --oneline -n 3

Write-Host "`nNext (replace the URL with your own empty GitHub repo):" -ForegroundColor Green
Write-Host "  git remote add origin https://github.com/reborn742/DocuLedger-AI.git"
Write-Host "  git push -u origin main"
