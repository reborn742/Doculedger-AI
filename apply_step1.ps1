# Run from repo root (the folder containing backend/, frontend/, docs/)
$ErrorActionPreference = "Stop"
$f = ".\backend\app\services\document_service.py"
$t = [IO.File]::ReadAllText($f)
if ($t -notmatch "HybridInvoiceExtractor") {
  $imp = "from app.extraction.invoice_extractor import InvoiceExtractor"
  $t = $t.Replace($imp, "$imp`r`nfrom app.extraction.hybrid_extractor import HybridInvoiceExtractor")
  $t = $t.Replace("invoice_extractor or InvoiceExtractor()", "invoice_extractor or HybridInvoiceExtractor()")
  [IO.File]::WriteAllText($f, $t, (New-Object Text.UTF8Encoding($false)))
  Write-Host "document_service.py patched"
} else { Write-Host "already patched" }

# Optional: enable Gemini for this PowerShell session
# $env:GEMINI_API_KEY = "paste-your-key"

$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe -m pytest .\backend\tests -q
