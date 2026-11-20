@echo off
title SADEWA - Backup Database ke Google Drive
color 0B

cd /d "%~dp0"

set "PYTHON_EXE=..\sadewa1\venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    if exist "venv\Scripts\python.exe" (
        set "PYTHON_EXE=venv\Scripts\python.exe"
    ) else (
        set "PYTHON_EXE=python.exe"
    )
)

:: Jika dipanggil dari Task Scheduler / Otomasi Latar Belakang
if "%1"=="--silent" (
    "%PYTHON_EXE%" backup_database.py > "%~dp0backups\last_silent_run.log" 2>&1
    exit /b %ERRORLEVEL%
)

echo =========================================================================
echo    SADEWA - BACKUP DATABASE OTOMATIS KE GOOGLE DRIVE
echo =========================================================================
echo.
echo  Menjalankan proses ekspor database dan pengunggahan ke Google Drive...
echo  Folder Google Drive Target:
echo  https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G
echo.
echo =========================================================================
echo.

"%PYTHON_EXE%" backup_database.py

echo.
echo =========================================================================
echo  Proses selesai. File backup lokal tersimpan di folder 'backups'.
echo =========================================================================
echo.
pause
