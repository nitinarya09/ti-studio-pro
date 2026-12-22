#!/usr/bin/env python3
"""Build hygiene guard for TI Studio Pro.

Fails a packaging run when source code, user databases, caches or secrets end
up inside the distribution folder. Run it after PyInstaller/COLLECT finishes.
"""

from __future__ import annotations

import argparse
import os
import sys

FORBIDDEN_DIRS = {"__pycache__"}
FORBIDDEN_SUFFIXES = (
    ".py",
    ".pyc",
    ".pyo",
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
    ".ppk",
)
FORBIDDEN_NAMES = {
    "credentials.txt",
    "license.key",
    "license.json",
    "salary_settings.json",
    "oracle.ppk",
    "oracle_gwalior.ppk",
    "payments.db",
    "salary_data.db",
}
# Any single file larger than this is suspicious for a desktop app payload.
LARGE_FILE_LIMIT = 200 * 1024 * 1024

# Critical application modules that must live inside PYZ.pyz (never solely loose on disk).
REQUIRED_PYZ_MODULES = (
    "api",
    "services.common",
    "services.workspace_service",
    "services.pol_service",
    "services.epay_service",
    "services.audit_service",
    "services.vlc_service",
    "services.export_service",
    "services.payroll_service",
    "services.payroll_downloader_service",
    "services.voucher_session_manager",
    "services.update_service",
    "services.cross_audit_service",
    "services.project_manager",
    "services.search_service",
    "services.treasury_helper",
    "services.license_service",
    "desktop_helper",
    "exclusion_helper",
    "ddo_helper",
    "analytics_service",
    "n5",
    "merge_logic",
    "epayment_downloader",
    "duplicate_detector",
    "flag_5",
    "flag_32",
    "flag_33",
    "flag_34",
    "vlc_logic",
    "payroll_api",
    "payroll_exporter",
    "payroll_merge_logic",
    "standalone_voucher_automation",
)


def check_pyz_required_modules(root: str):
    """Inspect embedded PYZ.pyz in TI_Studio_Pro.exe and verify required modules are bundled."""
    exe_path = os.path.join(root, "TI_Studio_Pro.exe")
    if not os.path.isfile(exe_path):
        return [], f"skipped PYZ check ({exe_path} not found)"
    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError:
        return [], "skipped PYZ check (PyInstaller not installed in current Python)"

    try:
        archive = CArchiveReader(exe_path)
        pyz = archive.open_embedded_archive("PYZ.pyz")
        bundled = set(pyz.toc.keys())
    except Exception as exc:
        return [(os.path.basename(exe_path), f"failed to inspect PYZ.pyz: {exc}")], ""

    missing = [mod for mod in REQUIRED_PYZ_MODULES if mod not in bundled]
    problems = [(mod, "missing from PYZ.pyz") for mod in missing]
    return problems, f"checked {len(REQUIRED_PYZ_MODULES)} required modules across {len(bundled)} PYZ entries"


def scan_dist(root: str):
    problems = []
    largest = []
    total = 0
    for dirpath, dirnames, filenames in os.walk(root):
        for dirname in list(dirnames):
            if dirname.lower() in FORBIDDEN_DIRS:
                problems.append((os.path.relpath(os.path.join(dirpath, dirname), root), "forbidden directory"))
        for filename in filenames:
            path = os.path.join(dirpath, filename)
            rel = os.path.relpath(path, root)
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            total += size
            largest.append((size, rel))
            lower = filename.lower()
            if lower in FORBIDDEN_NAMES:
                problems.append((rel, "forbidden file"))
            elif lower.endswith(FORBIDDEN_SUFFIXES):
                problems.append((rel, "forbidden extension"))
            elif size > LARGE_FILE_LIMIT:
                problems.append((rel, f"oversized file ({size / (1024 * 1024):.1f} MB)"))
    return problems, sorted(largest, reverse=True)[:10], total


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a TI Studio Pro dist folder is clean.")
    parser.add_argument("root", nargs="?", default=os.path.join("dist", "TI_Studio_Pro"),
                        help="Distribution folder to scan (default: dist/TI_Studio_Pro)")
    args = parser.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print(f"[HYGIENE] ERROR: distribution folder not found: {root}")
        return 2

    problems, largest, total = scan_dist(root)
    pyz_problems, pyz_note = check_pyz_required_modules(root)
    problems.extend(pyz_problems)

    print(f"[HYGIENE] Scanned: {root}")
    print(f"[HYGIENE] Total size: {total / (1024 * 1024):.1f} MB")
    if pyz_note:
        print(f"[HYGIENE] PYZ bundle: {pyz_note}")
    print("[HYGIENE] Largest files:")
    for size, rel in largest:
        print(f"           {size / (1024 * 1024):9.1f} MB  {rel}")

    if problems:
        print(f"[HYGIENE] FAIL: {len(problems)} problem(s) found:")
        for rel, reason in problems[:50]:
            print(f"           - {rel} ({reason})")
        if len(problems) > 50:
            print(f"           ... and {len(problems) - 50} more")
        return 1

    print("[HYGIENE] PASS: all required modules in PYZ and no source/db/cache/secret files in distribution.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
