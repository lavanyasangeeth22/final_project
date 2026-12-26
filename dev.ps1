<#
.SYNOPSIS
  RetailPulse - development mode (hot reload for both backend and frontend).

.DESCRIPTION
  Starts FastAPI with --reload on http://127.0.0.1:8000 and the Vite dev server on
  http://localhost:5173 (which proxies /api calls to the backend). Ctrl+C stops both.
#>
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"

if (-not (Test-Path $Python)) { throw "Virtual environment missing. Run .\run.ps1 once first." }
if (-not (Test-Path (Join-Path $Frontend "node_modules"))) {
  Push-Location $Frontend; try { & npm install --no-fund --no-audit } finally { Pop-Location }
}

$busy = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($busy) {
  Write-Host "[error] Port 8000 is already in use. Stop the running server first." -ForegroundColor Red
  exit 1
}

Write-Host "[dev] Backend  : http://127.0.0.1:8000  (--reload)" -ForegroundColor Green
Write-Host "[dev] Frontend : http://localhost:5173   (Vite HMR, proxies /api -> 8000)" -ForegroundColor Green
Write-Host "[dev] Press Ctrl+C to stop both." -ForegroundColor DarkGray

$api = Start-Process -FilePath $Python -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
  -WorkingDirectory $Backend -PassThru -WindowStyle Hidden
try {
  Push-Location $Frontend
  try { & npm run dev } finally { Pop-Location }
} finally {
  if ($api -and -not $api.HasExited) { Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue }
  Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
}
