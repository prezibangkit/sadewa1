@echo off
title Hapus AutoRun Server SADEWA
color 0C

echo =========================================================================
echo    HAPUS AUTORUN SERVER SADEWA (ASRAMA BP3 CURUG)
echo =========================================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$startupPath = [Environment]::GetFolderPath([Environment+SpecialFolder]::Startup);" ^
    "$shortcutPath = Join-Path $startupPath 'SADEWA Server AutoRun.lnk';" ^
    "if (Test-Path $shortcutPath) { Remove-Item $shortcutPath -Force; Write-Host '[SUKSES] AutoRun Server SADEWA telah dinonaktifkan.' -ForegroundColor Green } else { Write-Host '[INFO] Shortcut AutoRun tidak ditemukan di folder Startup.' -ForegroundColor Yellow }"

echo.
echo =========================================================================
echo  [SELESAI] Konfigurasi Startup telah dibersihkan.
echo =========================================================================
echo.
pause
