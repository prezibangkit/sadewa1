@echo off
title SADEWA - Recall / Pasang Database, PDF & Foto dari Google Drive
color 0A

cd /d "%~dp0"

set "PYTHON_EXE=venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    if exist "..\sadewa1\venv\Scripts\python.exe" (
        set "PYTHON_EXE=..\sadewa1\venv\Scripts\python.exe"
    ) else (
        set "PYTHON_EXE=python.exe"
    )
)

:: Jika dipanggil dari Task Scheduler / Otomasi Latar Belakang
if "%1"=="--silent" (
    "%PYTHON_EXE%" backup_database.py --restore --force > "%~dp0backups\last_silent_restore.log" 2>&1
    exit /b %ERRORLEVEL%
)

echo =========================================================================
echo    SADEWA - RECALL / PASANG DATA LENGKAP DARI GOOGLE DRIVE OTOMATIS
echo    (Database MariaDB/SQLite + Seluruh PDF + Seluruh Foto/Gambar)
echo =========================================================================
echo.
echo  Mengunduh dan memasang data backup terbaru dari Google Drive:
echo  https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G
echo  Folder ID: 17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G
echo.
echo  Catatan: Safety backup database lokal akan dibuat otomatis sebelum
echo           pemulihan dimulai, dan file media yang sudah identik dilewati.
echo =========================================================================
echo.

"%PYTHON_EXE%" backup_database.py --restore --force %*

echo.
if %ERRORLEVEL% EQU 0 (
    echo =========================================================================
    echo  [SUKSES] Recall database, PDF, dan foto/gambar dari Google Drive selesai!
    echo =========================================================================
) else (
    echo =========================================================================
    echo  [PERINGATAN] Proses selesai dengan kode %ERRORLEVEL%. Periksa backups\backup.log
    echo =========================================================================
)
echo.
pause
