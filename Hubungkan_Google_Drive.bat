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
echo  1. Browser Anda akan terbuka otomatis menampilkan login Google.
echo  2. Pilih akun Google Anda (kumpulngebul25@gmail.com).
echo  3. Klik "Lanjutkan" dan berikan centang/izin akses Google Drive.
echo  4. Setelah muncul tulisan "The authentication flow has completed",
echo     tutup browser dan kembali ke jendela ini.
echo.
echo  File backup database akan langsung otomatis terunggah ke:
echo  https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G
echo.
echo =========================================================================
echo.
pause

set "PYTHON_EXE=..\sadewa1\venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    if exist "venv\Scripts\python.exe" (
        set "PYTHON_EXE=venv\Scripts\python.exe"
    ) else (
        set "PYTHON_EXE=python.exe"
    )
)

"%PYTHON_EXE%" backup_database.py

echo.
echo =========================================================================
echo  Proses selesai! Silakan periksa folder Google Drive Anda.
echo =========================================================================
echo.
pause
