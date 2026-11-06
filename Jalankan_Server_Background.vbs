' =========================================================================
' SADEWA - Script AutoRun Background (Tanpa Jendela CMD)
' =========================================================================
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
strPath = fso.GetParentFolderName(WScript.ScriptFullName)

' Tunggu 5 detik saat booting agar koneksi jaringan & MariaDB siap
WScript.Sleep 5000

' Pindah ke direktori project dan jalankan server secara tersembunyi (0 = hidden)
WshShell.CurrentDirectory = strPath
WshShell.Run """" & strPath & "\Jalankan_Server.bat"" --silent", 0, False
