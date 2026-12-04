# Run from repo root. Patches backend\app\api\main.py to start the durable job worker.
$ErrorActionPreference = "Stop"
$f = ".\backend\app\api\main.py"
$t = [IO.File]::ReadAllText($f)
if ($t -notmatch "start_job_worker") {
  $nl = if ($t.Contains("`r`n")) { "`r`n" } else { "`n" }
  $imp = "from app.services.file_storage import LocalFileStorage"
  $t = $t.Replace($imp, "$imp${nl}from app.services.job_queue import start_job_worker, stop_job_worker")
  $old = "def startup() -> None:${nl}    initialize_database(engine)"
  if (-not $t.Contains($old)) { throw "startup() block not found - send me main.py" }
  $new = "$old${nl}    start_job_worker(lambda: SessionLocal(), process_document_background)${nl}${nl}${nl}@app.on_event(`"shutdown`")${nl}def shutdown() -> None:${nl}    stop_job_worker()"
  $t = $t.Replace($old, $new)
  [IO.File]::WriteAllText($f, $t, (New-Object Text.UTF8Encoding($false)))
  Write-Host "main.py patched"
} else { Write-Host "already patched" }

$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe -m pytest .\backend\tests -q
