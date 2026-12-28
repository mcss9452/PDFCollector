@echo off
setlocal EnableExtensions
title PDF Collector - Uninstall Virtual Printer

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"
set "PRINTER_PS1=%SCRIPT_DIR%scripts\uninstall_printer.ps1"

echo Requesting Administrator privileges to remove virtual printer...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $q=[char]34; $p=Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -File ' + $q + $env:PRINTER_PS1 + $q); exit $p.ExitCode } catch { exit 1 }"

echo.
echo Done. Press any key to close.
pause >nul
exit /b 0
