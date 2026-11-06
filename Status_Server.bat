@echo off
title Status Server SADEWA
color 0E

echo =========================================================================
echo    STATUS SERVER SADEWA (ASRAMA BP3 CURUG)
echo =========================================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$conn = Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue;" ^
    "if ($conn) {" ^
    "   Write-Host '[AKTIF] Server SADEWA sedang BERJALAN di port 8000!' -ForegroundColor Green;" ^
    "   Write-Host ('   Mode Bind  : ' + $conn[0].LocalAddress + ':' + $conn[0].LocalPort);" ^
    "   Write-Host ('   PID Proses : ' + $conn[0].OwningProcess);" ^
    "   Write-Host '';" ^
    "   Write-Host '   Alamat Akses yang Dapat Dibuka:' -ForegroundColor Cyan;" ^
    "   $ips = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -notlike '*Loopback*' -and $_.IPAddress -notlike '169.254.*' };" ^
    "   foreach ($ip in $ips) { Write-Host ('   -> http://' + $ip.IPAddress + ':8000/  (' + $ip.InterfaceAlias + ')') -ForegroundColor Green };" ^
    "   Write-Host '   -> http://localhost:8000/  (Komputer Ini)' -ForegroundColor Green;" ^
    "   Write-Host ('   -> http://' + $env:COMPUTERNAME + ':8000/  (Nama Komputer)') -ForegroundColor Green;" ^
    "} else {" ^
    "   Write-Host '[MATI] Server SADEWA TIDAK AKTIF di port 8000.' -ForegroundColor Red;" ^
    "}"

echo.
echo =========================================================================
echo.
pause
