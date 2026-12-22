# -*- coding: utf-8 -*-
"""
TI Studio Pro (Web Server Edition) — Automated Library & Browser Setup Script
Cross-platform setup script to automatically install and verify all dependencies on any new PC.
"""
import sys
import subprocess
import os
import importlib

# ── Core & Essential Packages (Required for Web Server, Audit Engine & Downloaders) ──
CORE_PACKAGE_GROUPS = [
    (
        "Web Server, API & Real-Time WebSockets",
        [
            "fastapi>=0.110.0",
            "uvicorn[standard]>=0.29.0",
            "python-multipart>=0.0.9",
            "websockets>=12.0",
            "starlette>=0.37.0",
            "pydantic>=2.5.0",
        ],
    ),
    (
        "Core Data Analysis, SQL & High-Speed Engines",
        [
            "pandas>=2.0.0",
            "numpy>=1.24.0",
            "polars>=1.0.0",
            "duckdb>=1.0.0",
            "pyarrow>=15.0.0",
            "rapidfuzz>=3.0.0",
            "psutil>=5.9.0",
        ],
    ),
    (
        "Excel, Spreadsheet & IFMIS HTML-XLS Parsers",
        [
            "openpyxl>=3.1.0",
            "xlsxwriter>=3.1.0",
            "xlrd>=2.0.0",
            "fastexcel>=0.10.0",
            "python-calamine>=0.2.0",
            "lxml>=5.0.0",
            "html5lib>=1.1",
        ],
    ),
    (
        "IFMIS / POL / Voucher Downloaders & Web Automation",
        [
            "playwright>=1.40.0",
            "beautifulsoup4>=4.12.0",
            "requests>=2.31.0",
            "urllib3>=2.0.0",
        ],
    ),
    (
        "PDF, Document & Image Processing",
        [
            "pillow>=10.0.0",
            "pdfplumber>=0.10.0",
            "pypdf>=4.0.0",
            "opencv-python>=4.8.0",
            "reportlab>=4.0.0",
        ],
    ),
]

# ── Optional Packages (Desktop GUI & Accelerators — non-fatal on Web Server host) ──
OPTIONAL_PACKAGES = [
    "ujson>=5.8.0",
    "pywebview>=5.0.0",
    "PySide6>=6.5.0",
    "pyinstaller>=6.0.0",
]
if sys.platform == "win32":
    OPTIONAL_PACKAGES.append("pythonnet>=3.0.0")

# ── Verification Map: (Display Name, import_module_name, is_critical) ──
VERIFICATION_CHECKS = [
    ("FastAPI Web Framework", "fastapi", True),
    ("Uvicorn ASGI Server", "uvicorn", True),
    ("Multipart Upload Parser", "multipart", True),
    ("WebSockets Engine", "websockets", True),
    ("Pandas Data Engine", "pandas", True),
    ("NumPy Array Engine", "numpy", True),
    ("Polars High-Speed Engine", "polars", True),
    ("DuckDB SQL Engine", "duckdb", True),
    ("PyArrow Columnar Store", "pyarrow", True),
    ("RapidFuzz String Matcher", "rapidfuzz", True),
    ("Psutil System Monitor", "psutil", True),
    ("OpenPyXL Excel Engine", "openpyxl", True),
    ("XlsxWriter Excel Exporter", "xlsxwriter", True),
    ("XLRD Legacy .xls Reader", "xlrd", True),
    ("FastExcel Reader", "fastexcel", False),
    ("Calamine Rust Excel Reader", "python_calamine", False),
    ("LXML HTML/XML Parser", "lxml", True),
    ("HTML5Lib Fallback Parser", "html5lib", True),
    ("BeautifulSoup4 Scraper", "bs4", True),
    ("Playwright Browser Engine", "playwright", True),
    ("Requests HTTP Client", "requests", True),
    ("Pillow Image Library", "PIL", True),
    ("PDFPlumber Extractor", "pdfplumber", True),
    ("PyPDF Toolkit", "pypdf", True),
    ("OpenCV Vision Library", "cv2", False),
    ("ReportLab PDF Generator", "reportlab", True),
]


