@echo off
title SADEWA - Server Django (Asrama BP3 Curug)
color 0A

:: Berpindah ke direktori project
cd /d "%~dp0"

:: 0.0.0.0 memungkinkan server menerima koneksi dari semua IP (menyesuaikan otomatis jika IP Wi-Fi berubah)
set "HOST=0.0.0.0"
set "PORT=8000"
set "PYTHON_EXE=venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    if exist "..\sadewa1\venv\Scripts\python.exe" (
        set "PYTHON_EXE=..\sadewa1\venv\Scripts\python.exe"
    ) else (
        set "PYTHON_EXE=python.exe"
    )
)

:: Jika dipanggil dengan parameter --silent (untuk AutoRun Background)
if "%1"=="--silent" (
    "%PYTHON_EXE%" -u manage.py migrate --noinput > "%~dp0server_autorun.log" 2>&1
    "%PYTHON_EXE%" -u manage.py runserver %HOST%:%PORT% --noreload >> "%~dp0server_autorun.log" 2>&1
    exit /b
)

echo =========================================================================
echo    SADEWA - SERVER APLIKASI ASRAMA BP3 CURUG
echo =========================================================================
echo.
echo  Server berjalan di semua interface jaringan (0.0.0.0:8000).
echo  Jika IP Wi-Fi/LAN berubah, server akan langsung menyesuaikan otomatis!
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$ips = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -notlike '*Loopback*' -and $_.IPAddress -notlike '169.254.*' };" ^
    "Write-Host ' Alamat Akses Saat Ini:' -ForegroundColor Cyan;" ^
    "foreach ($ip in $ips) { Write-Host ('  -> http://' + $ip.IPAddress + ':%PORT%/  (' + $ip.InterfaceAlias + ')') -ForegroundColor Green };" ^
    "Write-Host '  -> http://localhost:%PORT%/  (Akses dari PC Ini)' -ForegroundColor Green;" ^
    "Write-Host ('  -> http://' + $env:COMPUTERNAME + ':%PORT%/  (Nama Komputer)') -ForegroundColor Green;"
echo.
echo  File log autorun: %~dp0server_autorun.log
echo  Tekan Ctrl + C untuk mematikan server secara manual.
echo.
echo =========================================================================
echo.

"%PYTHON_EXE%" manage.py migrate --noinput
"%PYTHON_EXE%" manage.py runserver %HOST%:%PORT% --noreload

echo.
echo Server telah berhenti.
pause
