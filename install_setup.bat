@echo off
setlocal EnableExtensions
title PDF Collector - First-Time Installer

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"
set "VENV_ROOT=%LOCALAPPDATA%\PDFCollector"
set "VENV_DIR=%VENV_ROOT%\venv"
set "MARKER_FILE=%VENV_DIR%\.setup_complete"
set "FROM_LAUNCHER=%~1"

echo ============================================================
echo   PDF Collector - Automated Setup
echo ============================================================
echo.

if not exist "%SCRIPT_DIR%pdf_collector.py" (
    echo [ERROR] pdf_collector.py was not found next to install_setup.bat!
    echo Please EXTRACT the entire ZIP file first before running setup.
    echo.
    if /i not "%FROM_LAUNCHER%"=="--from-launcher" pause
    exit /b 1
)

:: 1. Locate a real Python 3.8+ installation with Tkinter support
set "PY_CMD="

where py >nul 2>&1
if errorlevel 1 goto :try_python
py -3 -c "import sys, tkinter; assert sys.version_info >= (3, 8)" >nul 2>&1
if errorlevel 1 goto :try_python
set "PY_CMD=py -3"
goto :python_found

:try_python
where python >nul 2>&1
if errorlevel 1 goto :try_python3
python -c "import sys, tkinter; assert sys.version_info >= (3, 8)" >nul 2>&1
if errorlevel 1 goto :try_python3
set "PY_CMD=python"
goto :python_found

:try_python3
where python3 >nul 2>&1
if errorlevel 1 goto :python_missing
python3 -c "import sys, tkinter; assert sys.version_info >= (3, 8)" >nul 2>&1
if errorlevel 1 goto :python_missing
set "PY_CMD=python3"
goto :python_found

:python_missing
echo [ERROR] A working Python 3.8+ installation (with Tkinter) was not found.
echo.
echo Please install 64-bit Python from: https://www.python.org/downloads/
echo During installation, make sure BOTH of these are checked:
echo   1. "Add python.exe to PATH"
echo   2. "tcl/tk and IDLE" (checked by default)
echo.
if /i not "%FROM_LAUNCHER%"=="--from-launcher" pause
exit /b 1

:python_found
echo [1/3] Using Python command: %PY_CMD%
%PY_CMD% -c "import sys, platform; print(sys.executable, '| Python', sys.version.split()[0], '|', platform.architecture()[0])"

if not exist "%VENV_ROOT%" mkdir "%VENV_ROOT%"

:: 2. Create or repair local virtual environment outside OneDrive
if exist "%VENV_DIR%\Scripts\python.exe" (
    "%VENV_DIR%\Scripts\python.exe" -m pip --version >nul 2>&1
    if errorlevel 1 (
        echo.
        echo Existing virtual environment looks damaged. Recreating cleanly...
        rmdir /s /q "%VENV_DIR%" >nul 2>&1
    )
)

if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo.
    echo [2/3] Creating local virtual environment at:
    echo       %VENV_DIR%
    %PY_CMD% -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo [ERROR] Failed to create Python virtual environment.
        if /i not "%FROM_LAUNCHER%"=="--from-launcher" pause
        exit /b 1
    )
) else (
    echo.
    echo [2/3] Verifying packages in %VENV_DIR% ...
)

"%VENV_DIR%\Scripts\python.exe" -m ensurepip --upgrade >nul 2>&1
"%VENV_DIR%\Scripts\python.exe" -m pip install --upgrade pip --quiet
echo Installing pymupdf and pillow...
"%VENV_DIR%\Scripts\python.exe" -m pip install --prefer-binary -r "%SCRIPT_DIR%requirements.txt"
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install required Python packages (pymupdf, pillow).
    echo Common causes:
    echo   - No internet connection or blocked PyPI access
    echo   - 32-bit Python installed instead of 64-bit Python
    echo   - Very new pre-release Python version without prebuilt PyMuPDF wheels
    echo.
    if /i not "%FROM_LAUNCHER%"=="--from-launcher" pause
    exit /b 1
)

:: Verify imports inside the venv right now
"%VENV_DIR%\Scripts\python.exe" "%SCRIPT_DIR%pdf_collector.py" --check
if errorlevel 1 (
    echo.
    echo [ERROR] Installed environment failed self-check.
    if /i not "%FROM_LAUNCHER%"=="--from-launcher" pause
    exit /b 1
)

:: 3. Install Windows Virtual Printer (elevates UAC only for printer registration)
echo.
echo [3/3] Registering Windows virtual printer "PDF Collector (Python)"...
echo       (Please click YES on the Windows Administrator prompt if shown.)
set "PRINTER_PS1=%SCRIPT_DIR%scripts\install_printer.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $q=[char]34; $p=Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -File ' + $q + $env:PRINTER_PS1 + $q); exit $p.ExitCode } catch { exit 1 }"
if errorlevel 1 (
    echo.
    echo [WARNING] Virtual printer registration was skipped or failed.
    echo           You can install it anytime inside the app via the banner or:
    echo           Virtual Printer ^> Install / Repair Virtual Printer
)

echo Installed on %DATE% %TIME% > "%MARKER_FILE%"

echo.
echo ============================================================
echo   Setup Complete!
echo ============================================================
echo.

if /i not "%FROM_LAUNCHER%"=="--from-launcher" (
    echo Launching PDF Collector now...
    if exist "%VENV_DIR%\Scripts\pythonw.exe" (
        start "" "%VENV_DIR%\Scripts\pythonw.exe" "%SCRIPT_DIR%pdf_collector.py"
    ) else (
        start "" "%VENV_DIR%\Scripts\python.exe" "%SCRIPT_DIR%pdf_collector.py" --hide-console
    )
    timeout /t 2 >nul
)
exit /b 0
