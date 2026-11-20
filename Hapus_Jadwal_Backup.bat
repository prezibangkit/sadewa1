@echo off
title Hapus Jadwal Otomatis Backup SADEWA
color 0C

echo =========================================================================
echo    HAPUS JADWAL OTOMATIS BACKUP SADEWA (TASK SCHEDULER WINDOWS)
echo =========================================================================
echo.

set "TASK_NAME=SADEWA_AutoBackup_GoogleDrive"
echo [INFO] Menghapus task scheduler '%TASK_NAME%'...
echo.

schtasks /Delete /TN "%TASK_NAME%" /F

if %ERRORLEVEL% EQU 0 (
    echo.
    echo =========================================================================
    echo  [SUKSES] Jadwal backup otomatis telah dihapus dari Windows.
    echo =========================================================================
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "Unregister-ScheduledTask -TaskName '%TASK_NAME%' -Confirm:$false -ErrorAction SilentlyContinue;" ^
        "Write-Host '[SELESAI] Task scheduler berhasil dihentikan/dibersihkan.' -ForegroundColor Yellow"
)

echo.
pause
