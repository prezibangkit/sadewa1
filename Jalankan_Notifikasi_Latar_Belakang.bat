@echo off
title SADEWA - Pemantau Notifikasi Latar Belakang (Asrama BP3 Curug)
color 0B

echo =========================================================================
echo    SADEWA - NOTIFIKASI SUARA LATAR BELAKANG (ASRAMA BP3 CURUG)
echo =========================================================================
echo.
echo  Program ini memantau notifikasi SADEWA secara mandiri di Windows.
echo  Suara lonceng dan popup akan tetap BERBUNYI MESKIPUN BROWSER DITUTUP.
echo.
echo =========================================================================
echo.

cd /d "%~dp0"

if exist "..\sadewa1\venv\Scripts\python.exe" (
    set "PYTHON_EXE=..\sadewa1\venv\Scripts\python.exe"
) else if exist "venv\Scripts\python.exe" (
    set "PYTHON_EXE=venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

echo [INFO] Menjalankan pemantau notifikasi menggunakan %PYTHON_EXE%...
echo.

%PYTHON_EXE% manage.py run_desktop_notifier

pause
