@echo off
title Pasang Jadwal Otomatis Backup SADEWA (12:00 & 24:00) ke Google Drive
color 0B

echo =========================================================================
echo    PASANG JADWAL OTOMATIS BACKUP SADEWA (TASK SCHEDULER WINDOWS)
echo =========================================================================
echo.
echo  Program ini akan mendaftarkan jadwal otomatis di Windows Task Scheduler.
echo  Database + PDF ^& foto/gambar akan otomatis dibackup ke Google Drive
echo  setiap hari pukul 12:00 dan 00:00 (24:00), dengan rotasi overwrite
echo  otomatis setiap 1 minggu (7 hari) agar penyimpanan tetap hemat.
echo.
echo =========================================================================
echo.

set "DEFAULT_TIME_1=12:00"
set "DEFAULT_TIME_2=00:00"
set /p "SET_TIME_1= Jam backup pertama setiap hari (Format JJ:MM, default %DEFAULT_TIME_1%): "
if "%SET_TIME_1%"=="" set "SET_TIME_1=%DEFAULT_TIME_1%"

set /p "SET_TIME_2= Jam backup kedua setiap hari   (Format JJ:MM, default %DEFAULT_TIME_2% / 24:00): "
if "%SET_TIME_2%"=="" set "SET_TIME_2=%DEFAULT_TIME_2%"
if "%SET_TIME_2%"=="24:00" set "SET_TIME_2=00:00"

cd /d "%~dp0"
set "BAT_PATH=%~dp0Jalankan_Backup.bat"
set "TASK_NAME=SADEWA_AutoBackup_GoogleDrive"

echo.
echo [INFO] Mendaftarkan task scheduler '%TASK_NAME%' pada pukul %SET_TIME_1% dan %SET_TIME_2% setiap hari...
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$bat = '%BAT_PATH%';" ^
    "$workDir = '%~dp0'.TrimEnd('\');" ^
    "$arg = '/c \"\"' + $bat + '\" --silent\"';" ^
    "$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument $arg -WorkingDirectory $workDir;" ^
    "$t1 = New-ScheduledTaskTrigger -Daily -At '%SET_TIME_1%';" ^
    "$t2 = New-ScheduledTaskTrigger -Daily -At '%SET_TIME_2%';" ^
    "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable;" ^
    "Register-ScheduledTask -TaskName '%TASK_NAME%' -Action $action -Trigger @($t1, $t2) -Settings $settings -Force;"

if %ERRORLEVEL% EQU 0 (
    echo.
    echo =========================================================================
    echo  [SUKSES] Jadwal backup otomatis berhasil dipasang!
    echo  - Nama Task : %TASK_NAME%
    echo  - Waktu     : Setiap hari pukul %SET_TIME_1% dan %SET_TIME_2% (24:00)
    echo  - Rotasi    : Overwrite otomatis setiap 1 minggu (7 hari / 14 slot)
    echo  - Eksekusi  : Latar Belakang (Tanpa mengganggu tampilan layar)
    echo =========================================================================
) else (
    echo.
    echo [ERROR] Gagal mendaftarkan task scheduler. Mohon jalankan sebagai Administrator.
)

echo.
pause
