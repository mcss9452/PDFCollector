from __future__ import annotations

import ctypes
import json
import os
import queue
import shutil
import socket
import sys
import tempfile
import threading
import traceback
import uuid
from datetime import datetime
from pathlib import Path

APP_NAME = "PDF Collector"
APP_VERSION = "3.2.1"
DEVELOPER_NAME = "Soham Samanta"
PRINTER_NAME = "PDF Collector (Python)"
PORT_NAME = "PDFCollector_TCP_9100"
HOST = "127.0.0.1"
PORT = 9100

QUEUE_DIR = Path.home() / "PDFCollectorQueue"
INDEX_FILE = QUEUE_DIR / "index.json"
SETTINGS_FILE = QUEUE_DIR / "settings.json"

THEMES = {
    "dark": {
        "bg": "#0b1220",
        "surface": "#131d31",
        "surface_alt": "#1a2842",
        "hover": "#233556",
        "border": "#1d304f",
        "border_accent": "#294673",
        "border_focus": "#3b82f6",
        "sash_bg": "#142238",
        "fg": "#f1f5f9",
        "fg_muted": "#94a3b8",
        "accent": "#2563eb",
        "accent_hover": "#1d4ed8",
        "accent_fg": "#ffffff",
        "canvas_bg": "#080e1a",
        "tree_bg": "#10192b",
        "tree_sel": "#1d4ed8",
        "banner_bg": "#2e1805",
        "banner_fg": "#fcd34d",
        "banner_border": "#78350f",
        "badge_bg": "#172d5e",
        "badge_fg": "#bfdbfe",
        "credit_fg": "#cbd5e1",
    },
    "light": {
        "bg": "#eef2f7",
        "surface": "#ffffff",
        "surface_alt": "#dde5f0",
        "hover": "#cbd5e1",
        "border": "#8aa0bc",
        "border_accent": "#5b7699",
        "border_focus": "#2563eb",
        "sash_bg": "#c7d3e3",
        "fg": "#0f172a",
        "fg_muted": "#475569",
        "accent": "#2563eb",
        "accent_hover": "#1d4ed8",
        "accent_fg": "#ffffff",
        "canvas_bg": "#1e293b",
        "tree_bg": "#ffffff",
        "tree_sel": "#2563eb",
        "banner_bg": "#fef3c7",
        "banner_fg": "#78350f",
        "banner_border": "#b45309",
        "badge_bg": "#dbeafe",
        "badge_fg": "#1e40af",
        "credit_fg": "#334155",
    },
}


def _fix_windows_venv_tcltk() -> None:
    """Fix common Windows venv issue where Tcl/Tk init.tcl cannot be located."""
    if os.name != "nt" or getattr(sys, "frozen", False):
        return
    tcl_root = Path(sys.base_prefix) / "tcl"
    if not tcl_root.is_dir():
        return
    if not os.environ.get("TCL_LIBRARY"):
        for cand in sorted(tcl_root.glob("tcl8.*"), reverse=True) + sorted(tcl_root.glob("tcl9.*"), reverse=True):
            if (cand / "init.tcl").exists():
                os.environ["TCL_LIBRARY"] = str(cand)
                break
    if not os.environ.get("TK_LIBRARY"):
        for cand in sorted(tcl_root.glob("tk8.*"), reverse=True) + sorted(tcl_root.glob("tk9.*"), reverse=True):
            if (cand / "tk.tcl").exists():
                os.environ["TK_LIBRARY"] = str(cand)
                break


def _show_fatal_error(title: str, message: str) -> None:
    """Log crash details and show a native Windows MessageBox even if Tkinter failed."""
    log_paths = []
    try:
        QUEUE_DIR.mkdir(parents=True, exist_ok=True)
        log_file = QUEUE_DIR / "startup_error.log"
        log_file.write_text(f"[{datetime.now().isoformat()}]\n{message}\n", encoding="utf-8")
        log_paths.append(str(log_file))
    except Exception:
        pass

    try:
        local_log = Path(__file__).resolve().parent / "startup_error.log"
        local_log.write_text(f"[{datetime.now().isoformat()}]\n{message}\n", encoding="utf-8")
        log_paths.append(str(local_log))
    except Exception:
        pass

    sys.stderr.write(f"\n=== {title} ===\n{message}\n")
    if os.name == "nt":
        suffix = f"\n\nLog saved to:\n{log_paths[0]}" if log_paths else ""
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                f"{message[:1800]}{suffix}",
                title,
                0x10,  # MB_ICONERROR
            )
        except Exception:
            pass


def _hide_own_console() -> None:
    """Hide the attached console window on Windows (used when launched via python.exe)."""
    if os.name != "nt":
        return
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:
        pass


def _hex_to_colorref(hex_color: str) -> int:
    """Convert #RRGGBB hex color to Win32 COLORREF (0x00BBGGRR)."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def _set_windows_titlebar_theme(root: tk.Tk, dark: bool, border_hex: str | None = None) -> None:
    """Apply Windows 10/11 native dark/light title bar and dark-accented window border via DWM API."""
    if os.name != "nt":
        return
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd:
            hwnd = root.winfo_id()
        value = ctypes.c_int(1 if dark else 0)
        dwmapi = ctypes.windll.dwmapi
        # Attribute 20 works on Windows 10 20H1+ and Windows 11; 19 is older Win10 fallback
        res = dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        if res != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(value), ctypes.sizeof(value))
        # Windows 11 DWMWA_BORDER_COLOR (34) for dark accented outer window edge
        if border_hex:
            cref = ctypes.c_uint32(_hex_to_colorref(border_hex))
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(cref), ctypes.sizeof(cref))
    except Exception:
        pass


def _maybe_relaunch_in_venv() -> None:
    """If launched directly with global Python (e.g. double-clicking pdf_collector.py),
    transparently switch to the installed PDFCollector virtual environment."""
    if os.name != "nt" or getattr(sys, "frozen", False):
        return
    if "--check" in sys.argv or "--no-relaunch" in sys.argv:
        return
    # Already inside a virtual environment?
    if getattr(sys, "prefix", "") != getattr(sys, "base_prefix", ""):
        return

    candidates = []
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "PDFCollector" / "venv" / "Scripts")
    candidates.append(Path(__file__).resolve().parent / ".venv" / "Scripts")

    for scripts_dir in candidates:
        py_exe = scripts_dir / "pythonw.exe"
        if not py_exe.exists():
            py_exe = scripts_dir / "python.exe"
        if py_exe.exists():
            import subprocess
            subprocess.Popen([str(py_exe), str(Path(__file__).resolve()), "--no-relaunch", *sys.argv[1:]])
            sys.exit(0)


_maybe_relaunch_in_venv()
_fix_windows_venv_tcltk()

_IS_CHECK_MODE = "--check" in sys.argv

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk
except Exception:
    msg = (
        "Failed to load Python's Tkinter GUI library.\n"
        f"Python: {sys.executable} ({sys.version.split()[0]})\n"
        "Reinstall Python from python.org and ensure 'tcl/tk and IDLE' is checked.\n\n"
        f"Details:\n{traceback.format_exc()}"
    )
    if _IS_CHECK_MODE:
        sys.stderr.write(msg + "\n")
    else:
        _show_fatal_error(f"{APP_NAME} — Tkinter Error", msg)
    sys.exit(1)

try:
    try:
        import pymupdf
    except ImportError:
        import fitz as pymupdf
    from PIL import Image, ImageTk
except Exception:
    msg = (
        "Required packages (pymupdf, pillow) failed to import.\n"
        f"Python: {sys.executable} ({sys.version.split()[0]})\n"
        "Please launch the app using start_app.bat (or run install_setup.bat to install/repair dependencies).\n\n"
        f"Details:\n{traceback.format_exc()}"
    )
    if _IS_CHECK_MODE:
        sys.stderr.write(msg + "\n")
    else:
        _show_fatal_error(f"{APP_NAME} — Missing Dependency", msg)
    sys.exit(1)


def resource_path(relative_path: str) -> Path:
    """Resolve resource paths for both normal Python runs and PyInstaller EXEs."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative_path


def is_virtual_printer_installed(printer_name: str = PRINTER_NAME) -> bool:
    """Check via Win32 spooler API whether the virtual printer exists."""
    if os.name != "nt":
        return False
    try:
        winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)
        winspool.OpenPrinterW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        winspool.OpenPrinterW.restype = ctypes.c_bool
        winspool.ClosePrinter.argtypes = [ctypes.c_void_p]
        winspool.ClosePrinter.restype = ctypes.c_bool

        handle = ctypes.c_void_p()
        ok = winspool.OpenPrinterW(printer_name, ctypes.byref(handle), None)
        if ok:
            winspool.ClosePrinter(handle)
            return True
        return False
    except Exception:
        return False


