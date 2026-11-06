@echo off
title Hentikan Server SADEWA
color 0C

echo =========================================================================
echo    MENGHENTIKAN SERVER SADEWA (PORT 8000)
echo =========================================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$stopped = 0;" ^
    "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*runserver*' -or $_.CommandLine -like '*manage.py runserver*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Host ('[BERHENTI] Menghentikan proses PID: ' + $_.ProcessId); $stopped++ };" ^
    "Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host ('[PORT 8000] Menghentikan proses pengunci PID: ' + $_.OwningProcess); $stopped++ };" ^
    "if ($stopped -eq 0) { Write-Host '[INFO] Tidak ada proses server SADEWA yang sedang aktif.' -ForegroundColor Yellow } else { Write-Host '[SELESAI] Server SADEWA telah berhasil dihentikan.' -ForegroundColor Green }"

echo.
pause
