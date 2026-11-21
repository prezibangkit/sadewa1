@echo off
title Pasang Jadwal Otomatis Backup SADEWA ke Google Drive
color 0B

echo =========================================================================
echo    PASANG JADWAL OTOMATIS BACKUP SADEWA (TASK SCHEDULER WINDOWS)
echo =========================================================================
echo.
echo  Program ini akan mendaftarkan jadwal otomatis di Windows Task Scheduler.
echo  Database akan otomatis dibackup dan diunggah ke Google Drive setiap hari
echo  tanpa perlu menekan tombol apapun!
echo.
echo =========================================================================
echo.

set "DEFAULT_TIME=02:00"
set /p "SET_TIME= Ingin backup berjalan setiap jam berapa? (Format JJ:MM, default %DEFAULT_TIME%): "
if "%SET_TIME%"=="" set "SET_TIME=%DEFAULT_TIME%"

cd /d "%~dp0"
set "BAT_PATH=%~dp0Jalankan_Backup.bat"
set "TASK_NAME=SADEWA_AutoBackup_GoogleDrive"

echo.
echo [INFO] Mendaftarkan task scheduler '%TASK_NAME%' pada jam %SET_TIME% setiap hari...
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$bat = '%BAT_PATH%';" ^
    "$workDir = '%~dp0'.TrimEnd('\');" ^
    "$arg = '/c \"\"' + $bat + '\" --silent\"';" ^
    "$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument $arg -WorkingDirectory $workDir;" ^
    "$trigger = New-ScheduledTaskTrigger -Daily -At '%SET_TIME%';" ^
    "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable;" ^
    "Register-ScheduledTask -TaskName '%TASK_NAME%' -Action $action -Trigger $trigger -Settings $settings -Force;"

if %ERRORLEVEL% EQU 0 (
    echo.
    echo =========================================================================
    echo  [SUKSES] Jadwal backup otomatis berhasil dipasang!
    echo  - Nama Task : %TASK_NAME%
    echo  - Waktu     : Setiap hari pukul %SET_TIME%
    echo  - Eksekusi  : Latar Belakang (Tanpa mengganggu tampilan layar)
    echo =========================================================================
) else (
    echo.
    echo [ERROR] Gagal mendaftarkan task scheduler. Mohon jalankan sebagai Administrator.
)

echo.
pause
