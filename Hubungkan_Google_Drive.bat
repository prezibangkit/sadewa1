@echo off
title SADEWA - Hubungkan Google Drive (Otorisasi Satu Kali)
color 0A
cd /d "%~dp0"

echo =========================================================================
echo    SADEWA - OTORISASI AKUN GOOGLE DRIVE KE SADEWA
echo =========================================================================
echo.
echo  Kredensial resmi Google Drive telah disiapkan secara otomatis!
echo.
echo  Langkah yang akan terjadi:
echo  1. Pastikan file credentials.json dari Google Cloud Console ada di folder SADEWA.
echo  2. Browser Anda akan terbuka otomatis menampilkan login akun Google pemilik folder.
echo  3. Klik "Lanjutkan" dan berikan izin akses Google Drive.
echo  4. Setelah muncul tulisan "The authentication flow has completed",
echo     tutup browser dan kembali ke jendela ini.
echo.
echo  Target folder privat diambil otomatis dari GDRIVE_BACKUP_FOLDER_ID di file .env.
echo.
echo =========================================================================
echo.
pause

set "PYTHON_EXE=venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    if exist "..\sadewa1\venv\Scripts\python.exe" (
        set "PYTHON_EXE=..\sadewa1\venv\Scripts\python.exe"
    ) else (
        set "PYTHON_EXE=python.exe"
    )
)

"%PYTHON_EXE%" backup_database.py --oauth-login

echo.
echo =========================================================================
echo  Proses selesai! Silakan periksa folder Google Drive Anda.
echo =========================================================================
echo.
pause
