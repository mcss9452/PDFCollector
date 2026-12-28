@echo off
setlocal EnableExtensions
title PDF Collector - Debug Console

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"
set "VENV_DIR=%LOCALAPPDATA%\PDFCollector\venv"

echo Running PDF Collector with visible console output...
echo Virtual environment: %VENV_DIR%
echo.

if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo [INFO] Virtual environment not found yet. Running install_setup.bat first...
    call "%SCRIPT_DIR%install_setup.bat" --from-launcher
    if errorlevel 1 (
        pause
        exit /b 1
    )
)

"%VENV_DIR%\Scripts\python.exe" "%SCRIPT_DIR%pdf_collector.py"
echo.
echo Process exited with code %errorlevel%.
pause
exit /b %errorlevel%
