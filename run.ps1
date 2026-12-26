<#
.SYNOPSIS
  RetailPulse - one-command launcher.

.DESCRIPTION
  Serves the complete app (FastAPI API + the pre-built React dashboard) at http://127.0.0.1:8000.
  On first run it can create the virtual environment, install Python/npm dependencies and build
  the frontend automatically.

.PARAMETER Build
  Force a fresh production build of the React dashboard before starting.

.PARAMETER Port
  Port to serve on (default 8000).

.EXAMPLE
  .\run.ps1
  .\run.ps1 -Build
  .\run.ps1 -Port 8080
#>
param(
  [switch]$Build,
  [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"

Write-Host ""
Write-Host "  RetailPulse - Retail Analytics Platform" -ForegroundColor Cyan
Write-Host "  ----------------------------------------" -ForegroundColor DarkGray

# 1) Python environment ------------------------------------------------------
if (-not (Test-Path $Python)) {
  Write-Host "[setup] Creating virtual environment (.venv)..." -ForegroundColor Yellow
  $base = Get-Command py -ErrorAction SilentlyContinue
  if ($base) { & py -3 -m venv (Join-Path $Root ".venv") }
  else { & python -m venv (Join-Path $Root ".venv") }
  & $Python -m pip install --upgrade pip --quiet
  & $Python -m pip install -r (Join-Path $Backend "requirements.txt") --quiet
}

# 2) Node dependencies + production build ------------------------------------
$nodeModules = Join-Path $Frontend "node_modules"
$distIndex = Join-Path $Frontend "dist\index.html"
if (-not (Test-Path $nodeModules)) {
  Write-Host "[setup] Installing frontend dependencies (npm install)..." -ForegroundColor Yellow
  Push-Location $Frontend
  try { & npm install --no-fund --no-audit } finally { Pop-Location }
}
if ($Build -or -not (Test-Path $distIndex)) {
  Write-Host "[build] Building the React dashboard (npm run build)..." -ForegroundColor Yellow
  Push-Location $Frontend
  try { & npm run build } finally { Pop-Location }
  if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
}

# 3) Port check ---------------------------------------------------------------
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
  $pids = ($busy | Select-Object -ExpandProperty OwningProcess -Unique) -join ", "
  Write-Host "[error] Port $Port is already in use (PID $pids)." -ForegroundColor Red
  Write-Host "        Stop that process, run with -Port 8080, or double-click run.bat to reuse a running server." -ForegroundColor DarkGray
  exit 1
}

# 4) Run the API + dashboard (foreground; Ctrl+C stops it) --------------------
Write-Host "[run]   Dashboard : http://127.0.0.1:$Port/" -ForegroundColor Green
Write-Host "[run]   API docs  : http://127.0.0.1:$Port/docs" -ForegroundColor Green
Write-Host "[run]   Press Ctrl+C to stop." -ForegroundColor DarkGray
Write-Host ""
Push-Location $Backend
try {
  & $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
} finally {
  Pop-Location
}
