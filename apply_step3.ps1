# Run from repo root.
[Environment]::CurrentDirectory = $PWD.Path
$ErrorActionPreference = "Stop"
$f = ".\backend\app\api\main.py"
$t = [IO.File]::ReadAllText($f)
if ($t -notmatch "install_security") {
  $nl = if ($t.Contains("`r`n")) { "`r`n" } else { "`n" }
  $imp = "from app.services.file_storage import LocalFileStorage"
  if (-not $t.Contains($imp)) { throw "import anchor not found - send me main.py" }
  $t = $t.Replace($imp, "from app.core.security import install_security, validate_file_signature${nl}$imp")
  $a = "semantic_search_service = SemanticSearchService()"
  if (-not $t.Contains($a)) { throw "service anchor not found - send me main.py" }
  $t = $t.Replace($a, "$a${nl}${nl}install_security(app)")
  $b = "            storage_path = storage.save(${nl}                filename=filename,"
  if (-not $t.Contains($b)) { throw "upload anchor not found - send me main.py" }
  $t = $t.Replace($b, "            validate_file_signature(filename, file_bytes)${nl}${nl}$b")
  [IO.File]::WriteAllText($f, $t, (New-Object Text.UTF8Encoding($false)))
  Write-Host "main.py patched"
} else { Write-Host "already patched" }

$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe -m pytest .\backend\tests -q
