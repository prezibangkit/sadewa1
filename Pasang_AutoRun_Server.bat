@echo off
title Pasang AutoRun Server SADEWA
color 0B

echo =========================================================================
echo    PASANG AUTORUN SERVER SADEWA (ASRAMA BP3 CURUG)
echo =========================================================================
echo.
echo  Program ini akan mendaftarkan Server SADEWA ke Startup Windows.
echo  Server akan otomatis berjalan setiap kali komputer dinyalakan/restart!
echo.
echo  Pilih mode autorun:
echo   [1] Latar Belakang / Background (Direkomendasikan - Tanpa Jendela CMD)
echo   [2] Jendela Biasa (Muncul jendela CMD di layar saat PC menyala)
echo.
set /p "CHOICE= Masukkan pilihan (1 atau 2, default 1): "

if "%CHOICE%"=="" set "CHOICE=1"
cd /d "%~dp0"

if "%CHOICE%"=="2" (
    set "TARGET_FILE=%~dp0Jalankan_Server.bat"
    set "DESC=AutoRun Server SADEWA (Jendela Terbuka)"
) else (
    set "TARGET_FILE=%~dp0Jalankan_Server_Background.vbs"
    set "DESC=AutoRun Server SADEWA (Latar Belakang)"
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$startupPath = [Environment]::GetFolderPath([Environment+SpecialFolder]::Startup);" ^
    "$shortcutPath = Join-Path $startupPath 'SADEWA Server AutoRun.lnk';" ^
    "$wsh = New-Object -ComObject WScript.Shell;" ^
    "$sc = $wsh.CreateShortcut($shortcutPath);" ^
    "$sc.TargetPath = '%TARGET_FILE%';" ^
    "$sc.WorkingDirectory = '%~dp0';" ^
    "$sc.Description = '%DESC%';" ^
    "$sc.Save();" ^
    "Write-Host ('[SUKSES] Shortcut AutoRun berhasil dibuat di: ' + $shortcutPath) -ForegroundColor Green"

echo.
echo =========================================================================
echo  [SELESAI] Server SADEWA sudah disetting AutoRun!
echo  Mulai sekarang, server akan langsung aktif saat komputer dinyalakan.
echo =========================================================================
echo.
pause
