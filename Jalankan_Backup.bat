@echo off
<<<<<<< HEAD
title SADEWA - Backup Lengkap (Database + PDF & Foto) ke Google Drive
=======
title SADEWA - Backup Database & Media (PDF/Foto) ke Google Drive
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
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
<<<<<<< HEAD
echo    SADEWA - BACKUP LENGKAP OTOMATIS KE GOOGLE DRIVE
echo    (Database MariaDB/SQLite + Seluruh PDF + Seluruh Foto/Gambar)
echo =========================================================================
echo.
echo  Menjalankan proses ekspor database, sinkronisasi PDF & foto/gambar,
echo  serta pengunggahan ke Google Drive:
=======
echo    SADEWA - BACKUP DATABASE + MEDIA (PDF ^& FOTO/GAMBAR) KE GOOGLE DRIVE
echo =========================================================================
echo.
echo  Menjalankan ekspor database + backup seluruh file PDF ^& foto/gambar
echo  di folder 'media' lalu mengunggahnya otomatis ke Google Drive...
echo  Folder Google Drive Target:
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
echo  https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G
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
