@echo off
title SADEWA - Backup Lengkap (Database + PDF & Foto) ke Google Drive
color 0B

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
    "%PYTHON_EXE%" backup_database.py > "%~dp0backups\last_silent_run.log" 2>&1
    exit /b %ERRORLEVEL%
)

echo =========================================================================
echo    SADEWA - BACKUP LENGKAP OTOMATIS KE GOOGLE DRIVE
echo    (Database MariaDB/SQLite + Seluruh PDF + Seluruh Foto/Gambar)
echo =========================================================================
echo.
echo  Menjalankan proses ekspor database, sinkronisasi PDF & foto/gambar,
echo  enkripsi AES-256-GCM (jika aktif), serta upload ke folder Google Drive Privat
echo  sesuai konfigurasi GDRIVE_BACKUP_FOLDER_ID pada file .env.
echo.
echo =========================================================================
echo.

"%PYTHON_EXE%" backup_database.py %*

echo.
echo =========================================================================
echo  Proses selesai. Log & file lokal tersimpan di folder 'backups'.
echo =========================================================================
echo.
pause
