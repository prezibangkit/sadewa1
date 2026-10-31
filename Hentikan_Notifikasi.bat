@echo off
title Hentikan Notifikasi Latar Belakang SADEWA
color 0C

echo =========================================================================
echo    MENGHENTIKAN NOTIFIKASI LATAR BELAKANG SADEWA
echo =========================================================================
echo.

powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*run_desktop_notifier*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Host ('Menghentikan proses PID: ' + $_.ProcessId) }"

echo.
echo [SELESAI] Pemantau notifikasi latar belakang telah dihentikan.
echo.
pause
