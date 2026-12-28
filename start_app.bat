@echo off
setlocal EnableExtensions
title PDF Collector - Launcher

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"
set "VENV_DIR=%LOCALAPPDATA%\PDFCollector\venv"
set "MARKER_FILE=%VENV_DIR%\.setup_complete"

:: Catch running directly from inside an unextracted ZIP archive
if not exist "%SCRIPT_DIR%pdf_collector.py" (
    echo [ERROR] pdf_collector.py was not found next to start_app.bat!
    echo.
    echo Please EXTRACT the entire ZIP file to a normal folder first,
    echo then double-click start_app.bat from the extracted folder.
    echo.
    pause
    exit /b 1
)

:: First-run check: if venv or setup marker is missing, run setup automatically
set "NEED_SETUP=0"
if not exist "%VENV_DIR%\Scripts\python.exe" set "NEED_SETUP=1"
if not exist "%MARKER_FILE%" set "NEED_SETUP=1"

if "%NEED_SETUP%"=="1" (
    echo First startup detected. Running one-time installation...
    echo.
    call "%SCRIPT_DIR%install_setup.bat" --from-launcher
    if errorlevel 1 (
        echo.
        echo Setup did not finish cleanly. See the error above.
        pause
        exit /b 1
    )
)

:: Quick pre-flight health check (quietly checks pymupdf, pillow, and tkinter)
"%VENV_DIR%\Scripts\python.exe" "%SCRIPT_DIR%pdf_collector.py" --check >nul 2>&1
if errorlevel 1 (
    echo Environment check failed. Repairing dependencies automatically...
    echo.
    call "%SCRIPT_DIR%install_setup.bat" --from-launcher
    if errorlevel 1 (
        echo.
        echo Repair failed. See the error above.
        pause
        exit /b 1
    )
    "%VENV_DIR%\Scripts\python.exe" "%SCRIPT_DIR%pdf_collector.py" --check
    if errorlevel 1 (
        echo.
        echo [ERROR] PDF Collector still failed to initialize.
        echo Run debug_run.bat to inspect full diagnostic output.
        pause
        exit /b 1
    )
)

:: Launch GUI cleanly without leaving a console window open
if exist "%VENV_DIR%\Scripts\pythonw.exe" (
    start "" "%VENV_DIR%\Scripts\pythonw.exe" "%SCRIPT_DIR%pdf_collector.py"
) else (
    start "" "%VENV_DIR%\Scripts\python.exe" "%SCRIPT_DIR%pdf_collector.py" --hide-console
)
exit /b 0
