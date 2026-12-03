@echo off
rem Start the context management setup on Windows. A double-clicked .ps1 opens in Notepad, so this runs setup.ps1.
rem Arguments pass through, such as -Detect or -Answers <file> -Apply. Started without any, the window waits for a key
rem at the end so its last lines can be read.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set "setup_status=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %setup_status%
