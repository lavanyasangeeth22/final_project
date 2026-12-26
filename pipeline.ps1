<#
.SYNOPSIS
  RetailPulse - rebuild every data artifact and model from the raw UCI dataset.

.DESCRIPTION
  Runs, in order:
    1) backend/pipeline/01_prepare_data.py  -> data/processed/*.parquet + eda_summary.json
    2) backend/pipeline/02_train_models.py  -> backend/artifacts/*.json + customer_scores.parquet
  Then restart the backend (or run .\run.ps1) so the API picks up the new artifacts.

.PARAMETER Download
  (Re-)download the UCI Online Retail II dataset into data/raw/ first.

.EXAMPLE
  .\pipeline.ps1
  .\pipeline.ps1 -Download
#>
param(
  [switch]$Download
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Raw = Join-Path $Root "data\raw"
$DataUrl = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"

if (-not (Test-Path $Python)) { throw "Virtual environment missing. Run .\run.ps1 once first." }
New-Item -ItemType Directory -Force -Path $Raw | Out-Null

if ($Download -or -not (Test-Path (Join-Path $Raw "online_retail_II.xlsx"))) {
  $zip = Join-Path $Raw "online_retail_ii.zip"
  Write-Host "[data] Downloading UCI Online Retail II (~45 MB)..." -ForegroundColor Yellow
  Invoke-WebRequest -Uri $DataUrl -OutFile $zip -UseBasicParsing
  Write-Host "[data] Extracting online_retail_II.xlsx..." -ForegroundColor Yellow
  Expand-Archive -Path $zip -DestinationPath $Raw -Force
}
if (-not (Test-Path (Join-Path $Raw "online_retail_II.xlsx"))) {
  throw "data\raw\online_retail_II.xlsx not found. Re-run with -Download."
}

$sw = [Diagnostics.Stopwatch]::StartNew()
Write-Host "[1/2] Preparing data (clean transactions, weekly series, RFM features, EDA)..." -ForegroundColor Cyan
& $Python (Join-Path $Root "backend\pipeline\01_prepare_data.py")
if ($LASTEXITCODE -ne 0) { throw "01_prepare_data.py failed." }

Write-Host "[2/2] Training models (forecast, K-Means, churn, CLV, elasticity)..." -ForegroundColor Cyan
& $Python (Join-Path $Root "backend\pipeline\02_train_models.py")
if ($LASTEXITCODE -ne 0) { throw "02_train_models.py failed." }

$sw.Stop()
Write-Host ("[done] Pipeline finished in {0:n0}s. Restart the backend to serve the new artifacts." -f $sw.Elapsed.TotalSeconds) -ForegroundColor Green
