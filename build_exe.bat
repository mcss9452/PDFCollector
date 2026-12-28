@echo off
setlocal EnableExtensions
title PDF Collector - Build Distributable EXE

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"
set "VENV_DIR=%LOCALAPPDATA%\PDFCollector\venv"

echo ============================================================
echo   PDF Collector - Standalone EXE Builder (PyInstaller)
echo ============================================================
echo.

if not exist "%SCRIPT_DIR%pdf_collector.py" (
    echo [ERROR] pdf_collector.py not found. Extract the ZIP archive first.
    pause
    exit /b 1
)

if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo Virtual environment not found. Running install_setup.bat first...
    call "%SCRIPT_DIR%install_setup.bat" --from-launcher
    if errorlevel 1 (
        echo [ERROR] Setup failed. Cannot build EXE.
        pause
        exit /b 1
    )
)

echo [1/3] Installing / verifying PyInstaller in %VENV_DIR% ...
"%VENV_DIR%\Scripts\python.exe" -m pip install --prefer-binary -r "%SCRIPT_DIR%requirements-build.txt"
if errorlevel 1 (
    echo [ERROR] Failed to install PyInstaller.
    pause
    exit /b 1
)

echo.
echo [2/3] Building single-file Windows executable (PDFCollector.exe)...
"%VENV_DIR%\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "PDFCollector" ^
    --icon "assets\app_icon.ico" ^
    --add-data "assets\app_icon.ico;assets" ^
    --add-data "THIRD_PARTY_LICENSES.txt;." ^
    --collect-all pymupdf ^
    --hidden-import PIL.ImageTk ^
    "pdf_collector.py"
if errorlevel 1 (
    echo.
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)

echo.
echo [3/3] Preparing clean distribution folder in dist\PDFCollector_Portable ...
set "DIST_PKG=%SCRIPT_DIR%dist\PDFCollector_Portable"
if exist "%DIST_PKG%" rmdir /s /q "%DIST_PKG%"
mkdir "%DIST_PKG%"

copy /y "%SCRIPT_DIR%dist\PDFCollector.exe" "%DIST_PKG%\PDFCollector.exe" >nul
copy /y "%SCRIPT_DIR%uninstall_printer.bat" "%DIST_PKG%\uninstall_printer.bat" >nul
copy /y "%SCRIPT_DIR%THIRD_PARTY_LICENSES.txt" "%DIST_PKG%\THIRD_PARTY_LICENSES.txt" >nul
if not exist "%DIST_PKG%\scripts" mkdir "%DIST_PKG%\scripts"
copy /y "%SCRIPT_DIR%scripts\install_printer.ps1" "%DIST_PKG%\scripts\install_printer.ps1" >nul
copy /y "%SCRIPT_DIR%scripts\uninstall_printer.ps1" "%DIST_PKG%\scripts\uninstall_printer.ps1" >nul

(
    echo PDF Collector - Portable Windows Distribution
    echo =============================================
    echo.
    echo How to use on any Windows 10/11 PC ^(no Python required^):
    echo.
    echo 1. Double-click PDFCollector.exe to launch the app.
    echo 2. On first run, click the "Install Virtual Printer Now" button
    echo    at the top of the window ^(accept the Windows Administrator prompt^).
    echo 3. Print from any app ^(Chrome, Word, Excel, Notepad^) and choose
    echo    "PDF Collector (Python)" as your printer.
    echo 4. Preview, reorder, rotate/delete pages, and merge into one PDF.
    echo.
    echo To remove the virtual printer later, either use the app's
    echo "Virtual Printer > Uninstall Virtual Printer" menu or run uninstall_printer.bat.
) > "%DIST_PKG%\README.txt"

echo.
echo ============================================================
echo   BUILD SUCCEEDED!
echo ============================================================
echo   Standalone EXE:      "%SCRIPT_DIR%dist\PDFCollector.exe"
echo   Shareable Package:   "%DIST_PKG%"
echo.
echo   You can distribute PDFCollector.exe by itself - it even has
echo   the Windows virtual printer installer and licenses built in!
echo ============================================================
echo.
pause
exit /b 0