def run_cmd(cmd, desc="", quiet=False):
    if desc:
        print(f"\n[+] {desc}...")
    try:
        if quiet:
            subprocess.check_call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.check_call(cmd)
        if desc:
            print(f"    [OK] {desc}")
        return True
    except subprocess.CalledProcessError as e:
        if desc:
            print(f"    [WARN] {desc} returned exit code {e.returncode}")
        return False


def install_package_group(group_name, packages, optional=False):
    print("\n" + "-" * 72)
    tag = "OPTIONAL" if optional else "REQUIRED"
    print(f"[{tag}] Installing {group_name} ({len(packages)} packages)...")
    print("-" * 72)

    # First attempt: fast batch install
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade"] + packages
    if run_cmd(cmd, f"Batch installing {group_name}"):
        return []

    # Fallback: install one by one so a single wheel issue never blocks the rest
    print(f"\n[!] Batch install had an issue. Retrying {group_name} individually...")
    failed = []
    for pkg in packages:
        ok = run_cmd(
            [sys.executable, "-m", "pip", "install", "--upgrade", pkg],
            f"Installing {pkg}",
        )
        if not ok:
            # Try once more preferring binary wheels
            ok_bin = run_cmd(
                [sys.executable, "-m", "pip", "install", "--prefer-binary", pkg],
                f"Retrying {pkg} (--prefer-binary)",
            )
            if not ok_bin:
                failed.append(pkg)
    return failed


def verify_environment():
    print("\n" + "=" * 72)
    print("      POST-INSTALLATION VERIFICATION & READINESS CHECK")
    print("=" * 72)
    missing_critical = []
    missing_optional = []

    for label, mod_name, is_critical in VERIFICATION_CHECKS:
        try:
            importlib.import_module(mod_name)
            print(f"  [OK]      {label:<30} ({mod_name})")
        except Exception:
            if is_critical:
                print(f"  [MISSING] {label:<30} ({mod_name})  <-- REQUIRED")
                missing_critical.append((label, mod_name))
            else:
                print(f"  [SKIP]    {label:<30} ({mod_name})  (Optional fallback)")
                missing_optional.append((label, mod_name))

    return missing_critical, missing_optional


def main():
    print("=" * 72)
    print("   TI STUDIO PRO (WEB SERVER EDITION) — FULL DEPENDENCY INSTALLER")
    print("=" * 72)
    print(f"  Python Version : {sys.version.split()[0]}")
    print(f"  Executable     : {sys.executable}")
    print(f"  Platform       : {sys.platform}")
    print("=" * 72)

    # 1. Upgrade pip, setuptools, wheel
    run_cmd(
        [sys.executable, "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"],
        "Upgrading pip, setuptools, and wheel",
    )

    # 2. Install all Core Package Groups resiliently
    failed_core = []
    for group_name, pkgs in CORE_PACKAGE_GROUPS:
        failed_core.extend(install_package_group(group_name, pkgs, optional=False))

    # 3. Install Optional Packages (non-blocking)
    failed_opt = install_package_group(
        "Optional Desktop GUI & Packaging Tools", OPTIONAL_PACKAGES, optional=True
    )

    # 4. Install Playwright Chromium Browser (required for IFMIS / POL / Voucher automation)
    print("\n" + "-" * 72)
    print("[BROWSER] Installing Playwright Chromium Browser Engine...")
    print("-" * 72)
    pw_ok = run_cmd(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        "Installing Playwright Chromium browser",
    )
    if not pw_ok:
        print("    [WARN] Playwright Chromium install had warnings. Attempting full install...")
        run_cmd([sys.executable, "-m", "playwright", "install"], "Installing Playwright browsers")

    # 5. Verify all imports
    missing_critical, missing_optional = verify_environment()

    print("\n" + "=" * 72)
    if not missing_critical:
        print("  SUCCESS! All required libraries for TI Studio Pro Web Server are ready.")
        print("  You can now start the server by running:  start_server.bat")
        print("  Or via command line:                      python server.py 8080")
        print("=" * 72 + "\n")
        return 0
    else:
        print("  WARNING: Some critical modules could not be imported:")
        for label, mod_name in missing_critical:
            print(f"    - {label} ({mod_name})")
        print("\n  Please check your internet connection and run install_requirements.bat again.")
        print("=" * 72 + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