def _run_elevated_powershell(ps_script_body: str) -> bool:
    """Write a temporary PowerShell script and launch it with Windows UAC elevation."""
    if os.name != "nt":
        messagebox.showinfo(APP_NAME, "Virtual printer installation is only supported on Windows.")
        return False

    tmp_ps1 = Path(tempfile.gettempdir()) / f"pdfcollector_{uuid.uuid4().hex[:8]}.ps1"
    cleanup = "\nRemove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue\n"
    tmp_ps1.write_text(ps_script_body + cleanup, encoding="utf-8")

    params = f'-NoProfile -ExecutionPolicy Bypass -File "{tmp_ps1}"'
    res = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        "powershell.exe",
        params,
        None,
        1,  # SW_SHOWNORMAL
    )
    return res > 32


INSTALL_PRINTER_PS1 = f"""$ErrorActionPreference = 'Stop'
$PrinterName = '{PRINTER_NAME}'
$PortName    = '{PORT_NAME}'
$PortNumber  = {PORT}

Write-Host "Installing Windows virtual printer '$PrinterName'..." -ForegroundColor Cyan

$spooler = Get-Service -Name Spooler -ErrorAction SilentlyContinue
if ($spooler -and $spooler.Status -ne 'Running') {{
    Start-Service -Name Spooler
}}

$Driver = Get-PrinterDriver -Name '*Print*PDF*' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $Driver) {{
    Write-Host "ERROR: 'Microsoft Print To PDF' driver was not found." -ForegroundColor Red
    Write-Host "Enable it in Windows Features -> 'Microsoft Print to PDF', then try again."
    Read-Host "Press Enter to close"
    exit 1
}}

if (-not (Get-PrinterPort -Name $PortName -ErrorAction SilentlyContinue)) {{
    Add-PrinterPort -Name $PortName -PrinterHostAddress '127.0.0.1' -PortNumber $PortNumber
    Write-Host "Created TCP/IP port: $PortName (127.0.0.1:$PortNumber)" -ForegroundColor Green
}} else {{
    Write-Host "TCP/IP port '$PortName' already exists."
}}

if (-not (Get-Printer -Name $PrinterName -ErrorAction SilentlyContinue)) {{
    Add-Printer -Name $PrinterName -DriverName $Driver.Name -PortName $PortName
    Write-Host "Installed virtual printer: '$PrinterName'" -ForegroundColor Green
}} else {{
    Write-Host "Virtual printer '$PrinterName' is already installed." -ForegroundColor Green
}}

Start-Sleep -Seconds 2
"""

UNINSTALL_PRINTER_PS1 = f"""$PrinterName = '{PRINTER_NAME}'
$PortName    = '{PORT_NAME}'

Write-Host "Removing Windows virtual printer '$PrinterName'..." -ForegroundColor Yellow

if (Get-Printer -Name $PrinterName -ErrorAction SilentlyContinue) {{
    Remove-Printer -Name $PrinterName -ErrorAction SilentlyContinue
    Write-Host "Removed printer '$PrinterName'." -ForegroundColor Green
}}
Start-Sleep -Seconds 1
if (Get-PrinterPort -Name $PortName -ErrorAction SilentlyContinue) {{
    Remove-PrinterPort -Name $PortName -ErrorAction SilentlyContinue
    Write-Host "Removed port '$PortName'." -ForegroundColor Green
}}

Start-Sleep -Seconds 2
"""


class PDFCollectorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"{APP_NAME} v{APP_VERSION} — Print Queue & PDF Merger")
        self.root.geometry("1220x780")
        self.root.minsize(980, 620)

        icon_file = resource_path("assets/app_icon.ico")
        if icon_file.exists():
            try:
                self.root.iconbitmap(default=str(icon_file))
            except Exception:
                pass

        QUEUE_DIR.mkdir(parents=True, exist_ok=True)

        self.settings = self._load_settings()
        self.theme_name: str = self.settings.get("theme", "dark")
        if self.theme_name not in THEMES:
            self.theme_name = "dark"

        self.jobs: list[dict] = []
        self.incoming_queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()

        # UI state variables
        self.preview_mode = tk.StringVar(value="selected")  # "selected" | "merged"
        self.clear_after_merge = tk.BooleanVar(value=False)
        self.add_bookmarks = tk.BooleanVar(value=True)
        self.bring_to_front = tk.BooleanVar(value=True)
        self.dark_mode_var = tk.BooleanVar(value=(self.theme_name == "dark"))
        self.current_page_idx = 0
        self.zoom_mode = "fit"  # "fit" | "manual"
        self.zoom_scale = 1.25
        self._current_photo = None
        self._about_icon_photo = None
        self._banner_visible = False

        self.style = ttk.Style(self.root)
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        self._build_menu()
        self._build_ui()
        self._apply_theme(self.theme_name)
        self._bind_shortcuts()
        self._load_persisted_jobs()
        self._update_printer_status()
        self._start_print_server()

        self.root.after(150, self._poll_incoming)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------- SETTINGS
    def _load_settings(self) -> dict:
        if SETTINGS_FILE.exists():
            try:
                data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {"theme": "dark"}

    def _save_settings(self) -> None:
        try:
            self.settings["theme"] = self.theme_name
            SETTINGS_FILE.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        except Exception:
            pass

    # ------------------------------------------------------------------ MENU
    def _build_menu(self):
        self.menubar = tk.Menu(self.root)

        self.file_menu = tk.Menu(self.menubar, tearoff=0)
        self.file_menu.add_command(label="Add Existing PDF(s)...", command=self._add_external_pdf, accelerator="Ctrl+O")
        self.file_menu.add_command(label="Merge Checked Jobs & Save...", command=self._merge_and_save, accelerator="Ctrl+S")
        self.file_menu.add_command(label="Save Selected Job As...", command=self._save_selected_job)
        self.file_menu.add_separator()
        self.file_menu.add_command(label="Open Queue Storage Folder", command=self._open_queue_folder)
        self.file_menu.add_separator()
        self.file_menu.add_command(label="Exit", command=self._on_close)
        self.menubar.add_cascade(label="File", menu=self.file_menu)

        self.view_menu = tk.Menu(self.menubar, tearoff=0)
        self.view_menu.add_checkbutton(
            label="Dark Mode",
            variable=self.dark_mode_var,
            command=self._toggle_theme_from_menu,
            accelerator="Ctrl+D",
        )
        self.menubar.add_cascade(label="View", menu=self.view_menu)

        self.printer_menu = tk.Menu(self.menubar, tearoff=0)
        self.printer_menu.add_command(label="Install / Repair Virtual Printer...", command=self._install_virtual_printer)
        self.printer_menu.add_command(label="Uninstall Virtual Printer...", command=self._uninstall_virtual_printer)
        self.printer_menu.add_separator()
        self.printer_menu.add_command(label="Refresh Printer Status", command=self._update_printer_status)
        self.printer_menu.add_command(label="Send Local Self-Test Job", command=self._send_self_test_job)
        self.menubar.add_cascade(label="Virtual Printer", menu=self.printer_menu)

        self.help_menu = tk.Menu(self.menubar, tearoff=0)
        self.help_menu.add_command(label="How to Use", command=self._show_help)
        self.help_menu.add_command(label=f"About {APP_NAME}", command=self._open_about_tab)
        self.help_menu.add_command(label="Third-Party Licenses...", command=self._show_third_party_licenses)
        self.menubar.add_cascade(label="Help", menu=self.help_menu)

        self.root.config(menu=self.menubar)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        # Top printer-missing alert banner (hidden automatically when installed)
        self.banner_frame = tk.Frame(self.root, bd=0, relief=tk.FLAT, highlightthickness=1)
        self.banner_label = tk.Label(
            self.banner_frame,
            text=f"Windows virtual printer '{PRINTER_NAME}' is not installed yet.",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=6,
        )
        self.banner_label.pack(side=tk.LEFT)
        ttk.Button(
            self.banner_frame,
            text="Install Virtual Printer Now",
            command=self._install_virtual_printer,
        ).pack(side=tk.RIGHT, padx=8, pady=4)

        # Compact Top Header Bar (App title + Theme Toggle)
        self.top_bar = ttk.Frame(self.root)
        self.top_bar.pack(fill=tk.X, padx=10, pady=(8, 2))

        title_left = ttk.Frame(self.top_bar)
        title_left.pack(side=tk.LEFT)
        ttk.Label(title_left, text=APP_NAME, font=("Segoe UI", 12, "bold")).pack(side=tk.LEFT)
        self.version_pill = tk.Label(
            title_left,
            text=f"v{APP_VERSION}",
            font=("Segoe UI", 8, "bold"),
            padx=7,
            pady=1,
            bd=0,
            relief=tk.FLAT,
            highlightthickness=1,
        )
        self.version_pill.pack(side=tk.LEFT, padx=(8, 0))

        self.theme_btn = ttk.Button(
            self.top_bar,
            text="☀ Light Mode",
            command=self._toggle_theme,
        )
        self.theme_btn.pack(side=tk.RIGHT)

        # Main Tabbed Container
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=(4, 4))

        self.workspace_tab = ttk.Frame(self.notebook)
        self.about_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.workspace_tab, text="  Print Queue & Merger  ")
        self.notebook.add(self.about_tab, text="  About  ")

        self._build_workspace_tab()
        self._build_about_tab()

        # ==================== BOTTOM STATUS BAR ====================
        self.status_sep = tk.Frame(self.root, height=1, bd=0, highlightthickness=0)
        self.status_sep.pack(fill=tk.X, padx=10, pady=(2, 0))

        self.status_frame = ttk.Frame(self.root)
        self.status_frame.pack(fill=tk.X, padx=10, pady=(4, 7))
        self.status_frame.columnconfigure(0, weight=1)
        self.status_frame.columnconfigure(1, weight=0)
        self.status_frame.columnconfigure(2, weight=1)

        left_status = ttk.Frame(self.status_frame)
        left_status.grid(row=0, column=0, sticky="w")
        self.server_status_var = tk.StringVar(value="Starting virtual printer listener...")
        self.printer_status_var = tk.StringVar(value="")
        ttk.Label(left_status, textvariable=self.server_status_var, style="Muted.TLabel").pack(side=tk.LEFT)
        ttk.Label(left_status, text="  |  ", style="Muted.TLabel").pack(side=tk.LEFT)
        ttk.Label(left_status, textvariable=self.printer_status_var, style="Muted.TLabel").pack(side=tk.LEFT)

        self.footer_credit_label = ttk.Label(
            self.status_frame,
            text=f"Built by {DEVELOPER_NAME}",
            style="Credit.TLabel",
            anchor=tk.CENTER,
        )
        self.footer_credit_label.grid(row=0, column=1, padx=16)

        self.summary_var = tk.StringVar(value="0 jobs queued")
        ttk.Label(
            self.status_frame,
            textvariable=self.summary_var,
            style="Muted.TLabel",
            anchor=tk.E,
        ).grid(row=0, column=2, sticky="e")

    def _build_workspace_tab(self):
        self.main_paned = ttk.PanedWindow(self.workspace_tab, orient=tk.HORIZONTAL)
        paned = self.main_paned
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # ==================== LEFT PANE: PRINT QUEUE ====================
        left_frame = ttk.Frame(paned, width=460)
        paned.add(left_frame, weight=2)

        header = ttk.Frame(left_frame)
        header.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(header, text="Captured Print Jobs", font=("Segoe UI", 11, "bold")).pack(
            side=tk.LEFT
        )
        ttk.Button(header, text="+ Add PDF", command=self._add_external_pdf).pack(side=tk.RIGHT)

        self.tree_wrap = tk.Frame(left_frame, bd=0, relief=tk.FLAT, highlightthickness=1)
        tree_wrap = self.tree_wrap
        tree_wrap.pack(fill=tk.BOTH, expand=True)

        columns = ("inc", "title", "pages", "time")
        self.tree = ttk.Treeview(
            tree_wrap, columns=columns, show="headings", selectmode="browse"
        )
        self.tree.heading("inc", text="Use")
        self.tree.heading("title", text="Job Name")
        self.tree.heading("pages", text="Pages")
        self.tree.heading("time", text="Captured")

        self.tree.column("inc", width=44, anchor=tk.CENTER, stretch=False)
        self.tree.column("title", width=215, anchor=tk.W)
        self.tree.column("pages", width=54, anchor=tk.CENTER, stretch=False)
        self.tree.column("time", width=92, anchor=tk.CENTER, stretch=False)

        y_scroll = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=y_scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        y_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<Double-1>", lambda _e: self._rename_selected())
        self.tree.bind("<space>", lambda _e: self._toggle_selected())

        # Reorder & manage buttons
        btn_row1 = ttk.Frame(left_frame)
        btn_row1.pack(fill=tk.X, pady=(6, 3))
        ttk.Button(btn_row1, text="▲ Up", command=lambda: self._move_selected(-1)).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 2)
        )
        ttk.Button(btn_row1, text="▼ Down", command=lambda: self._move_selected(1)).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=2
        )
        ttk.Button(btn_row1, text="Toggle Use", command=self._toggle_selected).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=2
        )
        ttk.Button(btn_row1, text="Rename", command=self._rename_selected).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(2, 0)
        )

        btn_row2 = ttk.Frame(left_frame)
        btn_row2.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(btn_row2, text="Select All", command=lambda: self._set_all_included(True)).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 2)
        )
        ttk.Button(btn_row2, text="Select None", command=lambda: self._set_all_included(False)).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=2
        )
        ttk.Button(btn_row2, text="Remove", command=self._delete_selected).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=2
        )
        ttk.Button(btn_row2, text="Clear All", command=self._clear_all).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(2, 0)
        )

        self.left_sep = tk.Frame(left_frame, height=1, bd=0, highlightthickness=0)
        self.left_sep.pack(fill=tk.X, pady=6)

        # Merge Options
        ttk.Checkbutton(
            left_frame,
            text="Add PDF bookmarks for each merged job",
            variable=self.add_bookmarks,
        ).pack(anchor=tk.W, pady=(2, 1))
        ttk.Checkbutton(
            left_frame,
            text="Remove merged jobs from queue after saving",
            variable=self.clear_after_merge,
        ).pack(anchor=tk.W, pady=(1, 1))
        ttk.Checkbutton(
            left_frame,
            text="Bring app to front when a new print job arrives",
            variable=self.bring_to_front,
        ).pack(anchor=tk.W, pady=(1, 8))

        self.merge_btn = ttk.Button(
            left_frame,
            text="Merge Checked Jobs & Save PDF...",
            style="Accent.TButton",
            command=self._merge_and_save,
        )
        self.merge_btn.pack(fill=tk.X, ipady=6)

        # ==================== RIGHT PANE: LIVE PREVIEW ====================
        right_frame = ttk.Frame(paned)
        paned.add(right_frame, weight=3)

        toolbar = ttk.Frame(right_frame)
        toolbar.pack(fill=tk.X, pady=(0, 6))

        ttk.Radiobutton(
            toolbar,
            text="Selected Job",
            variable=self.preview_mode,
            value="selected",
            command=self._on_mode_change,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Radiobutton(
            toolbar,
            text="Merged Output Preview",
            variable=self.preview_mode,
            value="merged",
            command=self._on_mode_change,
        ).pack(side=tk.LEFT, padx=(0, 12))

        # Zoom controls (right-aligned)
        ttk.Button(toolbar, text="+", width=3, command=self._zoom_in).pack(side=tk.RIGHT)
        ttk.Button(toolbar, text="Fit", width=4, command=self._zoom_fit).pack(
            side=tk.RIGHT, padx=2
        )
        ttk.Button(toolbar, text="-", width=3, command=self._zoom_out).pack(side=tk.RIGHT)

        # Page edit controls
        ttk.Button(
            toolbar, text="Delete Page", command=self._delete_current_page
        ).pack(side=tk.RIGHT, padx=(0, 8))
        ttk.Button(
            toolbar, text="Rotate 90°", command=self._rotate_current_page
        ).pack(side=tk.RIGHT, padx=(0, 4))

        # Page navigation bar
        nav_bar = ttk.Frame(right_frame)
        nav_bar.pack(fill=tk.X, pady=(0, 6))
        ttk.Button(nav_bar, text="◀ Prev", command=lambda: self._step_page(-1)).pack(
            side=tk.LEFT
        )
        self.page_info_label = ttk.Label(
            nav_bar, text="No document selected", anchor=tk.CENTER
        )
        self.page_info_label.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=8)
        ttk.Button(nav_bar, text="Next ▶", command=lambda: self._step_page(1)).pack(
            side=tk.RIGHT
        )

        # Scrollable Preview Canvas
        canvas_wrap = ttk.Frame(right_frame)
        canvas_wrap.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(canvas_wrap, bd=0, relief=tk.FLAT, highlightthickness=1)
        c_vscroll = ttk.Scrollbar(canvas_wrap, orient=tk.VERTICAL, command=self.canvas.yview)
        c_hscroll = ttk.Scrollbar(canvas_wrap, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=c_vscroll.set, xscrollcommand=c_hscroll.set)

        self.canvas.grid(row=0, column=0, sticky="nsew")
        c_vscroll.grid(row=0, column=1, sticky="ns")
        c_hscroll.grid(row=1, column=0, sticky="ew")
        canvas_wrap.rowconfigure(0, weight=1)
        canvas_wrap.columnconfigure(0, weight=1)

        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind("<Configure>", self._on_canvas_resize)

    def _build_about_tab(self):
        # Centered sleek About Card
        outer = ttk.Frame(self.about_tab)
        outer.pack(fill=tk.BOTH, expand=True, padx=24, pady=24)

        self.about_card = tk.Frame(outer, bd=0, relief=tk.FLAT, highlightthickness=1, padx=36, pady=30)
        self.about_card.place(relx=0.5, rely=0.48, anchor=tk.CENTER, relwidth=0.76, width=0)

        # Header row: icon + App Name + Version
        header_row = tk.Frame(self.about_card)
        header_row.pack(fill=tk.X, pady=(0, 14))
        self.about_header_row = header_row

        icon_file = resource_path("assets/app_icon.ico")
        if icon_file.exists():
            try:
                pil_icon = Image.open(icon_file).convert("RGBA").resize((64, 64), Image.LANCZOS)
                self._about_icon_photo = ImageTk.PhotoImage(pil_icon)
                self.about_icon_label = tk.Label(header_row, image=self._about_icon_photo)
                self.about_icon_label.pack(side=tk.LEFT, padx=(0, 16))
            except Exception:
                self.about_icon_label = None
        else:
            self.about_icon_label = None

        title_stack = tk.Frame(header_row)
        title_stack.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.about_title_stack = title_stack

        self.about_app_name = tk.Label(
            title_stack,
            text=f"{APP_NAME}",
            font=("Segoe UI", 22, "bold"),
            anchor=tk.W,
        )
        self.about_app_name.pack(fill=tk.X)

        self.about_subtitle = tk.Label(
            title_stack,
            text=f"Version {APP_VERSION}  •  Windows Virtual Print-to-PDF Queue & Merger",
            font=("Segoe UI", 10),
            anchor=tk.W,
        )
        self.about_subtitle.pack(fill=tk.X, pady=(2, 0))

        # Developer Credit Highlight Strip
        self.about_dev_box = tk.Frame(self.about_card, bd=0, relief=tk.FLAT, highlightthickness=1, padx=16, pady=12)
        self.about_dev_box.pack(fill=tk.X, pady=(6, 18))

        self.about_dev_label = tk.Label(
            self.about_dev_box,
            text=f"Sole Lead Developer and Builder: {DEVELOPER_NAME}",
            font=("Segoe UI", 12, "bold"),
            anchor=tk.W,
        )
        self.about_dev_label.pack(fill=tk.X)

        # Function Description in clear sentences
        self.about_section_heading = tk.Label(
            self.about_card,
            text="What This App Does",
            font=("Segoe UI", 11, "bold"),
            anchor=tk.W,
        )
        self.about_section_heading.pack(fill=tk.X, pady=(0, 8))

        function_text = (
            f"{APP_NAME} is a Windows virtual Print-to-PDF utility designed to capture print jobs "
            f"from any application—such as web browsers, Word, Excel, or Notepad—and stream them "
            f"directly into an interactive desktop workspace without interrupting you with repeated "
            f"\"Save As\" prompts.\n\n"
            f"Every printed document is automatically stored in a persistent local queue where you can "
            f"inspect individual pages or switch to a live merged-output preview before saving. "
            f"You can reorder jobs, rename entries, import existing PDFs from disk, rotate sideways pages, "
            f"and delete unwanted blank pages in seconds.\n\n"
            f"When your queue is ready, {APP_NAME} combines all selected jobs into one clean, "
            f"compressed PDF file complete with optional automatic bookmarks for each printed document."
        )
        self.about_desc_label = tk.Label(
            self.about_card,
            text=function_text,
            font=("Segoe UI", 10),
            justify=tk.LEFT,
            anchor=tk.W,
            wraplength=680,
        )
        self.about_desc_label.pack(fill=tk.X, pady=(0, 18))

        # Technical info footer inside the About card
        self.about_meta_label = tk.Label(
            self.about_card,
            text=(
                f"Virtual Printer: {PRINTER_NAME}    |    "
                f"Local Listener: {HOST}:{PORT}\n"
                f"Queue Storage: {QUEUE_DIR}"
            ),
            font=("Segoe UI", 9),
            justify=tk.LEFT,
            anchor=tk.W,
        )
        self.about_meta_label.pack(fill=tk.X, pady=(0, 16))

        # Action row inside the About card (Third-Party Licenses button)
        self.about_actions_row = tk.Frame(self.about_card)
        self.about_actions_row.pack(fill=tk.X)

        self.licenses_btn = ttk.Button(
            self.about_actions_row,
            text="Third-Party Licenses",
            command=self._show_third_party_licenses,
        )
        self.licenses_btn.pack(side=tk.LEFT)

        self.about_oss_note = tk.Label(
            self.about_actions_row,
            text="Open-Source Distribution (GitHub / GNU AGPLv3)",
            font=("Segoe UI", 9),
            anchor=tk.E,
        )
        self.about_oss_note.pack(side=tk.RIGHT)

        self.about_card.bind("<Configure>", self._on_about_card_resize)

    def _on_about_card_resize(self, event):
        wrap = max(360, event.width - 76)
        self.about_desc_label.configure(wraplength=wrap)

    # ------------------------------------------------------------- THEMING
    def _toggle_theme(self):
        new_theme = "light" if self.theme_name == "dark" else "dark"
        self._apply_theme(new_theme)

    def _toggle_theme_from_menu(self):
        new_theme = "dark" if self.dark_mode_var.get() else "light"
        self._apply_theme(new_theme)

    def _apply_theme(self, theme_name: str):
        self.theme_name = theme_name if theme_name in THEMES else "dark"
        is_dark = self.theme_name == "dark"
        self.dark_mode_var.set(is_dark)
        self._save_settings()

        p = THEMES[self.theme_name]
        s = self.style

        self.root.configure(bg=p["bg"])

        # Root defaults: override clam's default white lightcolor globally
        s.configure(
            ".",
            background=p["bg"],
            foreground=p["fg"],
            bordercolor=p["border"],
            lightcolor=p["border"],
            darkcolor=p["border"],
            focuscolor=p["border_accent"],
            troughcolor=p["bg"],
            font=("Segoe UI", 9),
        )
        s.configure("TFrame", background=p["bg"], bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"])
        s.configure("TPanedwindow", background=p["bg"])
        s.configure(
            "Sash",
            background=p["sash_bg"],
            bordercolor=p["border_accent"],
            lightcolor=p["border_accent"],
            darkcolor=p["border"],
            sashthickness=6,
            gripcount=0,
        )
        s.configure("TLabel", background=p["bg"], foreground=p["fg"])
        s.configure("Muted.TLabel", background=p["bg"], foreground=p["fg_muted"], font=("Segoe UI", 9))
        s.configure("Credit.TLabel", background=p["bg"], foreground=p["credit_fg"], font=("Segoe UI", 9, "bold"))
        s.configure("TSeparator", background=p["border_accent"])

        # Standard buttons with crisp darker accented borders (no white bevels)
        s.configure(
            "TButton",
            background=p["surface_alt"],
            foreground=p["fg"],
            bordercolor=p["border_accent"],
            lightcolor=p["border_accent"],
            darkcolor=p["border"],
            focuscolor=p["border_accent"],
            borderwidth=1,
            padding=(8, 4),
            relief="solid",
        )
        s.map(
            "TButton",
            background=[("active", p["hover"]), ("pressed", p["surface"])],
            bordercolor=[("active", p["border_focus"]), ("pressed", p["border_focus"])],
            lightcolor=[("active", p["border_focus"]), ("pressed", p["border_focus"])],
            darkcolor=[("active", p["border_accent"]), ("pressed", p["border_accent"])],
            foreground=[("disabled", p["fg_muted"])],
        )

        # Primary accent button (Merge & Save)
        s.configure(
            "Accent.TButton",
            background=p["accent"],
            foreground=p["accent_fg"],
            bordercolor=p["accent_hover"],
            lightcolor=p["accent_hover"],
            darkcolor=p["accent_hover"],
            focuscolor=p["accent_fg"],
            borderwidth=1,
            relief="solid",
            font=("Segoe UI", 10, "bold"),
            padding=(10, 6),
        )
        s.map(
            "Accent.TButton",
            background=[("active", p["accent_hover"]), ("pressed", p["accent_hover"])],
            bordercolor=[("active", p["border_focus"]), ("pressed", p["border_focus"])],
            lightcolor=[("active", p["border_focus"]), ("pressed", p["border_focus"])],
            foreground=[("active", p["accent_fg"])],
        )

        # Checkbuttons & Radiobuttons (dark accented indicator borders, no white outlines)
        s.configure(
            "TCheckbutton",
            background=p["bg"],
            foreground=p["fg"],
            indicatorcolor=p["surface"],
            indicatorbackground=p["surface"],
            bordercolor=p["border_accent"],
            lightcolor=p["border_accent"],
            darkcolor=p["border"],
            focuscolor=p["bg"],
        )
        s.map(
            "TCheckbutton",
            background=[("active", p["bg"])],
            indicatorcolor=[("selected", p["accent"]), ("active", p["hover"])],
            bordercolor=[("active", p["border_focus"]), ("selected", p["border_focus"])],
        )
        s.configure(
            "TRadiobutton",
            background=p["bg"],
            foreground=p["fg"],
            indicatorcolor=p["surface"],
            indicatorbackground=p["surface"],
            bordercolor=p["border_accent"],
            lightcolor=p["border_accent"],
            darkcolor=p["border"],
            focuscolor=p["bg"],
        )
        s.map(
            "TRadiobutton",
            background=[("active", p["bg"])],
            indicatorcolor=[("selected", p["accent"]), ("active", p["hover"])],
            bordercolor=[("active", p["border_focus"]), ("selected", p["border_focus"])],
        )

        # Notebook & Tabs — completely eliminates clam's default white border & bevel
        s.configure(
            "TNotebook",
            background=p["bg"],
            bordercolor=p["border_accent"],
            lightcolor=p["border_accent"],
            darkcolor=p["border"],
            borderwidth=1,
            tabmargins=[2, 4, 2, 0],
        )
        s.configure(
            "TNotebook.Tab",
            background=p["surface_alt"],
            foreground=p["fg_muted"],
            bordercolor=p["border"],
            lightcolor=p["border"],
            darkcolor=p["border"],
            focuscolor=p["bg"],
            borderwidth=1,
            padding=(14, 6),
            font=("Segoe UI", 9, "bold"),
        )
        s.map(
            "TNotebook.Tab",
            background=[("selected", p["bg"]), ("active", p["hover"])],
            foreground=[("selected", p["fg"]), ("active", p["fg"])],
            bordercolor=[("selected", p["border_accent"]), ("active", p["border_accent"])],
            lightcolor=[("selected", p["border_accent"]), ("active", p["border_accent"])],
            darkcolor=[("selected", p["border_accent"]), ("active", p["border"])],
        )

        # Treeview — strip clam's built-in 3D border and use clean 1px dark-accented wrapper frame
        try:
            s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        except tk.TclError:
            pass
        s.configure(
            "Treeview",
            background=p["tree_bg"],
            fieldbackground=p["tree_bg"],
            foreground=p["fg"],
            bordercolor=p["border_accent"],
            lightcolor=p["tree_bg"],
            darkcolor=p["tree_bg"],
            borderwidth=0,
            relief="flat",
            rowheight=26,
        )
        s.map(
            "Treeview",
            background=[("selected", p["tree_sel"])],
            foreground=[("selected", "#ffffff")],
        )
        s.configure(
            "Treeview.Heading",
            background=p["surface_alt"],
            foreground=p["fg"],
            bordercolor=p["border_accent"],
            lightcolor=p["border_accent"],
            darkcolor=p["border"],
            borderwidth=1,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padding=(6, 5),
        )
        s.map(
            "Treeview.Heading",
            background=[("active", p["hover"])],
            bordercolor=[("active", p["border_focus"])],
            lightcolor=[("active", p["border_focus"])],
        )

        # Scrollbars — dark accented borders without white 3D bevels
        s.configure(
            "TScrollbar",
            background=p["surface_alt"],
            troughcolor=p["bg"],
            bordercolor=p["border_accent"],
            lightcolor=p["border_accent"],
            darkcolor=p["border"],
            arrowcolor=p["fg_muted"],
            gripcount=0,
            borderwidth=1,
        )
        s.map(
            "TScrollbar",
            background=[("active", p["hover"]), ("pressed", p["border_accent"])],
            arrowcolor=[("active", p["fg"])],
        )

        # Classic Tk widgets & flat 1px dark-accented borders
        self.version_pill.configure(
            bg=p["badge_bg"],
            fg=p["badge_fg"],
            highlightbackground=p["border_accent"],
            highlightcolor=p["border_accent"],
        )
        self.banner_frame.configure(
            bg=p["banner_bg"],
            highlightbackground=p["banner_border"],
            highlightcolor=p["banner_border"],
        )
        self.banner_label.configure(bg=p["banner_bg"], fg=p["banner_fg"])

        self.tree_wrap.configure(
            bg=p["tree_bg"],
            highlightbackground=p["border_accent"],
            highlightcolor=p["border_focus"],
        )
        self.left_sep.configure(bg=p["border_accent"])
        self.status_sep.configure(bg=p["border_accent"])

        self.canvas.configure(
            bg=p["canvas_bg"],
            highlightbackground=p["border_accent"],
            highlightcolor=p["border_focus"],
        )

        # About card widgets
        self.about_card.configure(
            bg=p["surface"],
            highlightbackground=p["border_accent"],
            highlightcolor=p["border_accent"],
        )
        self.about_header_row.configure(bg=p["surface"])
        self.about_title_stack.configure(bg=p["surface"])
        if self.about_icon_label is not None:
            self.about_icon_label.configure(bg=p["surface"])
        self.about_app_name.configure(bg=p["surface"], fg=p["fg"])
        self.about_subtitle.configure(bg=p["surface"], fg=p["fg_muted"])
        self.about_dev_box.configure(
            bg=p["badge_bg"],
            highlightbackground=p["border_focus"],
            highlightcolor=p["border_focus"],
        )
        self.about_dev_label.configure(bg=p["badge_bg"], fg=p["badge_fg"])
        self.about_section_heading.configure(bg=p["surface"], fg=p["fg"])
        self.about_desc_label.configure(bg=p["surface"], fg=p["fg"])
        self.about_meta_label.configure(bg=p["surface"], fg=p["fg_muted"])
        self.about_actions_row.configure(bg=p["surface"])
        self.about_oss_note.configure(bg=p["surface"], fg=p["fg_muted"])

        # Menus
        for m in (self.file_menu, self.view_menu, self.printer_menu, self.help_menu):
            try:
                m.configure(
                    bg=p["surface"],
                    fg=p["fg"],
                    activebackground=p["accent"],
                    activeforeground="#ffffff",
                    selectcolor=p["accent"],
                )
            except Exception:
                pass

        # Update toggle button label
        self.theme_btn.configure(text="☀ Light Mode" if is_dark else "🌙 Dark Mode")

        # Update native Windows title bar & Windows 11 border accent
        _set_windows_titlebar_theme(self.root, is_dark, border_hex=p["border_accent"])

        # Re-render preview canvas empty state / page
        if hasattr(self, "jobs"):
            self._render_preview()

    def _open_about_tab(self):
        self.notebook.select(self.about_tab)

    def _find_license_file(self) -> Path | None:
        candidates = [
            resource_path("THIRD_PARTY_LICENSES.txt"),
            Path(__file__).resolve().parent / "THIRD_PARTY_LICENSES.txt",
        ]
        if getattr(sys, "frozen", False):
            candidates.insert(0, Path(sys.executable).resolve().parent / "THIRD_PARTY_LICENSES.txt")
        for cand in candidates:
            if cand.exists():
                return cand
        return None

    def _load_third_party_licenses_text(self) -> str:
        lic_file = self._find_license_file()
        if lic_file is not None:
            try:
                return lic_file.read_text(encoding="utf-8")
            except Exception:
                pass
        return (
            f"{APP_NAME} v{APP_VERSION} — Third-Party Licenses\n"
            f"Sole Lead Developer and Builder: {DEVELOPER_NAME}\n\n"
            "THIRD_PARTY_LICENSES.txt was not found beside the application.\n\n"
            "Included open-source dependencies:\n"
            "- PyMuPDF / MuPDF (Artifex Software, Inc.) — GNU AGPLv3\n"
            "- Pillow / PIL Fork — MIT-CMU License\n"
            "- PyInstaller — GPL-2.0-or-later WITH Bootloader-exception\n"
            "- Python Standard Library — PSF License Version 2.0\n"
            "- Tcl/Tk (Tkinter) — Tcl/Tk License\n"
        )

    def _show_third_party_licenses(self):
        p = THEMES[self.theme_name]
        is_dark = self.theme_name == "dark"

        win = tk.Toplevel(self.root)
        win.title(f"Third-Party Licenses — {APP_NAME}")
        win.geometry("760x560")
        win.minsize(560, 400)
        win.transient(self.root)
        win.configure(bg=p["bg"])

        icon_file = resource_path("assets/app_icon.ico")
        if icon_file.exists():
            try:
                win.iconbitmap(str(icon_file))
            except Exception:
                pass

        # Header
        hdr = tk.Frame(win, bg=p["bg"])
        hdr.pack(fill=tk.X, padx=16, pady=(14, 8))
        tk.Label(
            hdr,
            text="Third-Party Open-Source Licenses",
            bg=p["bg"],
            fg=p["fg"],
            font=("Segoe UI", 13, "bold"),
            anchor=tk.W,
        ).pack(side=tk.LEFT)
        tk.Label(
            hdr,
            text=f"{APP_NAME} v{APP_VERSION}",
            bg=p["badge_bg"],
            fg=p["badge_fg"],
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=2,
            bd=0,
            highlightthickness=1,
            highlightbackground=p["border_accent"],
        ).pack(side=tk.RIGHT)

        # Scrollable license viewer inside dark-accented 1px frame
        text_frame = tk.Frame(
            win,
            bg=p["tree_bg"],
            bd=0,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=p["border_accent"],
            highlightcolor=p["border_focus"],
        )
        text_frame.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 12))

        txt = tk.Text(
            text_frame,
            wrap=tk.WORD,
            bg=p["tree_bg"],
            fg=p["fg"],
            insertbackground=p["fg"],
            selectbackground=p["tree_sel"],
            selectforeground="#ffffff",
            font=("Consolas", 9),
            bd=0,
            relief=tk.FLAT,
            padx=12,
            pady=10,
        )
        vscroll = ttk.Scrollbar(text_frame, orient=tk.VERTICAL, command=txt.yview)
        txt.configure(yscrollcommand=vscroll.set)
        txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vscroll.pack(side=tk.RIGHT, fill=tk.Y)

        lic_text = self._load_third_party_licenses_text()
        txt.insert("1.0", lic_text)
        txt.configure(state=tk.DISABLED)

        # Footer buttons
        footer = tk.Frame(win, bg=p["bg"])
        footer.pack(fill=tk.X, padx=16, pady=(0, 14))

        def _copy_all():
            win.clipboard_clear()
            win.clipboard_append(lic_text)
            copy_btn.configure(text="Copied!")
            win.after(1500, lambda: copy_btn.configure(text="Copy All"))

        copy_btn = ttk.Button(footer, text="Copy All", command=_copy_all)
        copy_btn.pack(side=tk.LEFT)

        lic_file = self._find_license_file()
        if os.name == "nt" and lic_file is not None:
            ttk.Button(
                footer,
                text="Open THIRD_PARTY_LICENSES.txt",
                command=lambda: os.startfile(str(lic_file)),
            ).pack(side=tk.LEFT, padx=(8, 0))

        ttk.Button(footer, text="Close", style="Accent.TButton", command=win.destroy).pack(
            side=tk.RIGHT
        )

        win.bind("<Escape>", lambda _e: win.destroy())
        win.update_idletasks()
        _set_windows_titlebar_theme(win, is_dark, border_hex=p["border_accent"])
        win.grab_set()
        win.focus_set()

    def _bind_shortcuts(self):
        self.root.bind("<Control-o>", lambda _e: self._add_external_pdf())
        self.root.bind("<Control-s>", lambda _e: self._merge_and_save())
        self.root.bind("<Control-d>", lambda _e: self._toggle_theme())
        self.root.bind("<Left>", lambda _e: self._step_page(-1))
        self.root.bind("<Right>", lambda _e: self._step_page(1))
        self.root.bind("<Control-Up>", lambda _e: self._move_selected(-1))
        self.root.bind("<Control-Down>", lambda _e: self._move_selected(1))
        self.tree.bind("<Delete>", lambda _e: self._delete_selected())

    # ----------------------------------------------------- PRINTER MANAGEMENT
    def _update_printer_status(self):
        installed = is_virtual_printer_installed(PRINTER_NAME)
        if installed:
            self.printer_status_var.set(f"Printer: '{PRINTER_NAME}' Ready")
            if self._banner_visible:
                self.banner_frame.pack_forget()
                self._banner_visible = False
        else:
            self.printer_status_var.set("Printer: Not installed")
            if not self._banner_visible:
                self.banner_frame.pack(fill=tk.X, padx=10, pady=(6, 0), before=self.top_bar)
                self._banner_visible = True

    def _install_virtual_printer(self):
        started = _run_elevated_powershell(INSTALL_PRINTER_PS1)
        if not started:
            messagebox.showwarning(
                APP_NAME,
                "Administrator elevation was cancelled or blocked.\n"
                "Accept the Windows UAC prompt to install the virtual printer.",
            )
            return
        self.root.after(2500, self._update_printer_status)
        self.root.after(5500, self._update_printer_status)

    def _uninstall_virtual_printer(self):
        if not messagebox.askyesno(
            "Uninstall Virtual Printer",
            f"Remove Windows virtual printer '{PRINTER_NAME}' and port '{PORT_NAME}'?",
        ):
            return
        _run_elevated_powershell(UNINSTALL_PRINTER_PS1)
        self.root.after(2500, self._update_printer_status)
        self.root.after(5500, self._update_printer_status)

    def _send_self_test_job(self):
        """Generate a 1-page test PDF and stream it to localhost:9100 to verify capture."""
        def _send():
            try:
                doc = pymupdf.open()
                page = doc.new_page(width=595, height=842)
                page.insert_text(
                    (72, 100),
                    f"{APP_NAME} v{APP_VERSION} — Local Print Capture Test",
                    fontsize=20,
                    color=(0.1, 0.2, 0.45),
                )
                page.insert_text(
                    (72, 145),
                    f"Captured successfully at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                    f"To print from any Windows app (Chrome, Word, Excel, Notepad):\n"
                    f"1. Press Ctrl+P\n"
                    f"2. Choose '{PRINTER_NAME}' as your printer\n"
                    f"3. Click Print — the job will appear here immediately.\n\n"
                    f"Built by {DEVELOPER_NAME}",
                    fontsize=12,
                )
                doc.set_metadata({"title": "Self-Test Print Job"})
                pdf_bytes = doc.tobytes()
                doc.close()

                with socket.create_connection((HOST, PORT), timeout=5) as sock:
                    sock.sendall(pdf_bytes)
            except Exception as exc:
                self.incoming_queue.put(("error", f"Self-test failed: {exc}"))

        threading.Thread(target=_send, daemon=True).start()

    # ----------------------------------------------------- TCP PRINT SERVER
    def _start_print_server(self):
        thread = threading.Thread(target=self._server_loop, daemon=True)
        thread.start()

    def _server_loop(self):
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((HOST, PORT))
            srv.listen(5)
            srv.settimeout(1.0)
            self.incoming_queue.put(("status", f"● Listening on {HOST}:{PORT}"))
        except OSError as exc:
            self.incoming_queue.put(("status", f"✖ Port {PORT} busy ({exc})"))
            self.incoming_queue.put(
                (
                    "error",
                    f"Port {PORT} is already in use.\n"
                    "Another instance of PDF Collector may already be running.",
                )
            )
            return

        with srv:
            while not self.stop_event.is_set():
                try:
                    conn, _addr = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break

                threading.Thread(
                    target=self._handle_print_stream, args=(conn,), daemon=True
                ).start()

    def _handle_print_stream(self, conn: socket.socket):
        buf = bytearray()
        with conn:
            conn.settimeout(20.0)
            while True:
                try:
                    chunk = conn.recv(65536)
                except socket.timeout:
                    break
                if not chunk:
                    break
                buf.extend(chunk)

        if not buf:
            return

        pdf_start = buf.find(b"%PDF-")
        if pdf_start == -1:
            self.incoming_queue.put(
                (
                    "error",
                    "Received a print stream that was not a valid PDF.\n"
                    f"Ensure '{PRINTER_NAME}' uses the 'Microsoft Print To PDF' driver.",
                )
            )
            return

        pdf_bytes = bytes(buf[pdf_start:])
        job_id = uuid.uuid4().hex[:10]
        now = datetime.now()
        filename = f"job_{now.strftime('%Y%m%d_%H%M%S')}_{job_id}.pdf"
        dest_path = QUEUE_DIR / filename
        dest_path.write_bytes(pdf_bytes)

        try:
            with pymupdf.open(dest_path) as doc:
                page_count = len(doc)
                meta_title = (doc.metadata or {}).get("title", "").strip()
        except Exception as exc:
            dest_path.unlink(missing_ok=True)
            self.incoming_queue.put(("error", f"Could not parse printed PDF: {exc}"))
            return

        default_title = meta_title if meta_title else f"Print Job {now.strftime('%H:%M:%S')}"
        job = {
            "id": job_id,
            "filename": filename,
            "title": default_title,
            "pages": page_count,
            "timestamp": now.strftime("%H:%M:%S"),
            "included": True,
        }
        self.incoming_queue.put(("job", job))

    def _poll_incoming(self):
        try:
            while True:
                kind, payload = self.incoming_queue.get_nowait()
                if kind == "status":
                    self.server_status_var.set(payload)
                elif kind == "error":
                    messagebox.showwarning("Print Capture Warning", payload)
                elif kind == "job":
                    self.jobs.append(payload)
                    self._save_index()
                    self._refresh_tree(select_id=payload["id"])
                    if self.preview_mode.get() == "selected":
                        self.current_page_idx = 0
                    self._render_preview()
                    self.notebook.select(self.workspace_tab)
                    if self.bring_to_front.get():
                        self._raise_window()
        except queue.Empty:
            pass
        if not self.stop_event.is_set():
            self.root.after(150, self._poll_incoming)

    def _raise_window(self):
        try:
            if self.root.state() == "iconic":
                self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(200, lambda: self.root.attributes("-topmost", False))
        except Exception:
            pass

    # ----------------------------------------------------- PERSISTENCE
    def _load_persisted_jobs(self):
        if INDEX_FILE.exists():
            try:
                saved = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
                self.jobs = [j for j in saved if (QUEUE_DIR / j["filename"]).exists()]
            except Exception:
                self.jobs = []
        self._refresh_tree()
        self._render_preview()

    def _save_index(self):
        INDEX_FILE.write_text(json.dumps(self.jobs, indent=2), encoding="utf-8")

    # ----------------------------------------------------- QUEUE ACTIONS
    def _refresh_tree(self, select_id: str | None = None):
        current_sel = select_id or self._get_selected_job_id()
        self.tree.delete(*self.tree.get_children())

        included_jobs = 0
        included_pages = 0
        for job in self.jobs:
            mark = "☑" if job["included"] else "☐"
            if job["included"]:
                included_jobs += 1
                included_pages += job["pages"]
            self.tree.insert(
                "",
                tk.END,
                iid=job["id"],
                values=(mark, job["title"], job["pages"], job["timestamp"]),
            )

        if current_sel and self.tree.exists(current_sel):
            self.tree.selection_set(current_sel)
            self.tree.focus(current_sel)
        elif self.jobs:
            first_id = self.jobs[0]["id"]
            self.tree.selection_set(first_id)
            self.tree.focus(first_id)

        self.summary_var.set(
            f"{len(self.jobs)} stored | {included_jobs} selected ({included_pages} pages)"
        )

    def _get_selected_job_id(self) -> str | None:
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _get_job_index(self, job_id: str | None) -> int:
        for i, job in enumerate(self.jobs):
            if job["id"] == job_id:
                return i
        return -1

    def _on_tree_click(self, event):
        col = self.tree.identify_column(event.x)
        row_id = self.tree.identify_row(event.y)
        if col == "#1" and row_id:
            idx = self._get_job_index(row_id)
            if idx != -1:
                self.jobs[idx]["included"] = not self.jobs[idx]["included"]
                self._save_index()
                self._refresh_tree(select_id=row_id)
                if self.preview_mode.get() == "merged":
                    self.current_page_idx = 0
                    self._render_preview()

    def _on_tree_select(self, _event=None):
        if self.preview_mode.get() == "selected":
            self.current_page_idx = 0
            self._render_preview()

    def _toggle_selected(self):
        job_id = self._get_selected_job_id()
        idx = self._get_job_index(job_id)
        if idx == -1:
            return
        self.jobs[idx]["included"] = not self.jobs[idx]["included"]
        self._save_index()
        self._refresh_tree(select_id=job_id)
        if self.preview_mode.get() == "merged":
            self.current_page_idx = 0
            self._render_preview()

    def _set_all_included(self, state: bool):
        if not self.jobs:
            return
        for job in self.jobs:
            job["included"] = state
        self._save_index()
        self._refresh_tree()
        if self.preview_mode.get() == "merged":
            self.current_page_idx = 0
            self._render_preview()

    def _move_selected(self, delta: int):
        job_id = self._get_selected_job_id()
        idx = self._get_job_index(job_id)
        new_idx = idx + delta
        if idx == -1 or not (0 <= new_idx < len(self.jobs)):
            return
        self.jobs[idx], self.jobs[new_idx] = self.jobs[new_idx], self.jobs[idx]
        self._save_index()
        self._refresh_tree(select_id=job_id)
        if self.preview_mode.get() == "merged":
            self._render_preview()

    def _rename_selected(self):
        job_id = self._get_selected_job_id()
        idx = self._get_job_index(job_id)
        if idx == -1:
            return
        new_name = simpledialog.askstring(
            "Rename Job",
            "Enter a label for this print job:",
            initialvalue=self.jobs[idx]["title"],
            parent=self.root,
        )
        if new_name and new_name.strip():
            self.jobs[idx]["title"] = new_name.strip()
            self._save_index()
            self._refresh_tree(select_id=job_id)
            self._render_preview()

    def _add_external_pdf(self):
        paths = filedialog.askopenfilenames(
            title="Add Existing PDF(s) to Queue",
            filetypes=[("PDF Files", "*.pdf")],
        )
        last_id = None
        for p in paths:
            src = Path(p)
            job_id = uuid.uuid4().hex[:10]
            dest_name = f"ext_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{job_id}.pdf"
            dest_path = QUEUE_DIR / dest_name
            try:
                shutil.copy2(src, dest_path)
                with pymupdf.open(dest_path) as doc:
                    pages = len(doc)
                self.jobs.append(
                    {
                        "id": job_id,
                        "filename": dest_name,
                        "title": src.stem,
                        "pages": pages,
                        "timestamp": datetime.now().strftime("%H:%M:%S"),
                        "included": True,
                    }
                )
                last_id = job_id
            except Exception as exc:
                dest_path.unlink(missing_ok=True)
                messagebox.showerror("Import Error", f"Could not add {src.name}:\n{exc}")
        if last_id:
            self._save_index()
            self._refresh_tree(select_id=last_id)
            self._render_preview()

    def _save_selected_job(self):
        job_id = self._get_selected_job_id()
        idx = self._get_job_index(job_id)
        if idx == -1:
            messagebox.showinfo(APP_NAME, "Select a job first.")
            return
        job = self.jobs[idx]
        safe_title = "".join(c for c in job["title"] if c not in r'\/:*?"<>|').strip() or "print_job"
        out_path = filedialog.asksaveasfilename(
            title="Save Selected Job As PDF",
            initialfile=f"{safe_title}.pdf",
            defaultextension=".pdf",
            filetypes=[("PDF Document", "*.pdf")],
        )
        if out_path:
            shutil.copy2(QUEUE_DIR / job["filename"], out_path)
            messagebox.showinfo("Saved", f"Saved job to:\n{out_path}")

    def _delete_selected(self):
        job_id = self._get_selected_job_id()
        idx = self._get_job_index(job_id)
        if idx == -1:
            return
        removed = self.jobs.pop(idx)
        (QUEUE_DIR / removed["filename"]).unlink(missing_ok=True)
        self._save_index()
        self.current_page_idx = 0
        self._refresh_tree()
        self._render_preview()

    def _clear_all(self):
        if not self.jobs:
            return
        if not messagebox.askyesno("Clear Queue", "Delete all stored print jobs from the queue?"):
            return
        for job in self.jobs:
            (QUEUE_DIR / job["filename"]).unlink(missing_ok=True)
        self.jobs.clear()
        self._save_index()
        self.current_page_idx = 0
        self._refresh_tree()
        self._render_preview()

    def _open_queue_folder(self):
        if os.name == "nt":
            os.startfile(str(QUEUE_DIR))

    # ----------------------------------------------------- PAGE EDITING
    def _rotate_current_page(self):
        page_map = self._build_page_map()
        if not page_map:
            return
        job, local_page = page_map[self.current_page_idx]
        pdf_path = QUEUE_DIR / job["filename"]
        tmp_path = QUEUE_DIR / f"tmp_{uuid.uuid4().hex[:8]}.pdf"
        try:
            with pymupdf.open(pdf_path) as doc:
                page = doc.load_page(local_page)
                page.set_rotation((page.rotation + 90) % 360)
                doc.save(tmp_path)
            tmp_path.replace(pdf_path)
            self._render_preview()
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            messagebox.showerror("Rotate Error", f"Could not rotate page:\n{exc}")

    def _delete_current_page(self):
        page_map = self._build_page_map()
        if not page_map:
            return
        job, local_page = page_map[self.current_page_idx]
        if job["pages"] <= 1:
            if messagebox.askyesno(
                "Delete Last Page",
                f"'{job['title']}' only has 1 page. Remove the entire job from the queue?",
            ):
                idx = self._get_job_index(job["id"])
                if idx != -1:
                    removed = self.jobs.pop(idx)
                    (QUEUE_DIR / removed["filename"]).unlink(missing_ok=True)
                    self._save_index()
                    self.current_page_idx = max(0, self.current_page_idx - 1)
                    self._refresh_tree()
                    self._render_preview()
            return

        pdf_path = QUEUE_DIR / job["filename"]
        tmp_path = QUEUE_DIR / f"tmp_{uuid.uuid4().hex[:8]}.pdf"
        try:
            with pymupdf.open(pdf_path) as doc:
                doc.delete_page(local_page)
                new_count = len(doc)
                doc.save(tmp_path, garbage=3, deflate=True)
            tmp_path.replace(pdf_path)
            job["pages"] = new_count
            self._save_index()
            self._refresh_tree(select_id=job["id"])
            self._render_preview()
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            messagebox.showerror("Delete Page Error", f"Could not delete page:\n{exc}")

    # ----------------------------------------------------- MERGE & SAVE
    def _merge_and_save(self):
        to_merge = [j for j in self.jobs if j["included"]]
        if not to_merge:
            messagebox.showinfo("Nothing Selected", "Check at least one job to merge.")
            return

        default_name = f"Merged_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        out_path = filedialog.asksaveasfilename(
            title="Save Merged PDF",
            initialfile=default_name,
            defaultextension=".pdf",
            filetypes=[("PDF Document", "*.pdf")],
        )
        if not out_path:
            return

        try:
            toc = []
            with pymupdf.open() as merged:
                for job in to_merge:
                    start_page_1based = len(merged) + 1
                    with pymupdf.open(QUEUE_DIR / job["filename"]) as src:
                        merged.insert_pdf(src)
                    toc.append([1, job["title"], start_page_1based])

                if self.add_bookmarks.get() and toc:
                    merged.set_toc(toc)
                merged.save(out_path, garbage=4, deflate=True)
        except Exception as exc:
            messagebox.showerror("Merge Failed", f"Error saving merged PDF:\n{exc}")
            return

        if self.clear_after_merge.get():
            merged_ids = {j["id"] for j in to_merge}
            remaining = []
            for job in self.jobs:
                if job["id"] in merged_ids:
                    (QUEUE_DIR / job["filename"]).unlink(missing_ok=True)
                else:
                    remaining.append(job)
            self.jobs = remaining
            self._save_index()
            self.current_page_idx = 0
            self._refresh_tree()
            self._render_preview()

        messagebox.showinfo("Saved", f"Merged {len(to_merge)} job(s) into:\n{out_path}")

    # ----------------------------------------------------- PREVIEW RENDERER
    def _build_page_map(self) -> list[tuple[dict, int]]:
        if self.preview_mode.get() == "merged":
            page_map = []
            for job in self.jobs:
                if job["included"]:
                    for p in range(job["pages"]):
                        page_map.append((job, p))
            return page_map

        job_id = self._get_selected_job_id()
        idx = self._get_job_index(job_id)
        if idx == -1:
            return []
        job = self.jobs[idx]
        return [(job, p) for p in range(job["pages"])]

    def _on_mode_change(self):
        self.current_page_idx = 0
        self._render_preview()

    def _step_page(self, delta: int):
        page_map = self._build_page_map()
        if not page_map:
            return
        new_idx = self.current_page_idx + delta
        if 0 <= new_idx < len(page_map):
            self.current_page_idx = new_idx
            self._render_preview()

    def _zoom_in(self):
        self.zoom_mode = "manual"
        self.zoom_scale = min(3.0, self.zoom_scale + 0.25)
        self._render_preview()

    def _zoom_out(self):
        self.zoom_mode = "manual"
        self.zoom_scale = max(0.4, self.zoom_scale - 0.25)
        self._render_preview()

    def _zoom_fit(self):
        self.zoom_mode = "fit"
        self._render_preview()

    def _on_mousewheel(self, event):
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_canvas_resize(self, event=None):
        if event is not None:
            if getattr(self, "_last_canvas_w", None) == event.width:
                return
            self._last_canvas_w = event.width
        if self.zoom_mode == "fit" and self._build_page_map():
            if hasattr(self, "_resize_after_id"):
                self.root.after_cancel(self._resize_after_id)
            self._resize_after_id = self.root.after(120, self._render_preview)

    def _render_preview(self):
        self.canvas.delete("all")
        page_map = self._build_page_map()
        if not page_map:
            self.page_info_label.config(text="No pages to preview")
            w = max(self.canvas.winfo_width(), 480)
            self.canvas.create_text(
                w // 2,
                180,
                text=(
                    f"Print to '{PRINTER_NAME}' from any Windows app\n"
                    "to capture jobs here for preview & merging.\n\n"
                    "Tip: Try 'Virtual Printer → Send Local Self-Test Job' in the top menu."
                ),
                fill="#94a3b8",
                font=("Segoe UI", 11),
                justify=tk.CENTER,
            )
            return

        self.current_page_idx = max(0, min(self.current_page_idx, len(page_map) - 1))
        job, local_page = page_map[self.current_page_idx]
        pdf_path = QUEUE_DIR / job["filename"]

        try:
            with pymupdf.open(pdf_path) as doc:
                page = doc.load_page(local_page)
                if self.zoom_mode == "fit":
                    self.canvas.update_idletasks()
                    avail_w = max(self.canvas.winfo_width() - 32, 320)
                    scale = max(0.35, min(2.5, avail_w / page.rect.width))
                    self.zoom_scale = scale
                else:
                    scale = self.zoom_scale

                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        except Exception as exc:
            self.page_info_label.config(text=f"Preview error: {exc}")
            return

        self._current_photo = ImageTk.PhotoImage(img)
        canvas_w = max(self.canvas.winfo_width(), img.width + 24)
        x_center = canvas_w // 2
        p = THEMES[self.theme_name]
        x1 = x_center - (img.width // 2) - 1
        y1 = 11
        self.canvas.create_rectangle(
            x1, y1, x1 + img.width + 2, y1 + img.height + 2,
            outline=p["border_accent"],
            width=1,
        )
        self.canvas.create_image(x_center, 12, anchor=tk.N, image=self._current_photo)
        self.canvas.configure(scrollregion=(0, 0, canvas_w, img.height + 24))

        mode_prefix = "Merged" if self.preview_mode.get() == "merged" else "Job"
        self.page_info_label.config(
            text=(
                f"{mode_prefix}: Page {self.current_page_idx + 1} / {len(page_map)}  "
                f"({job['title']} — p. {local_page + 1})  [{int(scale * 100)}%]"
            )
        )

    def _show_help(self):
        messagebox.showinfo(
            f"How to Use {APP_NAME}",
            f"1. Keep {APP_NAME} running while printing.\n"
            f"2. In any Windows app (Chrome, Word, Excel, Notepad), press Ctrl+P and pick '{PRINTER_NAME}'.\n"
            f"3. Each print job appears immediately in the left queue (saved in {QUEUE_DIR}).\n"
            "4. Check/uncheck jobs, reorder with Up/Down (or Ctrl+Up/Down), double-click to rename, "
            "or rotate/delete unwanted pages.\n"
            "5. Switch to 'Merged Output Preview' to inspect the combined document before clicking "
            "'Merge Checked Jobs & Save PDF...'.\n"
            "6. Press Ctrl+D or click the top-right toggle button anytime to switch between Dark Mode and Light Mode.",
        )

    def _on_close(self):
        self.stop_event.set()
        self.root.destroy()


def main() -> None:
    # Self-check mode used by start_app.bat to verify runtime health before hiding console
    if "--check" in sys.argv:
        root = tk.Tk()
        root.withdraw()
        root.update_idletasks()
        root.destroy()
        print("OK")
        return

    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    root = tk.Tk()
    app = PDFCollectorApp(root)
    root.deiconify()
    root.lift()
    root.update_idletasks()
    _set_windows_titlebar_theme(
        root,
        app.theme_name == "dark",
        border_hex=THEMES[app.theme_name]["border_accent"],
    )

    if "--hide-console" in sys.argv:
        _hide_own_console()

    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        _show_fatal_error(
            f"{APP_NAME} — Startup Error",
            f"PDF Collector encountered an error and could not open:\n\n{traceback.format_exc()}",
        )
        sys.exit(1)
