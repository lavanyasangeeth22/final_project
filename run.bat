@echo off
rem RetailPulse - double-click launcher. Serves the dashboard at http://127.0.0.1:8000
setlocal
cd /d "%~dp0"

rem If a RetailPulse server is already listening on 8000, just open the browser.
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 'http://127.0.0.1:8000/api/health'; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }"
if not errorlevel 1 (
  echo RetailPulse is already running - opening http://127.0.0.1:8000/
  start "" "http://127.0.0.1:8000/"
  timeout /t 3 >nul
  exit /b 0
)

echo Starting RetailPulse server in a new window...
start "RetailPulse Server" powershell -NoProfile -ExecutionPolicy Bypass -NoExit -File "%~dp0run.ps1" %*

rem Wait until the API answers (up to ~60s on first run), then open the browser.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ok = $false; for ($i = 0; $i -lt 120; $i++) { try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 'http://127.0.0.1:8000/api/health'; if ($r.StatusCode -eq 200) { $ok = $true; break } } catch {}; Start-Sleep -Milliseconds 500 }; if ($ok) { Start-Process 'http://127.0.0.1:8000/' } else { Write-Host 'Server did not start in time - check the RetailPulse Server window.' }"
timeout /t 4 >nul
exit /b 0
