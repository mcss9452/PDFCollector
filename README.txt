PDF Collector v3.2 for Windows — Print-to-PDF Queue, Preview & Merger
Sole Lead Developer and Builder: Soham Samanta
=====================================================================

What's New in v3.2
------------------
- Added "Third-Party Licenses" button inside the About tab (and Help menu)
  with a themed scrollable license viewer, Copy All, and direct file opener
- Shipped THIRD_PARTY_LICENSES.txt covering PyMuPDF (GNU AGPLv3), Pillow
  (MIT-CMU), PyInstaller (GPLv2+ with Bootloader Exception), Python (PSF-2.0),
  and Tcl/Tk
- Updated build_exe.bat to embed THIRD_PARTY_LICENSES.txt into PDFCollector.exe
  and include it in dist\PDFCollector_Portable\

Open-Source / GitHub Distribution Note
--------------------------------------
Because PDF Collector uses the open-source GNU AGPLv3 edition of PyMuPDF,
publishing your full source repository on GitHub under the GNU AGPLv3 license
(with a top-level LICENSE file containing the GNU AGPLv3 text) keeps your
distribution—including GitHub Releases with PDFCollector.exe—compliant.

Quick Start (First Startup & Daily Use)
---------------------------------------
1. Extract this entire ZIP archive to a normal folder (e.g., C:\Tools\PDFCollector).
2. Double-click "start_app.bat".
   - On first startup it automatically creates .venv, installs PyMuPDF & Pillow,
     registers the Windows virtual printer "PDF Collector (Python)", and opens the app.
   - On every run after that, it opens the GUI directly.
3. If you ever want to see console diagnostics, run "debug_run.bat".

Building a Distributable .EXE
-----------------------------
1. Double-click "build_exe.bat".
2. Output files:
   - dist\PDFCollector.exe  (standalone single-file executable with embedded licenses)
   - dist\PDFCollector_Portable\  (ready-to-zip folder with EXE, THIRD_PARTY_LICENSES.txt,
     README.txt, and uninstall_printer.bat)
